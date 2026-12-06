"""Transferência de estoque entre filiais — fluxo de dois passos (PRD §5.6).

- `registrar_saida`: origem baixa estoque (UPDATE ... WHERE saldo >= qtd) e
  grava kardex `TRANSFERENCIA_SAIDA`. Documento fica `enviada`.
- `confirmar_recebimento`: destino soma estoque e grava kardex
  `TRANSFERENCIA_ENTRADA`. Documento fica `recebida`.
- `cancelar`: estorna a saída na origem se ainda não recebida.

O estoque do destino só é somado após a confirmação. Sem transação
distribuída: cada filial escreve apenas no seu próprio `filial_id`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import false as sa_false
from sqlalchemy import text as sa_text
from sqlalchemy.orm import Session

from app.models.cadastros import MovimentoEstoque, Produto
from app.models.core import Filial
from app.models.enums import (
    EstadoTransferencia,
    OrigemMov,
    TipoMovEstoque,
)
from app.models.transferencia import TransferenciaEstoque
from app.services import tenants


def _saldo(db: Session, filial_id: int, produto_id: int) -> Decimal:
    valor = db.execute(
        sa_text(
            "SELECT saldo FROM produto_estoque WHERE filial_id = :f AND produto_id = :p"
        ),
        {"f": filial_id, "p": produto_id},
    ).scalar_one_or_none()
    return Decimal(valor or 0)


def _movimentar(
    db: Session,
    *,
    filial_id: int,
    produto_id: int,
    quantidade: Decimal,
    tipo: str,
    origem: OrigemMov,
    documento_id: int,
) -> None:
    # Lê o saldo ANTES da atualização: o kardex precisa do par de valores
    # real (anterior → posterior). Lendo depois, o UPDATE já havia mudado o
    # saldo e o kardex registrava um par distorcido.
    anterior = _saldo(db, filial_id, produto_id)
    if tipo == "saida":
        r = db.execute(
            sa_text(
                "UPDATE produto_estoque SET saldo = saldo - :q, atualizado_em = now() "
                "WHERE filial_id = :f AND produto_id = :p AND saldo >= :q"
            ),
            {"q": quantidade, "f": filial_id, "p": produto_id},
        )
        if getattr(r, "rowcount", 0) != 1:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="Estoque insuficiente na origem para transferir.",
            )
    else:
        r = db.execute(
            sa_text(
                "UPDATE produto_estoque SET saldo = saldo + :q, atualizado_em = now() "
                "WHERE filial_id = :f AND produto_id = :p"
            ),
            {"q": quantidade, "f": filial_id, "p": produto_id},
        )
        if getattr(r, "rowcount", 0) == 0:
            db.execute(
                sa_text(
                    "INSERT INTO produto_estoque (filial_id, produto_id, saldo) "
                    "VALUES (:f, :p, :q)"
                ),
                {"f": filial_id, "p": produto_id, "q": quantidade},
            )
    posterior = anterior - quantidade if tipo == "saida" else anterior + quantidade
    db.add(
        MovimentoEstoque(
            filial_id=tenants.filial_de_gravacao(db, filial_id),
            produto_id=produto_id,
            tipo=TipoMovEstoque.SAIDA if tipo == "saida" else TipoMovEstoque.ENTRADA,
            origem=origem,
            documento_id=documento_id,
            quantidade=quantidade,
            saldo_anterior=anterior,
            saldo_posterior=posterior,
            motivo=f"Transferência {tipo} #{documento_id}",
        )
    )


def _escopo(db: Session, filial_id: int | None):
    """Transferências visíveis ao usuário.

    * usuário de filial → transferências em que a filial é a origem OU o
      destino (comportamento de sempre);
    * gestor/matriz (`filial_id` NULO) → transferências **inteiramente dentro
      do seu inquilino** (origem E destino nas filiais do tenant): uma
      transferência legada entre empresas diferentes não pode aparecer — o
      nome da filial de outro inquilino seria vazamento.
    """
    consulta = db.query(TransferenciaEstoque)
    if filial_id is not None:
        return consulta.filter(
            (TransferenciaEstoque.filial_origem_id == filial_id)
            | (TransferenciaEstoque.filial_destino_id == filial_id)
        )
    filiais = tenants.escopo_filiais(db, filial_id)
    if filiais is None:
        return consulta  # single-tenant legado: sem escopo
    if not filiais:
        return consulta.filter(sa_false())
    return consulta.filter(
        TransferenciaEstoque.filial_origem_id.in_(filiais),
        TransferenciaEstoque.filial_destino_id.in_(filiais),
    )


def _filiais_de_acao(db: Session, filial_id: int | None) -> set[int] | None:
    """Filiais sobre as quais o usuário pode agir sobre a transferência.

    `None` = sem restrição (modo single-tenant legado).
    """
    if filial_id is not None:
        return {filial_id}
    escopo = tenants.escopo_filiais(db, filial_id)
    if escopo is None:
        return None
    return set(escopo)


def _filiais_nomeaveis(db: Session) -> set[int] | None:
    """Filiais cujo NOME pode ser exibido (as do próprio inquilino).

    `None` = sem restrição (modo single-tenant legado).
    """
    if not tenants.inquilino_configurado():
        return None
    return set(tenants.filiais_do_tenant(db))


def listar(
    db: Session, *, filial_id: int, limit: int = 50, offset: int = 0
) -> list[TransferenciaEstoque]:
    return (
        _escopo(db, filial_id)
        .order_by(TransferenciaEstoque.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )


def contar(db: Session, *, filial_id: int) -> int:
    """Total real (antes da paginação) para o `meta.total` da listagem."""
    return _escopo(db, filial_id).count()


def para_out(db: Session, doc: TransferenciaEstoque) -> dict:
    """Serializa o documento com os nomes resolvidos (evita IDs crus na tela).

    As consultas são pontuais (uma transferência por vez na escrita; no máximo
    `limit` na listagem) e usam `get` — o custo é desprezível frente à utilidade
    de mostrar "Papel Couché" em vez de "produto_id=42".
    """
    origem = db.get(Filial, doc.filial_origem_id)
    destino = db.get(Filial, doc.filial_destino_id)
    produto = db.get(Produto, doc.produto_id)
    # Nome de filial/produto de OUTRO inquilino não é exposto: num banco
    # compartilhado, "Filial 2 da Gráfica X" já revela a existência de outra
    # empresa. Documento legado entre empresas fica sem nome (e nem aparece
    # na listagem do gestor — ver `_escopo`).
    nomeaveis = _filiais_nomeaveis(db)

    def _nome_filial(obj, filial_id):
        if obj is None:
            return None
        if nomeaveis is not None and filial_id not in nomeaveis:
            return None
        return obj.nome

    def _nome_produto(obj):
        if obj is None:
            return None
        filial = getattr(obj, "filial_id", None)
        if nomeaveis is not None and filial is not None and filial not in nomeaveis:
            return None
        return obj.nome

    return {
        "id": doc.id,
        "numero": doc.numero,
        "filial_origem_id": doc.filial_origem_id,
        "filial_destino_id": doc.filial_destino_id,
        "produto_id": doc.produto_id,
        "quantidade": doc.quantidade,
        "estado": doc.estado,
        "observacoes": doc.observacoes,
        "enviado_em": doc.enviado_em,
        "recebido_em": doc.recebido_em,
        "cancelado_em": doc.cancelado_em,
        "filial_origem_nome": _nome_filial(origem, doc.filial_origem_id),
        "filial_destino_nome": _nome_filial(destino, doc.filial_destino_id),
        "produto_nome": _nome_produto(produto),
    }


def registrar_saida(
    db: Session,
    *,
    filial_id: int | None,
    dados,
    usuario_id: int,
) -> TransferenciaEstoque:
    """Registra a saída de estoque da origem para uma filial do MESMO inquilino.

    - a origem é a filial efetiva do usuário (o gestor/matriz usa a matriz);
    - o destino precisa ser uma filial da **mesma empresa** (o inquilino) — no
      banco compartilhado, transferir para a filial de outra gráfica seria
      vazamento de dados — e diferente da origem;
    - a filial de destino precisa existir e estar ativa.
    """
    origem_id = tenants.filial_de_gravacao(db, filial_id)
    if origem_id is None:
        # Sem filial efetiva nao ha origem: o `db.get` abaixo devolveria
        # None e o 404 de "Filial de origem nao encontrada" cobriria o
        # caso — mas o `_movimentar` exige um id inteiro.
        raise HTTPException(404, "Filial de origem não encontrada.")
    origem = db.get(Filial, origem_id)
    if origem is None:
        raise HTTPException(404, "Filial de origem não encontrada.")
    destino = db.get(Filial, dados.filial_destino_id)
    if destino is None or not destino.ativa:
        raise HTTPException(404, "Filial de destino não encontrada ou inativa.")
    if tenants.inquilino_configurado():
        empresa_id = tenants.empresa_id_do_tenant(db)
        if empresa_id is not None and origem.empresa_id != empresa_id:
            raise HTTPException(
                403, "A filial de origem não pertence a este inquilino."
            )
    if destino.empresa_id != origem.empresa_id:
        raise HTTPException(
            403, "A filial de destino pertence a outra empresa (outro inquilino)."
        )
    if dados.filial_destino_id == origem_id:
        raise HTTPException(400, "A filial de destino deve ser diferente da origem.")

    numero = f"TR-{int(db.execute(sa_text('SELECT extract(epoch from now())')).scalar_one())}"
    doc = TransferenciaEstoque(
        numero=numero,
        filial_origem_id=origem_id,
        filial_destino_id=dados.filial_destino_id,
        produto_id=dados.produto_id,
        quantidade=dados.quantidade,
        estado=EstadoTransferencia.ENVIADA,
        observacoes=dados.observacoes,
        enviado_por=usuario_id,
    )
    db.add(doc)
    db.flush()
    _movimentar(
        db,
        filial_id=origem_id,
        produto_id=dados.produto_id,
        quantidade=dados.quantidade,
        tipo="saida",
        origem=OrigemMov.TRANSFERENCIA_SAIDA,
        documento_id=doc.id,
    )
    db.commit()
    db.refresh(doc)
    return doc


def confirmar_recebimento(
    db: Session, *, item_id: int, filial_id: int | None, usuario_id: int
) -> TransferenciaEstoque:
    """Confirma o recebimento: o estoque entra na filial de DESTINO.

    Quem pode confirmar: o usuário da filial de destino ou o gestor/matriz do
    mesmo inquilino (`filial_id` NULO) — antes o gestor recebia 403 em
    qualquer transferência, porque a comparação crua (`destino != None`)
    nunca casava.
    """
    doc = db.get(TransferenciaEstoque, item_id)
    if doc is None:
        raise HTTPException(404, "Transferência não encontrada.")
    permitidas = _filiais_de_acao(db, filial_id)
    if permitidas is not None and doc.filial_destino_id not in permitidas:
        raise HTTPException(403, "Esta transferência é de outra filial.")
    if doc.estado != EstadoTransferencia.ENVIADA:
        raise HTTPException(409, "Transferência já recebida ou cancelada.")
    _movimentar(
        db,
        filial_id=doc.filial_destino_id,
        produto_id=doc.produto_id,
        quantidade=doc.quantidade,
        tipo="entrada",
        origem=OrigemMov.TRANSFERENCIA_ENTRADA,
        documento_id=doc.id,
    )
    doc.estado = EstadoTransferencia.RECEBIDA
    doc.recebido_por = usuario_id
    doc.recebido_em = datetime.now(UTC)
    db.commit()
    db.refresh(doc)
    return doc


def cancelar(
    db: Session, *, item_id: int, filial_id: int | None, usuario_id: int
) -> TransferenciaEstoque:
    """Cancela a transferência: o estoque volta para a filial de ORIGEM.

    Quem pode cancelar: o usuário da filial de origem ou o gestor/matriz do
    mesmo inquilino (`filial_id` NULO).
    """
    doc = db.get(TransferenciaEstoque, item_id)
    if doc is None:
        raise HTTPException(404, "Transferência não encontrada.")
    permitidas = _filiais_de_acao(db, filial_id)
    if permitidas is not None and doc.filial_origem_id not in permitidas:
        raise HTTPException(403, "Esta transferência é de outra filial.")
    if doc.estado != EstadoTransferencia.ENVIADA:
        raise HTTPException(409, "Só transferências enviadas podem ser canceladas.")
    _movimentar(
        db,
        filial_id=doc.filial_origem_id,
        produto_id=doc.produto_id,
        quantidade=doc.quantidade,
        tipo="entrada",  # estorna a saída
        origem=OrigemMov.TRANSFERENCIA_SAIDA,
        documento_id=doc.id,
    )
    doc.estado = EstadoTransferencia.CANCELADA
    doc.cancelado_em = datetime.now(UTC)
    db.commit()
    db.refresh(doc)
    return doc
