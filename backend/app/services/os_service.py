"""Serviços de Ordem de Serviço e Orçamento (PRD v2.0 §2.1, fluxo OS).

Regra central: orçamento e OS são registros de `ordem_servico` distinguidos por
`tipo`. A conversão de orçamento em OS cria um novo registro `os` com
`orcamento_origem_id` apontando para o orçamento e marca o original como
`convertido`. Todos os valores monetários são `Decimal` (nunca float).
"""

import logging
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.fuso import hoje_local
from app.models.cadastros import Cliente, Funcionario, Produto
from app.models.enums import (
    DecisaoArte,
    RefacaoErro,
    StatusOs,
    StatusPedido,
    TipoItemOs,
    TipoOs,
)
from app.models.movimento import (
    ArteAprovacao,
    ArteVersao,
    OrdemServico,
    OrdemServicoItem,
    OrdemServicoItemCotacao,
    PedidoCompra,
    PedidoCompraItem,
)
from app.schemas.movimento import OsCreate, OsItemIn, OsItemOut, OsOut, OsUpdate
from app.services import adiantamento_service, custo_service, precificacao, tenants
from app.services.precificacao_documento import (
    gerar_snapshot,
    resolver_preco_linha,
    resolver_regras_dos_itens,
)
from app.services.regra_preco_service import RegraResolvida

logger = logging.getLogger(__name__)

_TWO = Decimal("0.01")


def _q(v: Decimal) -> Decimal:
    return v.quantize(_TWO, rounding=ROUND_HALF_UP)


def _sincronizar_quadro(
    db: Session,
    os_obj,
    usuario_id: int | None = None,
    *,
    origem_os_id: int | None = None,
    arquivar: bool = False,
) -> None:
    """RN2: espelha a OS no quadro de Projetos (import local evita ciclo)."""
    from app.services import projetos_service

    projetos_service.sincronizar_cartao_da_os(
        db,
        os_obj=os_obj,
        usuario_id=usuario_id,
        origem_os_id=origem_os_id,
        arquivar=arquivar,
    )


def _erro_integridade() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Dados inválidos: referência inexistente ou violação de unicidade.",
    )


def _exigir_cliente_liberado(
    db: Session,
    *,
    filial_id: int | None,
    cliente_id: int | None,
    exigir_existente: bool = False,
) -> None:
    """Gate operacional: cliente bloqueado não inicia novos pedidos.

    Cliente avulso (sem cadastro) não tem flag. O filtro por `filial_id`
    impede que um flag de outro inquilino bloqueie este pedido — o gestor da
    matriz (`filial_id` nulo) consulta todas as filiais do SEU inquilino
    (`filial_id == None` em SQL nunca casaria e o bloqueio era ignorado).
    Venda de balcão NÃO passa por aqui — serviço rápido continua livre.

    `exigir_existente=True` (entrada de OS, 0.6.33): o cliente informado
    PRECISA existir no escopo do inquilino/filial e estar ativo — antes um id
    de outro inquilino era gravado e o nome do cadastro alheio vazava na
    resposta. Os demais chamadores (status/conversão de OS já gravada)
    mantêm o comportamento tolerante.
    """
    if not cliente_id:
        return
    cliente = (
        db.query(Cliente)
        .filter(
            Cliente.id == cliente_id,
            tenants.criterio_filial(db, Cliente.filial_id, filial_id),
        )
        .first()
    )
    if cliente is None:
        if exigir_existente:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cliente não encontrado nesta empresa/filial.",
            )
        return
    if not cliente.ativo and exigir_existente:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cliente excluído: recupere o cadastro ou escolha outro.",
        )
    if cliente.bloqueio_pedidos:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Consultar financeiro: cliente bloqueado para novos pedidos.",
        )


def _exigir_referencia(
    db: Session, model, valor: int | None, rotulo: str, *, filial_id: int | None
) -> None:
    """FK opcional da OS precisa existir no inquilino (e estar ativa).

    0.6.33: vendedor/atendente/produto de outro inquilino (ou inativo) era
    aceito sem checagem e os nomes relacionados vazavam na serialização.
    """
    if valor is None:
        return
    obj = (
        db.query(model)
        .filter(
            model.id == valor,
            tenants.criterio_filial(db, model.filial_id, filial_id),
        )
        .first()
    )
    if obj is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{rotulo} não encontrado nesta empresa/filial.",
        )
    if hasattr(obj, "ativo") and not obj.ativo:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{rotulo} excluído/desativado: escolha outro ou recupere o cadastro.",
        )


def _validar_referencias_os(
    db: Session,
    *,
    filial_id: int | None,
    cliente_id: int | None,
    vendedor_id: int | None,
    atendente_id: int | None,
    itens,
) -> None:
    """Valida cliente/vendedor/atendente/produtos de uma OS antes de gravar."""
    _exigir_cliente_liberado(
        db, filial_id=filial_id, cliente_id=cliente_id, exigir_existente=True
    )
    _exigir_referencia(db, Funcionario, vendedor_id, "Vendedor", filial_id=filial_id)
    _exigir_referencia(db, Funcionario, atendente_id, "Atendente", filial_id=filial_id)
    vistos: set[int] = set()
    for item in itens:
        produto_id = getattr(item, "produto_id", None)
        if produto_id is not None and produto_id not in vistos:
            vistos.add(produto_id)
            _exigir_referencia(db, Produto, produto_id, "Produto", filial_id=filial_id)


def _aplicar_dados_item(
    item: OrdemServicoItem,
    payload: OsItemIn,
    seq: int,
    resolvida: RegraResolvida | None = None,
    *,
    db: Session | None = None,
    filial_id: int | None = None,
) -> None:
    """Aplica os campos editáveis do item, preservando o histórico da cotação.

    `snapshot_preco`, `cotacoes`, `executado` e o rastreio `OsTerceirizado` não
    vêm no payload da UI e pertencem ao registro gravado — nunca devem ser
    sobrescritos num PUT.
    """
    # Item de fornecedor: o preço é soberania de `cotacao_service` (snapshot
    # VO). Nunca deixar o motor sobrescrever a cotação já selecionada.
    # VF digitado diretamente na grade: sem cotação lançada, o servidor gera
    # o snapshot (CP/VO) com os parâmetros vigentes da filial.
    vf_manual = (
        payload.tipo == TipoItemOs.FORNECEDOR
        and payload.vf is not None
        and payload.vf > 0
        and item.snapshot_preco is None
        and db is not None
        and filial_id is not None
    )
    if vf_manual:
        parametros = precificacao.parametros(db, filial_id=filial_id)
        vf_tipo = getattr(payload, "vf_tipo", "unitario") or "unitario"
        item.snapshot_preco = precificacao.snapshot_item_terceirizado(
            payload.vf,
            parametros["acrescimo_fornecedor_pct"],
            parametros["markup_orcamento_pct"],
            quantidade=payload.quantidade,
            vf_tipo=vf_tipo,
        )
        unitario = Decimal(item.snapshot_preco["vo_unitario"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        base_total = (
            Decimal(item.snapshot_preco["vo_total"])
            if vf_tipo == "total"
            else unitario * payload.quantidade
        )
        total = _q(base_total - payload.desconto)
        if total < 0:
            total = Decimal("0.00")
        explicacao = []
    else:
        regra_efetiva = (
            resolvida.regra if resolvida is not None else payload.regra_preco
        )
        usa_motor = regra_efetiva is not None and payload.tipo != TipoItemOs.FORNECEDOR
        if payload.tipo == TipoItemOs.FORNECEDOR and item.snapshot_preco is not None:
            # 0.6.36: preço de fornecedor é soberania da cotação selecionada.
            # A grade pode mudar quantidade/desconto, nunca o VO calculado
            # (antes o valor do cliente sobrescrevia a cotação aprovada).
            unitario = item.valor_unitario
            if str(item.snapshot_preco.get("vf_tipo") or "unitario") == "total":
                base_total = Decimal(
                    item.snapshot_preco.get("vo_total") or unitario * payload.quantidade
                )
            else:
                base_total = unitario * payload.quantidade
            total = _q(base_total - payload.desconto)
            if total < 0:
                total = Decimal("0.00")
            explicacao = []
        elif usa_motor:
            unitario, total, explicacao = resolver_preco_linha(
                valor_unitario=payload.valor_unitario,
                quantidade=payload.quantidade,
                desconto=payload.desconto,
                regra=regra_efetiva,
            )
        else:
            total = _q(payload.valor_unitario * payload.quantidade - payload.desconto)
            if total < 0:
                total = Decimal("0.00")
            unitario, explicacao = payload.valor_unitario, []
    item.seq = seq
    item.produto_id = payload.produto_id
    item.descricao_avulsa = payload.descricao_avulsa
    item.quantidade = payload.quantidade.quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )
    item.dimensoes = payload.dimensoes
    item.valor_unitario = unitario
    item.desconto = payload.desconto
    item.valor_total = total
    item.tipo = payload.tipo
    # Transiente: devolvido na resposta (guia RF-VR-14 em V0).
    item._explicacao = explicacao
    if resolvida is not None and usa_motor:
        item.preco_snapshot = gerar_snapshot(
            origem=resolvida.origem,
            regra_id=resolvida.regra_id,
            tabela_id=resolvida.tabela_id,
            unitario=unitario,
            total=total,
            desconto=payload.desconto,
            explicacao=explicacao,
            vigencia_inicio=resolvida.vigencia_inicio,
            vigencia_fim=resolvida.vigencia_fim,
        )


def _montar_item(
    payload: OsItemIn,
    seq: int,
    resolvida: RegraResolvida | None = None,
    *,
    db: Session | None = None,
    filial_id: int | None = None,
) -> OrdemServicoItem:
    item = OrdemServicoItem()
    _aplicar_dados_item(item, payload, seq, resolvida, db=db, filial_id=filial_id)
    return item


def _montar_itens(
    itens: list[OsItemIn],
    resolvidas: list[RegraResolvida | None] | None = None,
    *,
    db: Session | None = None,
    filial_id: int | None = None,
) -> list[OrdemServicoItem]:
    resolvidas = resolvidas or [None] * len(itens)
    montados: list[OrdemServicoItem] = []
    for indice, item in enumerate(itens):
        montados.append(
            _montar_item(
                item, indice + 1, resolvidas[indice], db=db, filial_id=filial_id
            )
        )
    return montados


def _mesclar_itens(
    atuais: list[OrdemServicoItem],
    payloads: list[OsItemIn],
    resolvidas: list[RegraResolvida | None] | None = None,
    *,
    db: Session | None = None,
    filial_id: int | None = None,
) -> list[OrdemServicoItem]:
    """Mescla a lista enviada pela UI com os itens já gravados.

    A UI reenvia todos os itens no PUT. Substituir a coleção inteira (como era
    feito) disparava `delete-orphan` e apagava cotações, `snapshot_preco` e o
    rastreio de terceirizado — a conversão posterior falhava com 409. Itens com
    `id` conhecido são atualizados no lugar; os demais são criados; os que
    saíram da lista são removidos pelo próprio cascade.
    """
    # `seq` é UNIQUE por OS: usa valores temporários negativos para não violar
    # a constraint no meio de uma reordenação (ex.: trocar item 1 pelo 2).
    for posicao, item in enumerate(atuais, start=1):
        item.seq = -posicao
    if db is not None:
        # O flush precisa ir ao BANCO, não só ao objeto em memória: sem ele, o
        # UnitOfWork insere os itens novos (seq positivo) ANTES de atualizar/
        # apagar os antigos e viola a UNIQUE (ordem_servico_id, seq) — era o
        # 500 ao trocar o único item da OS por um item novo sem `id`.
        db.flush()

    por_id = {item.id: item for item in atuais}
    usados: set[int] = set()
    resultado: list[OrdemServicoItem] = []
    resolvidas = resolvidas or [None] * len(payloads)
    for seq, payload in enumerate(payloads, start=1):
        resolvida = resolvidas[seq - 1]
        existente = por_id.get(payload.id) if payload.id is not None else None
        if existente is not None and existente.id not in usados:
            _aplicar_dados_item(
                existente, payload, seq, resolvida, db=db, filial_id=filial_id
            )
            usados.add(existente.id)
            resultado.append(existente)
        else:
            # id desconhecido/duplicado = item novo (nunca reaproveita outro OS).
            resultado.append(
                _montar_item(payload, seq, resolvida, db=db, filial_id=filial_id)
            )
    return resultado


def _totais(
    itens: list[OrdemServicoItem], desconto: Decimal
) -> tuple[Decimal, Decimal]:
    valor_itens = _q(sum((i.valor_total for i in itens), Decimal(0)))
    if desconto > valor_itens:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="O desconto não pode ser maior que o valor dos itens.",
        )
    return valor_itens, _q(valor_itens - desconto)


def _anexar_custo_ao_snapshot(
    db: Session,
    filial_id: int,
    itens: list[OrdemServicoItem],
    resolvidas: list[RegraResolvida | None],
) -> None:
    """V2: grava custo/margem no snapshot quando há ficha de consumo vigente."""
    for item, resolvida in zip(itens, resolvidas):
        if resolvida is None or item.preco_snapshot is None:
            continue
        custo, margem = custo_service.custo_e_margem(
            db,
            filial_id=filial_id,
            produto_id=item.produto_id,
            preco_unitario=item.valor_unitario,
        )
        if custo is not None:
            item.preco_snapshot["custo_unitario"] = str(custo)
            item.preco_snapshot["margem_bruta"] = (
                str(margem) if margem is not None else None
            )


def _para_out(os: OrdemServico) -> OsOut:
    dados = {c.name: getattr(os, c.name) for c in os.__table__.columns}
    dados["cliente_nome"] = os.cliente.nome_razao if os.cliente else None
    dados["vendedor_nome"] = os.vendedor.nome if os.vendedor else None
    dados["atendente_nome"] = os.atendente.nome if os.atendente else None
    valor_total = Decimal(dados.get("valor_total") or 0)
    valor_sinal = dados.get("valor_sinal")
    if valor_sinal is not None:
        saldo = valor_total - Decimal(valor_sinal)
        dados["saldo"] = saldo if saldo > 0 else Decimal("0.00")
    else:
        dados["saldo"] = valor_total
    itens_out = []
    for item in os.itens:
        dados_item = {c.name: getattr(item, c.name) for c in item.__table__.columns}
        dados_item["explicacao"] = getattr(item, "_explicacao", [])
        dados_item["regra_aplicada"] = item.preco_snapshot
        saida = OsItemOut.model_validate(dados_item)
        if item.tipo == TipoItemOs.FORNECEDOR:
            # Estado derivado (PRD §3.2.2): sem snapshot, o item está
            # "aguardando" (cotações ficam no orçamento — aqui o snapshot é a
            # prova de que foi cotado e selecionado).
            saida.estado_cotacao = "cotado" if item.snapshot_preco else "aguardando"
        itens_out.append(saida)
    dados["itens"] = itens_out
    return OsOut.model_validate(dados)


def _carregar(db: Session, os_id: int, *, filial_id: int) -> OrdemServico:
    """Carrega SEM filtro de exclusão (restaurar/excluir precisam ver)."""
    os_obj = (
        db.query(OrdemServico)
        .options(
            joinedload(OrdemServico.cliente),
            joinedload(OrdemServico.vendedor),
            joinedload(OrdemServico.atendente),
            selectinload(OrdemServico.itens),
            selectinload(OrdemServico.itens).selectinload(OrdemServicoItem.cotacoes),
        )
        .filter(
            OrdemServico.id == os_id,
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
        )
        .first()
    )
    if not os_obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ordem de serviço não encontrada.",
        )
    return os_obj


def buscar(db: Session, os_id: int, *, filial_id: int) -> OrdemServico:
    """Detalhe/edição: OS excluída (ativo=false) é invisível — 404 (0.6.32)."""
    os_obj = _carregar(db, os_id, filial_id=filial_id)
    if not os_obj.ativo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ordem de serviço não encontrada.",
        )
    return os_obj


def criar(db: Session, *, filial_id: int, usuario_id: int, dados: OsCreate) -> OsOut:
    resolvidas = resolver_regras_dos_itens(
        db,
        filial_id=filial_id,
        cliente_id=dados.cliente_id,
        itens=dados.itens,
    )
    itens = _montar_itens(dados.itens, resolvidas, db=db, filial_id=filial_id)
    _anexar_custo_ao_snapshot(db, filial_id, itens, resolvidas)
    valor_itens, valor_total = _totais(itens, dados.desconto)
    _validar_referencias_os(
        db,
        filial_id=filial_id,
        cliente_id=dados.cliente_id,
        vendedor_id=dados.vendedor_id,
        atendente_id=dados.atendente_id,
        itens=dados.itens,
    )
    os_obj = OrdemServico(
        filial_id=tenants.filial_de_gravacao(db, filial_id),
        tipo=dados.tipo,
        status=StatusOs.ABERTO,
        # Dia local da unidade, nao current_date() do banco (UTC no
        # servidor): dashboard/relatorios agrupam por hoje_local().
        data_emissao=hoje_local(),
        cliente_id=dados.cliente_id,
        cliente_nome_avulso=((dados.cliente_nome_avulso or "").strip() or None),
        vendedor_id=dados.vendedor_id,
        atendente_id=dados.atendente_id,
        data_previsao_entrega=dados.data_previsao_entrega,
        desconto=dados.desconto,
        valor_itens=valor_itens,
        valor_total=valor_total,
        forma_pagamento=dados.forma_pagamento,
        valor_sinal=dados.valor_sinal,
        forma_sinal=dados.forma_sinal,
        observacoes=dados.observacoes,
        criado_por=usuario_id,
        itens=itens,
    )
    db.add(os_obj)
    try:
        db.flush()  # garante os_obj.id para o lançamento de adiantamento
        if dados.tipo == TipoOs.OS:
            cliente = db.get(Cliente, dados.cliente_id) if dados.cliente_id else None
            adiantamento = adiantamento_service.exigir_e_registrar(
                db,
                filial_id=filial_id,
                usuario_id=usuario_id,
                cliente=cliente,
                valor_total=valor_total,
                confirmado=dados.pagamento_confirmado,
                documento=f"O.S. #{os_obj.id}",
                ordem_servico_id=os_obj.id,
            )
            if adiantamento is not None:
                # Cliente com sinal/adiantamento: o restante fica a receber e
                # `valor_sinal` passa a refletir o valor realmente recebido.
                os_obj.valor_sinal = adiantamento.valor
                adiantamento_service.registrar_saldo_devedor(
                    db,
                    filial_id=filial_id,
                    cliente_id=dados.cliente_id,
                    valor=valor_total - adiantamento.valor,
                    documento=f"O.S. #{os_obj.numero or os_obj.id}",
                    ordem_servico_id=os_obj.id,
                )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise _erro_integridade() from exc
    db.refresh(os_obj)
    # RN2: cartão no quadro (best-effort após o commit — nunca derruba a OS).
    try:
        _sincronizar_quadro(db, os_obj, usuario_id)
        db.commit()
        db.refresh(os_obj)
    except Exception:
        db.rollback()
        logger.exception("Falha ao sincronizar OS %s no quadro", os_obj.id)
    return _para_out(os_obj)


def atualizar(
    db: Session,
    *,
    filial_id: int,
    os_id: int,
    dados: OsUpdate,
) -> OsOut:
    os_obj = buscar(db, os_id, filial_id=filial_id)
    if os_obj.status in (StatusOs.ENTREGUE, StatusOs.CANCELADO, StatusOs.CONVERTIDO):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Ordem de serviço {os_obj.status.value} não pode ser alterada.",
        )

    campos = dados.model_dump(exclude_unset=True)
    if os_obj.status in (StatusOs.PRODUCAO, StatusOs.PRONTA):
        # 0.6.36: em produção/pronta só o cabeçalho informativo muda — itens,
        # valores e sinal já foram executados.
        permitidos = {"observacoes", "data_previsao_entrega"}
        bloqueados = sorted(set(campos) - permitidos)
        if bloqueados:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Ordem de serviço {os_obj.status.value} só permite alterar "
                    "observações e prazo: " + ", ".join(bloqueados)
                ),
            )
    # Só valida o que está MUDANDO (0.6.33): uma OS legada com referência
    # antiga continua editável; referência nova precisa existir no inquilino.
    if "cliente_id" in campos:
        _exigir_cliente_liberado(
            db,
            filial_id=filial_id,
            cliente_id=campos["cliente_id"],
            exigir_existente=True,
        )
    if "vendedor_id" in campos:
        _exigir_referencia(
            db, Funcionario, campos["vendedor_id"], "Vendedor", filial_id=filial_id
        )
    if "atendente_id" in campos:
        _exigir_referencia(
            db, Funcionario, campos["atendente_id"], "Atendente", filial_id=filial_id
        )
    if "cliente_id" in campos and "cliente_nome_avulso" not in campos:
        # Cliente cadastrado e nome avulso não coexistem (0.6.33).
        os_obj.cliente_nome_avulso = None

    for campo in (
        "cliente_id",
        "cliente_nome_avulso",
        "vendedor_id",
        "atendente_id",
        "forma_pagamento",
        "valor_sinal",
        "forma_sinal",
    ):
        if campo in campos:
            setattr(os_obj, campo, campos[campo])
    if "data_previsao_entrega" in campos:
        os_obj.data_previsao_entrega = dados.data_previsao_entrega
    if "observacoes" in campos:
        os_obj.observacoes = dados.observacoes

    desconto = dados.desconto if "desconto" in campos else os_obj.desconto
    if "itens" in campos:
        if dados.itens is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A lista de itens não pode ser nula.",
            )
        # 0.6.35: item com consumo baixado ou terceirizado não pode sumir do
        # payload — o delete-orphan apagaria esse histórico em cascata, sem
        # estorno de estoque.
        from app.models.movimento import OsTerceirizado
        from app.models.producao import OsItemConsumo

        ids_atuais = {i.id for i in os_obj.itens if i.id is not None}
        ids_enviados = {i.id for i in dados.itens if i.id is not None}
        if ids_atuais:
            executados = {
                linha[0]
                for linha in db.query(OsItemConsumo.ordem_servico_item_id)
                .filter(
                    OsItemConsumo.ordem_servico_item_id.in_(ids_atuais),
                    OsItemConsumo.baixado_em.isnot(None),
                )
                .all()
            } | {
                linha[0]
                for linha in db.query(OsTerceirizado.item_id)
                .filter(OsTerceirizado.item_id.in_(ids_atuais))
                .all()
            }
            removidos = executados - ids_enviados
            if removidos:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Itens com consumo baixado ou terceirização não podem ser "
                        "removidos da O.S. (apagaria o histórico de produção): "
                        + ", ".join(f"#{i}" for i in sorted(removidos))
                    ),
                )
        # Mescla por `id`: substituir a coleção apagaria cotações/snapshot.
        resolvidas = resolver_regras_dos_itens(
            db,
            filial_id=filial_id,
            cliente_id=os_obj.cliente_id,
            itens=dados.itens,
        )
        for item in dados.itens:
            if item.produto_id is not None:
                _exigir_referencia(
                    db, Produto, item.produto_id, "Produto", filial_id=filial_id
                )
        os_obj.itens = _mesclar_itens(
            list(os_obj.itens), dados.itens, resolvidas, db=db, filial_id=filial_id
        )
        _anexar_custo_ao_snapshot(db, filial_id, os_obj.itens, resolvidas)
    valor_itens, valor_total = _totais(os_obj.itens, desconto)
    os_obj.desconto = desconto
    os_obj.valor_itens = valor_itens
    os_obj.valor_total = valor_total

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _erro_integridade() from exc
    db.refresh(os_obj)
    # RN2: quadro é espelho — best-effort após o commit, como no criar.
    try:
        _sincronizar_quadro(db, os_obj, os_obj.criado_por)
        db.commit()
        db.refresh(os_obj)
    except Exception:
        db.rollback()
        logger.exception("Falha ao sincronizar OS %s no quadro", os_id)
    return _para_out(os_obj)


_TRANSICOES: dict[StatusOs, set[StatusOs]] = {
    StatusOs.ABERTO: {
        StatusOs.AGUARDANDO_ARTE,
        StatusOs.AGUARDANDO_APROVACAO,
        StatusOs.APROVADO,
        StatusOs.PRODUCAO,
        StatusOs.PRONTA,
        StatusOs.ENTREGUE,
        StatusOs.CANCELADO,
    },
    # M3 (§3.5): a arte chegou e aguarda o cliente decidir; o cancelamento
    # continua possível enquanto a produção não começou. PRODUCAO entra no
    # conjunto para o GATE responder (409 "sem arte aprovada") em vez de um
    # "transição inválida" menos instrutivo — produção só passa com arte
    # aprovada, e arte aprovada move o status para APROVADO antes.
    StatusOs.AGUARDANDO_ARTE: {
        StatusOs.AGUARDANDO_APROVACAO,
        StatusOs.PRODUCAO,
        StatusOs.CANCELADO,
    },
    StatusOs.AGUARDANDO_APROVACAO: {
        StatusOs.APROVADO,
        StatusOs.AGUARDANDO_ARTE,
        StatusOs.PRODUCAO,
        StatusOs.CANCELADO,
    },
    StatusOs.APROVADO: {
        StatusOs.PRODUCAO,
        StatusOs.PRONTA,
        StatusOs.ENTREGUE,
        StatusOs.CANCELADO,
    },
    StatusOs.PRODUCAO: {StatusOs.PRONTA, StatusOs.ENTREGUE, StatusOs.CANCELADO},
    StatusOs.PRONTA: {StatusOs.ENTREGUE, StatusOs.CANCELADO},
    StatusOs.ENTREGUE: set(),
    StatusOs.CANCELADO: set(),
    StatusOs.CONVERTIDO: set(),
}


def mudar_status(
    db: Session,
    *,
    filial_id: int,
    os_id: int,
    novo: StatusOs,
) -> OsOut:
    os_obj = buscar(db, os_id, filial_id=filial_id)

    if os_obj.tipo == TipoOs.ORCAMENTO:
        permitidos: set[StatusOs] = (
            {StatusOs.CANCELADO} if os_obj.status == StatusOs.ABERTO else set()
        )
    else:
        permitidos = _TRANSICOES.get(os_obj.status, set())

    if novo not in permitidos:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Transição de status inválida: {os_obj.status.value} → {novo.value}.",
        )

    if novo != StatusOs.CANCELADO:
        _exigir_cliente_liberado(db, filial_id=filial_id, cliente_id=os_obj.cliente_id)

    # M3 (§3.5): não inicia produção sem arte aprovada.
    if novo == StatusOs.PRODUCAO:
        from app.services import arte_service

        estado = arte_service.estado_arte(db, os_id=os_id)
        if estado != "aprovada":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Produção não inicia sem arte aprovada pelo cliente "
                    f"(estado da arte: {estado}). Envie a versão e registre a "
                    "aprovação na tela de Arte."
                ),
            )

    # V2: ao entrar em produção, congela o consumo previsto dos itens que têm
    # ficha vigente. Item avulso/sem ficha não gera nada — o status continua
    # funcionando exatamente como antes (RF-VR-20, opt-in).
    if novo == StatusOs.PRODUCAO:
        from app.services import producao_service

        for item in os_obj.itens:
            producao_service.prever_consumo(db, filial_id=os_obj.filial_id, item=item)

    if novo == StatusOs.CANCELADO:
        # 0.6.36: cancelar estorna o financeiro do sinal/saldo e cancela o
        # pedido de compra ainda aberto (estoque não volta: material já
        # consumido na produção).
        adiantamento_service.estornar_da_os(db, os_obj)
        db.query(PedidoCompra).filter(
            PedidoCompra.os_origem_id == os_obj.id,
            PedidoCompra.status == StatusPedido.ABERTO,
        ).update(
            {PedidoCompra.status: StatusPedido.CANCELADO}, synchronize_session=False
        )
    os_obj.status = novo
    hoje = hoje_local()
    if novo == StatusOs.PRONTA and not os_obj.data_conclusao:
        os_obj.data_conclusao = hoje
    if novo == StatusOs.ENTREGUE and not os_obj.data_entrega:
        os_obj.data_entrega = hoje
    _sincronizar_quadro(db, os_obj, os_obj.criado_por)
    db.commit()
    db.refresh(os_obj)
    return _para_out(os_obj)


def converter_em_os(
    db: Session,
    *,
    filial_id: int,
    orcamento_id: int,
    usuario_id: int,
    pagamento_confirmado: bool = False,
) -> OsOut:
    orcamento = buscar(db, orcamento_id, filial_id=filial_id)
    if orcamento.tipo != TipoOs.ORCAMENTO:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Somente orçamentos podem ser convertidos em ordem de serviço.",
        )
    # 0.6.36: serializa conversões concorrentes do MESMO orçamento (antes a
    # checagem de status era read-then-write e duas OS podiam nascer dele).
    db.query(OrdemServico).filter(
        OrdemServico.id == orcamento_id
    ).with_for_update().first()
    db.refresh(orcamento)
    if orcamento.status != StatusOs.ABERTO:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Orçamento deve estar aberto para ser convertido em OS.",
        )

    # M1 (§3.2.2): item de fornecedor SEM cotação selecionada não pode virar
    # OS — iria ao cliente com valor 0. Bloqueia a aprovação com orientação.
    pendentes = [
        (i.descricao_avulsa or f"item {i.seq}").strip()
        for i in orcamento.itens
        if i.tipo == TipoItemOs.FORNECEDOR
        and not any(c.selecionada for c in i.cotacoes)
    ]
    if pendentes:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "O orçamento tem item de fornecedor sem cotação selecionada: "
                + "; ".join(pendentes)
                + ". Lance e selecione a cotação antes de aprovar."
            ),
        )

    _exigir_cliente_liberado(db, filial_id=filial_id, cliente_id=orcamento.cliente_id)

    nova = OrdemServico(
        # A O.S. aprovada nasce na filial do PRÓPRIO orçamento: é ela que a
        # produção vai executar. O gestor/matriz pode aprovar um orçamento de
        # filial irmã, mas a O.S. precisa ficar com quem vai produzir.
        filial_id=orcamento.filial_id,
        tipo=TipoOs.OS,
        status=StatusOs.ABERTO,
        data_emissao=hoje_local(),
        orcamento_origem_id=orcamento.id,
        cliente_id=orcamento.cliente_id,
        cliente_nome_avulso=orcamento.cliente_nome_avulso,
        vendedor_id=orcamento.vendedor_id,
        atendente_id=orcamento.atendente_id,
        data_previsao_entrega=orcamento.data_previsao_entrega,
        desconto=orcamento.desconto,
        valor_itens=orcamento.valor_itens,
        valor_total=orcamento.valor_total,
        forma_pagamento=orcamento.forma_pagamento,
        valor_sinal=orcamento.valor_sinal,
        forma_sinal=orcamento.forma_sinal,
        observacoes=orcamento.observacoes,
        criado_por=orcamento.criado_por,
        itens=[
            OrdemServicoItem(
                seq=i.seq,
                produto_id=i.produto_id,
                descricao_avulsa=i.descricao_avulsa,
                quantidade=i.quantidade,
                dimensoes=i.dimensoes,
                valor_unitario=i.valor_unitario,
                desconto=i.desconto,
                valor_total=i.valor_total,
                executado=i.executado,
                tipo=i.tipo,
                snapshot_preco=i.snapshot_preco,
                # Explicação da regra aplicada ao preço: sem ela a OS nova
                # perdia a rastreabilidade do preço do orçamento (0.6.35).
                preco_snapshot=i.preco_snapshot,
            )
            for i in orcamento.itens
        ],
    )
    orcamento.status = StatusOs.CONVERTIDO
    db.add(nova)
    try:
        db.flush()  # garante nova.id para o lançamento de adiantamento
        # M1 (§3.2.2 item 7): a aprovação gera pedido de compra em rascunho
        # por fornecedor, com o VF cotado (ver §3.7). As cotações ficam nos
        # itens do ORÇAMENTO (histórico/auditoria) — é de lá que se lê.
        _gerar_pedidos_de_compra(
            db,
            filial_id=filial_id,
            usuario_id=usuario_id,
            os_nova=nova,
            orcamento=orcamento,
        )
        adiantamento = adiantamento_service.exigir_e_registrar(
            db,
            filial_id=filial_id,
            usuario_id=usuario_id,
            cliente=orcamento.cliente,
            valor_total=orcamento.valor_total,
            confirmado=pagamento_confirmado,
            documento=f"O.S. #{nova.id}",
            ordem_servico_id=nova.id,
        )
        if adiantamento is not None:
            nova.valor_sinal = adiantamento.valor
            adiantamento_service.registrar_saldo_devedor(
                db,
                filial_id=filial_id,
                cliente_id=orcamento.cliente_id,
                valor=orcamento.valor_total - adiantamento.valor,
                documento=f"O.S. #{nova.numero or nova.id}",
                ordem_servico_id=nova.id,
            )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise _erro_integridade() from exc
    db.refresh(nova)
    # RN2: o cartão do orçamento é reassociado à nova OS (best-effort pós-commit).
    try:
        _sincronizar_quadro(db, nova, usuario_id, origem_os_id=orcamento.id)
        db.commit()
        db.refresh(nova)
    except Exception:
        db.rollback()
        logger.exception("Falha ao sincronizar conversão %s no quadro", nova.id)
    return _para_out(nova)


def _gerar_pedidos_de_compra(
    db: Session,
    *,
    filial_id: int,
    usuario_id: int,
    os_nova: OrdemServico,
    orcamento: OrdemServico,
) -> None:
    """Pedido de compra em rascunho por fornecedor (M1, §3.2.2 item 7).

    Cada cotação selecionada do ORÇAMENTO vira um item de pedido ao fornecedor
    com o **VF cotado** (o valor interno — nunca vai ao cliente); o pedido fica
    ABERTO/rascunho, ligado à OS por `os_origem_id`, e a cotação recebe
    `pedido_item_id` (o recebimento fecha o ciclo em §3.7).
    """
    por_fornecedor: dict[int, list[tuple[OrdemServicoItem, object]]] = {}
    for item in orcamento.itens:
        if item.tipo != TipoItemOs.FORNECEDOR:
            continue
        selecionada = next((c for c in item.cotacoes if c.selecionada), None)
        if selecionada is None:
            continue  # bloqueado antes; aqui é só defesa
        por_fornecedor.setdefault(selecionada.fornecedor_id, []).append(
            (item, selecionada)
        )

    for fornecedor_id, pares in por_fornecedor.items():
        valor_total = sum((c.vf for _, c in pares), Decimal(0)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        prazo = min(
            (c.prazo_dias for _, c in pares if c.prazo_dias is not None),
            default=None,
        )
        pedido = PedidoCompra(
            # O pedido de compra nasce na filial da O.S. que o originou.
            filial_id=os_nova.filial_id,
            fornecedor_id=fornecedor_id,
            valor_total=valor_total,
            observacoes=f"Gerado da aprovação da O.S. #{os_nova.id} (item de fornecedor).",
            solicitante_id=usuario_id,
            os_origem_id=os_nova.id,
            status=StatusPedido.ABERTO,
            itens=[],
        )
        db.add(pedido)
        db.flush()  # id para os itens
        for seq, (item, cotacao) in enumerate(pares, start=1):
            item_pedido = PedidoCompraItem(
                pedido_compra_id=pedido.id,
                seq=seq,
                produto_id=None,  # serviço terceirizado: descrição avulsa
                descricao_avulsa=(
                    f"{item.descricao_avulsa or f'item {item.seq}'} — serviço de fornecedor"
                ),
                quantidade=Decimal(1),
                valor_unitario=cotacao.vf,
                valor_total=cotacao.vf,
            )
            db.add(item_pedido)
            db.flush()
            cotacao.pedido_item_id = item_pedido.id
        if prazo is not None:
            pedido.previsao_entrega = hoje_local() + timedelta(days=prazo)


def _copiar_itens(db: Session, origem: OrdemServico) -> list[OrdemServicoItem]:
    """Copia os itens recalculando o preço dos produtos (§3.10).

    - **Produto próprio**: usa o `preco_venda` vigente do catálogo (é o
      "recalculando preços" do PRD);
    - **Fornecedor**: mantém o snapshot do VO (o VF veio da cotação do
      fornecedor) e **replica as cotações** com a seleção — sem isso o item
      nasceria "aguardando" e travaria a aprovação;
    - **Avulso**: mantém o valor combinado.
    """
    novos: list[OrdemServicoItem] = []
    for seq, item in enumerate(origem.itens, start=1):
        valor = Decimal(item.valor_unitario)
        if item.produto_id and item.tipo == TipoItemOs.PROPRIO:
            produto = db.get(Produto, item.produto_id)
            if produto is not None and produto.preco_venda is not None:
                valor = Decimal(produto.preco_venda)
        total = _q(valor * item.quantidade - item.desconto)
        if total < 0:
            total = Decimal("0.00")
        novo = OrdemServicoItem(
            seq=seq,
            produto_id=item.produto_id,
            descricao_avulsa=item.descricao_avulsa,
            quantidade=item.quantidade,
            dimensoes=item.dimensoes,
            valor_unitario=valor,
            desconto=item.desconto,
            valor_total=total,
            tipo=item.tipo,
            snapshot_preco=item.snapshot_preco,
        )
        for cot in item.cotacoes:
            novo.cotacoes.append(
                OrdemServicoItemCotacao(
                    fornecedor_id=cot.fornecedor_id,
                    vf=cot.vf,
                    vf_tipo=cot.vf_tipo or "unitario",
                    validade=cot.validade,
                    prazo_dias=cot.prazo_dias,
                    observacoes=cot.observacoes,
                    selecionada=cot.selecionada,
                    criado_por=cot.criado_por,
                )
            )
        novos.append(novo)
    return novos


def _replicar_arte_aprovada(
    db: Session, *, origem: OrdemServico, destino: OrdemServico, usuario_id: int
) -> bool:
    """Replica a arte **aprovada** para o destino (§3.10).

    "Repetir pedido … com os mesmos itens e arte aprovada": a reimpressão não
    exige nova aprovação do cliente. A versão aprovada é a última enviada
    (o estado deriva dela); o arquivo é o mesmo caminho (somente leitura).
    """
    from app.services import arte_service

    ultima = (
        db.query(ArteVersao)
        .filter(ArteVersao.os_id == origem.id)
        .order_by(ArteVersao.versao.desc())
        .first()
    )
    if ultima is None:
        return False
    if arte_service.estado_arte(db, os_id=origem.id) != "aprovada":
        return False

    nova = ArteVersao(
        filial_id=destino.filial_id,
        os_id=destino.id,
        versao=1,
        nome_arquivo=ultima.nome_arquivo,
        caminho=ultima.caminho,  # mesmo arquivo (somente leitura)
        hash_sha256=ultima.hash_sha256,
        tamanho_bytes=ultima.tamanho_bytes,
        criado_por=usuario_id,
    )
    db.add(nova)
    db.flush()
    db.add(
        ArteAprovacao(
            filial_id=destino.filial_id,
            versao_id=nova.id,
            decisao=DecisaoArte.APROVADA.value,
            comentarios=f"Arte aprovada replicada da O.S. #{origem.numero}.",
            criado_por=usuario_id,
        )
    )
    return True


def repetir_pedido(
    db: Session,
    *,
    filial_id: int,
    os_id: int,
    usuario_id: int,
    tipo: TipoOs | None = None,
    pagamento_confirmado: bool = False,
) -> OsOut:
    """Repete um pedido: nova O.S./orçamento com os mesmos itens (§3.10).

    A arte aprovada é replicada (a reimpressão não passa por nova prova) e os
    preços dos produtos são recalculados pelo catálogo vigente. A política de
    sinal do cliente vale como na criação quando o destino é O.S.
    """
    origem = buscar(db, os_id, filial_id=filial_id)
    novo_tipo = tipo or origem.tipo
    _exigir_cliente_liberado(db, filial_id=filial_id, cliente_id=origem.cliente_id)

    itens = _copiar_itens(db, origem)
    valor_itens, valor_total = _totais(itens, Decimal(origem.desconto))
    observacoes = f"Repetição da O.S. #{origem.numero}."
    if origem.observacoes:
        observacoes += f" {origem.observacoes}"

    novo = OrdemServico(
        # A repetição nasce na filial da O.S. de ORIGEM (mesma produção).
        filial_id=origem.filial_id,
        tipo=novo_tipo,
        status=StatusOs.ABERTO,
        data_emissao=hoje_local(),
        cliente_id=origem.cliente_id,
        # 0.6.35: avulso e sinal da origem também se repetem (antes a OS
        # repetida nascia sem cliente e sem sinal).
        cliente_nome_avulso=origem.cliente_nome_avulso,
        vendedor_id=origem.vendedor_id,
        atendente_id=origem.atendente_id,
        desconto=origem.desconto,
        valor_itens=valor_itens,
        valor_total=valor_total,
        forma_pagamento=origem.forma_pagamento,
        valor_sinal=origem.valor_sinal,
        forma_sinal=origem.forma_sinal,
        observacoes=observacoes,
        criado_por=usuario_id,
        itens=itens,
    )
    db.add(novo)
    try:
        db.flush()
        if novo_tipo == TipoOs.OS:
            cliente = db.get(Cliente, origem.cliente_id) if origem.cliente_id else None
            adiantamento = adiantamento_service.exigir_e_registrar(
                db,
                filial_id=filial_id,
                usuario_id=usuario_id,
                cliente=cliente,
                valor_total=valor_total,
                confirmado=pagamento_confirmado,
                documento=f"O.S. #{novo.id}",
                ordem_servico_id=novo.id,
            )
            if adiantamento is not None:
                # Mesmo tratamento da criação: o sinal registrado manda no
                # `valor_sinal` e o restante vira saldo devedor (0.6.35).
                novo.valor_sinal = adiantamento.valor
                adiantamento_service.registrar_saldo_devedor(
                    db,
                    filial_id=filial_id,
                    cliente_id=origem.cliente_id,
                    valor=valor_total - adiantamento.valor,
                    documento=f"O.S. #{novo.numero or novo.id}",
                    ordem_servico_id=novo.id,
                )
        replicou = _replicar_arte_aprovada(
            db, origem=origem, destino=novo, usuario_id=usuario_id
        )
        if replicou:
            novo.status = StatusOs.APROVADO
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise _erro_integridade() from exc
    db.refresh(novo)
    return _para_out(novo)


def criar_refacao(
    db: Session,
    *,
    filial_id: int,
    os_id: int,
    usuario_id: int,
    motivo: str,
    erro: RefacaoErro,
    responsavel_id: int | None = None,
    custo: Decimal | None = None,
) -> OsOut:
    """Cria a O.S. filha de refação (§3.10).

    A refação reexecuta o serviço: herda os itens (preços recalculados) e a
    arte aprovada, e guarda **motivo**, **responsável**, **custo** e a
    classificação do erro. Erro da **gráfica** não é cobrado do cliente
    (desconto de 100%); erro do **cliente** mantém o desconto original.
    Não aplica a política de sinal — não é uma venda nova.
    """
    origem = buscar(db, os_id, filial_id=filial_id)
    if origem.tipo != TipoOs.OS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Só uma ordem de serviço pode gerar refação.",
        )

    itens = _copiar_itens(db, origem)
    desconto = origem.desconto
    if erro == RefacaoErro.GRAFICA:
        # Erro da gráfica: o cliente não paga pela refação.
        valor_itens = _q(sum((i.valor_total for i in itens), Decimal(0)))
        desconto = valor_itens
    valor_itens, valor_total = _totais(itens, Decimal(desconto))

    motivo_txt = f"Refação da O.S. #{origem.numero} — {motivo.strip()}"
    if origem.observacoes:
        motivo_txt += f". {origem.observacoes}"

    nova = OrdemServico(
        # A refação nasce na filial da O.S. de ORIGEM (mesma produção).
        filial_id=origem.filial_id,
        tipo=TipoOs.OS,
        status=StatusOs.ABERTO,
        data_emissao=hoje_local(),
        cliente_id=origem.cliente_id,
        vendedor_id=origem.vendedor_id,
        atendente_id=origem.atendente_id,
        desconto=desconto,
        valor_itens=valor_itens,
        valor_total=valor_total,
        forma_pagamento=origem.forma_pagamento,
        observacoes=motivo_txt,
        criado_por=usuario_id,
        itens=itens,
        refacao_origem_id=origem.id,
        refacao_motivo=motivo.strip(),
        refacao_erro=erro.value,
        refacao_responsavel_id=responsavel_id,
        refacao_custo=_q(Decimal(custo)) if custo is not None else None,
    )
    db.add(nova)
    try:
        db.flush()
        replicou = _replicar_arte_aprovada(
            db, origem=origem, destino=nova, usuario_id=usuario_id
        )
        if replicou:
            nova.status = StatusOs.APROVADO
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise _erro_integridade() from exc
    db.refresh(nova)
    return _para_out(nova)


def excluir(db: Session, *, filial_id: int, os_id: int) -> None:
    """Exclusão lógica (0.6.32): desativa; some do sistema, volta com restaurar.

    É o que a UI apresenta como "excluir" (botão Excluir das telas de OS)
    — distinto de CANCELAR o fluxo (status=cancelado, via PATCH status,
    que continua visível/filtrável).
    """
    os_obj = buscar(db, os_id, filial_id=filial_id)  # excluída → 404
    os_obj.ativo = False
    # 0.6.36: link público da prova morre junto com a OS (antes continuava
    # válido até expirar, mesmo com a OS fora do sistema).
    from app.models.movimento import LinkPublico

    db.query(LinkPublico).filter(
        LinkPublico.os_id == os_obj.id, LinkPublico.usado.is_(False)
    ).update({LinkPublico.usado: True}, synchronize_session=False)
    _sincronizar_quadro(db, os_obj, os_obj.criado_por, arquivar=True)
    db.commit()


def restaurar(db: Session, *, filial_id: int, os_id: int) -> OrdemServico:
    """Recupera uma OS excluída (suporte/gerente — endpoint dedicado)."""
    os_obj = _carregar(db, os_id, filial_id=filial_id)
    if os_obj.ativo:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ordem de serviço não está excluída.",
        )
    os_obj.ativo = True
    _sincronizar_quadro(db, os_obj, os_obj.criado_por)
    db.commit()
    db.refresh(os_obj)
    return os_obj
