"""Pagamento antecipado / sinal de clientes (PRD tela 2.1).

Um cliente pode exigir recebimento antecipado ao abrir uma O.S. ou uma venda de
balcão:
  - `pagamento_adiantado`: 100% do valor total;
  - `sinal`: percentual (`sinal_pct`) do valor total.
Orçamentos são gratuitos e não passam por esta regra.

Quando a exigência existe, `exigir_e_registrar` valida a confirmação do
operador e grava o lançamento financeiro: uma `conta_receber` já baixada
(paga) e, se o operador tiver um caixa aberto, o `movimento_caixa` de entrada
correspondente — tudo na mesma transação do documento.
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.cadastros import Cliente
from app.models.enums import StatusCaixa, StatusConta, TipoMovCaixa
from app.models.financeiro import Caixa, ContaReceber, MovimentoCaixa
from app.models.movimento import OrdemServico, VendaBalcao
from app.services import tenants

_TWO = Decimal("0.01")
_CEM = Decimal(100)


def _filial_da_origem(
    db: Session,
    *,
    filial_id: int | None,
    ordem_servico_id: int | None,
    venda_balcao_id: int | None,
) -> int:
    """Filial do título a receber: a da O.S./venda de ORIGEM.

    O lançamento financeiro acompanha o documento que o originou — o
    gestor/matriz que approve um orçamento de filial irmã não pode deixar o
    título a receber na matriz (a filial da venda não o enxergaria).
    Sem origem (avulso), vale a filial efetiva do usuário.
    """
    if ordem_servico_id:
        os_obj = db.get(OrdemServico, ordem_servico_id)
        if os_obj is not None:
            return os_obj.filial_id
    if venda_balcao_id:
        venda = db.get(VendaBalcao, venda_balcao_id)
        if venda is not None:
            return venda.filial_id
    return tenants.filial_de_gravacao(db, filial_id)


def _q(valor: Decimal) -> Decimal:
    return Decimal(valor).quantize(_TWO, rounding=ROUND_HALF_UP)


def _brl(valor: Decimal) -> str:
    return f"R$ {_q(valor):.2f}".replace(".", ",")


def _fmt_pct(pct: Decimal) -> str:
    texto = f"{Decimal(pct):.2f}".rstrip("0").rstrip(".")
    return texto.replace(".", ",") if texto else "0"


def exigencia(cliente: Cliente | None, valor_total) -> tuple[str, Decimal] | None:
    """Condição exigida do cliente como `(rótulo, valor)`; `None` se não houver.

    Retorna `None` também quando o valor devido é zero (não há o que receber).
    """
    if cliente is None:
        return None
    total = _q(Decimal(valor_total or 0))
    if cliente.pagamento_adiantado:
        return ("pagamento adiantado (total)", total)
    if cliente.sinal:
        pct = Decimal(cliente.sinal_pct or 0)
        return (f"sinal de {_fmt_pct(pct)}%", _q(total * pct / _CEM))
    return None


def exigir_e_registrar(
    db: Session,
    *,
    filial_id: int,
    usuario_id: int,
    cliente: Cliente | None,
    valor_total,
    confirmado: bool,
    documento: str,
    ordem_servico_id: int | None = None,
    venda_balcao_id: int | None = None,
) -> ContaReceber | None:
    """Aplica a regra do cliente e grava o lançamento financeiro do recebimento.

    Levanta `400` quando o cliente exige adiantamento/sinal e o operador não
    confirmou o recebimento. Caso contrário cria a conta a receber já baixada
    (`status=paga`) e, havendo caixa aberto do operador, o movimento de entrada.
    """
    regra = exigencia(cliente, valor_total)
    if regra is None:
        return None

    rotulo, valor = regra
    if valor <= 0:
        return None

    if not confirmado:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"O cliente exige {rotulo}. Confirme o recebimento de "
                f"{_brl(valor)} para criar este registro."
            ),
        )

    descricao = f"Adiantamento — {documento} ({rotulo})"
    filial_origem = _filial_da_origem(
        db,
        filial_id=filial_id,
        ordem_servico_id=ordem_servico_id,
        venda_balcao_id=venda_balcao_id,
    )
    conta = ContaReceber(
        filial_id=filial_origem,
        cliente_id=cliente.id,
        ordem_servico_id=ordem_servico_id,
        venda_balcao_id=venda_balcao_id,
        descricao=descricao,
        vencimento=date.today(),
        valor=valor,
        valor_pago=valor,
        status=StatusConta.PAGA,
        data_pagamento=date.today(),
        usuario_baixa_id=usuario_id,
    )
    db.add(conta)
    db.flush()  # garante conta.id para o movimento de caixa

    caixa = (
        db.query(Caixa)
        .filter(
            tenants.criterio_filial(db, Caixa.filial_id, filial_id),
            Caixa.usuario_id == usuario_id,
            Caixa.status == StatusCaixa.ABERTO,
        )
        .first()
    )
    if caixa is not None:
        db.add(
            MovimentoCaixa(
                caixa_id=caixa.id,
                tipo=TipoMovCaixa.ENTRADA,
                conta_receber_id=conta.id,
                descricao=descricao,
                valor=valor,
                usuario_id=usuario_id,
            )
        )
    return conta


def estornar_da_os(db: Session, os_obj: OrdemServico) -> None:
    """Estorna o recebimento antecipado da O.S. cancelada (padrão da venda).

    - títulos em ABERTO (saldo devedor) deixam de existir → CANCELADA;
    - a entrada do sinal no caixa é estornada com uma SAÍDA quando o caixa
      ainda está ABERTO (caixa fechado fica para a conferência, como no
      cancelamento de venda); o título PAGO permanece como histórico;
    - o material já baixado da produção NÃO volta ao estoque (o consumo
      físico ocorreu); o pedido de compra em aberto é cancelado pelo chamador.
    """
    contas = (
        db.query(ContaReceber).filter(ContaReceber.ordem_servico_id == os_obj.id).all()
    )
    for conta in contas:
        if conta.status == StatusConta.ABERTA:
            conta.status = StatusConta.CANCELADA
            continue
        if conta.status != StatusConta.PAGA:
            continue
        entradas = (
            db.query(MovimentoCaixa)
            .filter(
                MovimentoCaixa.conta_receber_id == conta.id,
                MovimentoCaixa.tipo == TipoMovCaixa.ENTRADA,
            )
            .all()
        )
        for entrada in entradas:
            caixa = db.get(Caixa, entrada.caixa_id)
            if caixa is None or caixa.status != StatusCaixa.ABERTO:
                continue
            db.add(
                MovimentoCaixa(
                    caixa_id=caixa.id,
                    tipo=TipoMovCaixa.SAIDA,
                    descricao=(
                        f"Estorno — O.S. Nº {os_obj.numero} cancelada"
                    ),
                    valor=entrada.valor,
                    usuario_id=None,
                )
            )


def registrar_saldo_devedor(
    db: Session,
    *,
    filial_id: int,
    cliente_id: int | None,
    valor,
    documento: str,
    venda_balcao_id: int | None = None,
    ordem_servico_id: int | None = None,
    parcelas: int = 1,
    descricao: str | None = None,
) -> list[ContaReceber]:
    """Cria títulos a receber para o valor ainda não pago na origem.

    Usado quando o cliente pagou só o sinal (falta o restante), em vendas
    FIADO e em pagamentos parcelados. Não lança movimento de caixa — o
    dinheiro ainda não foi recebido. A última parcela absorve o arredondamento.
    """
    total = _q(Decimal(valor or 0))
    if total <= 0:
        return []
    filial_origem = _filial_da_origem(
        db,
        filial_id=filial_id,
        ordem_servico_id=ordem_servico_id,
        venda_balcao_id=venda_balcao_id,
    )
    quantidade = max(int(parcelas or 1), 1)
    parcela_base = _q(total / quantidade)
    contas: list[ContaReceber] = []
    rotulo_padrao = descricao or f"Saldo a receber — {documento}"
    for indice in range(1, quantidade + 1):
        valor_parcela = (
            total - parcela_base * (quantidade - 1)
            if indice == quantidade
            else parcela_base
        )
        conta = ContaReceber(
            filial_id=filial_origem,
            cliente_id=cliente_id,
            venda_balcao_id=venda_balcao_id,
            ordem_servico_id=ordem_servico_id,
            descricao=(
                f"{rotulo_padrao} ({indice}/{quantidade})"
                if quantidade > 1
                else rotulo_padrao
            ),
            parcela=indice,
            total_parcelas=quantidade,
            vencimento=date.today() + timedelta(days=30 * (indice - 1)),
            valor=_q(valor_parcela),
            valor_pago=Decimal("0.00"),
            status=StatusConta.ABERTA,
        )
        db.add(conta)
        contas.append(conta)
    db.flush()  # IDs disponíveis para a transação do documento
    return contas
