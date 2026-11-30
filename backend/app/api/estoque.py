"""Routers do módulo Estoque — PRD v2.0 §1.3/§1.4, roadmap item 8 (mockups 4.1–4.3).

Nível mínimo de acesso: OPERADOR (consulta de saldos, movimentação manual e
relatório de reposição são operacionais). A movimentação manual grava o kardex
com origem `ajuste_manual`.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query

from app.deps import DbDep, FilialDep, UsuarioDep, require_nivel
from app.models.enums import NivelAcesso, TipoMovEstoque
from app.schemas.common import ItemResponse, ListaResponse, MetaPaginacao
from app.schemas.estoque import (
    CompletudeOut,
    EstoqueLinhaOut,
    EstoqueResumoOut,
    FilialOpcaoOut,
    KardexOut,
    MovimentacaoOut,
    MovimentarIn,
    PedidoRecebimentoIn,
    PedidoRecebimentoOut,
    PedidoReposicaoIn,
    PedidoReposicaoOut,
    ReposicaoOut,
    ReservaIn,
    ReservaOut,
    StatusEstoqueFiltro,
    TransferenciaIn,
    TransferenciaOut,
)
from app.services import estoque_service, transferencia_service

router = APIRouter(
    prefix="/estoque",
    tags=["estoque"],
    dependencies=[Depends(require_nivel(NivelAcesso.OPERADOR))],
)


@router.get("", response_model=ListaResponse[EstoqueLinhaOut])
def consultar(
    db: DbDep,
    filial: FilialDep,
    q: str | None = None,
    categoria_id: int | None = None,
    abaixo_minimo: bool = False,
    status: StatusEstoqueFiltro | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ListaResponse[EstoqueLinhaOut]:
    itens, total = estoque_service.consultar(
        db,
        filial_id=filial,
        q=q,
        categoria_id=categoria_id,
        abaixo_minimo=abaixo_minimo,
        status=status,
        limit=limit,
        offset=offset,
    )
    return ListaResponse(
        data=itens, meta=MetaPaginacao(total=total, limit=limit, offset=offset)
    )


@router.get("/resumo", response_model=ItemResponse[EstoqueResumoOut])
def resumo(
    db: DbDep,
    filial: FilialDep,
    q: str | None = None,
    categoria_id: int | None = None,
    abaixo_minimo: bool = False,
    status: StatusEstoqueFiltro | None = None,
) -> ItemResponse[EstoqueResumoOut]:
    return ItemResponse(
        data=estoque_service.resumo(
            db,
            filial_id=filial,
            q=q,
            categoria_id=categoria_id,
            abaixo_minimo=abaixo_minimo,
            status=status,
        )
    )


@router.get("/reposicao", response_model=ListaResponse[ReposicaoOut])
def reposicao(
    db: DbDep,
    filial: FilialDep,
    q: str | None = None,
    apenas_abaixo: bool = True,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ListaResponse[ReposicaoOut]:
    itens, total = estoque_service.reposicao(
        db,
        filial_id=filial,
        q=q,
        apenas_abaixo=apenas_abaixo,
        limit=limit,
        offset=offset,
    )
    return ListaResponse(
        data=itens, meta=MetaPaginacao(total=total, limit=limit, offset=offset)
    )


@router.get("/completude", response_model=ListaResponse[CompletudeOut])
def completude(
    db: DbDep,
    filial: FilialDep,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """Insumos com campos essenciais faltando (completude leve)."""
    itens, total = estoque_service.completude(
        db, filial_id=filial, limit=limit, offset=offset
    )
    return ListaResponse(
        data=itens, meta=MetaPaginacao(total=total, limit=limit, offset=offset)
    )


@router.get("/filiais", response_model=ListaResponse[FilialOpcaoOut])
def filiais_para_transferencia(db: DbDep, filial: FilialDep):
    """Filiais ativas (exceto a atual) para o seletor de transferência."""
    itens = estoque_service.filiais_para_transferencia(db, filial_id=filial)
    return ListaResponse(
        data=itens, meta=MetaPaginacao(total=len(itens), limit=200, offset=0)
    )


@router.post(
    "/pedido-compra", response_model=ItemResponse[PedidoReposicaoOut], status_code=201
)
def gerar_pedido_compra(
    payload: PedidoReposicaoIn,
    db: DbDep,
    filial: FilialDep,
    usuario: UsuarioDep,
):
    """Gera pedido de compra em rascunho a partir da reposição de estoque."""
    pedido = estoque_service.gerar_pedido_reposicao(
        db, filial_id=filial, usuario_id=usuario.id, dados=payload
    )
    return ItemResponse(data=pedido)


@router.post("/reservar", response_model=ItemResponse[ReservaOut])
def reservar(payload: ReservaIn, db: DbDep, filial: FilialDep):
    """Reserva estoque sem baixar o saldo físico (`disponível = saldo − reservado`)."""
    return ItemResponse(
        data=estoque_service.reservar(db, filial_id=filial, dados=payload)
    )


@router.post("/liberar-reserva", response_model=ItemResponse[ReservaOut])
def liberar_reserva(payload: ReservaIn, db: DbDep, filial: FilialDep):
    """Devolve ao disponível uma reserva anterior."""
    return ItemResponse(
        data=estoque_service.liberar_reserva(db, filial_id=filial, dados=payload)
    )


@router.post(
    "/pedido-compra/{pedido_id}/receber",
    response_model=ItemResponse[PedidoRecebimentoOut],
)
def receber_pedido(
    pedido_id: int,
    payload: PedidoRecebimentoIn,
    db: DbDep,
    filial: FilialDep,
    usuario: UsuarioDep,
):
    """Recebe a mercadoria: soma saldo, grava kardex e atualiza o pedido."""
    return ItemResponse(
        data=estoque_service.receber_pedido(
            db,
            filial_id=filial,
            usuario_id=usuario.id,
            pedido_id=pedido_id,
            dados=payload,
        )
    )


@router.post("/movimentar", response_model=ItemResponse[MovimentacaoOut])
def movimentar(
    payload: MovimentarIn,
    db: DbDep,
    filial: FilialDep,
    usuario: UsuarioDep,
) -> ItemResponse[MovimentacaoOut]:
    movimento, saldo = estoque_service.movimentar(
        db, filial_id=filial, usuario_id=usuario.id, dados=payload
    )
    return ItemResponse(data=MovimentacaoOut(movimento=movimento, saldo=saldo))


@router.get("/{produto_id}/kardex", response_model=ListaResponse[KardexOut])
def kardex(
    produto_id: int,
    db: DbDep,
    filial: FilialDep,
    tipo: TipoMovEstoque | None = None,
    data_inicio: datetime | None = None,
    data_fim: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ListaResponse[KardexOut]:
    itens, total = estoque_service.listar_kardex(
        db,
        filial_id=filial,
        produto_id=produto_id,
        tipo=tipo,
        data_inicio=data_inicio,
        data_fim=data_fim,
        limit=limit,
        offset=offset,
    )
    return ListaResponse(
        data=itens, meta=MetaPaginacao(total=total, limit=limit, offset=offset)
    )


# ------------------------------------------------- transferência entre filiais


@router.get("/transferencias", response_model=ListaResponse[TransferenciaOut])
def transferencias(
    db: DbDep,
    filial: FilialDep,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    itens = transferencia_service.listar(
        db, filial_id=filial, limit=limit, offset=offset
    )
    return ListaResponse(
        data=[transferencia_service.para_out(db, doc) for doc in itens],
        meta=MetaPaginacao(
            total=transferencia_service.contar(db, filial_id=filial),
            limit=limit,
            offset=offset,
        ),
    )


@router.post(
    "/transferencias", response_model=ItemResponse[TransferenciaOut], status_code=201
)
def transferir(
    payload: TransferenciaIn,
    db: DbDep,
    filial: FilialDep,
    usuario: UsuarioDep,
):
    doc = transferencia_service.registrar_saida(
        db, filial_id=filial, dados=payload, usuario_id=usuario.id
    )
    return ItemResponse(data=transferencia_service.para_out(db, doc))


@router.post(
    "/transferencias/{item_id}/receber", response_model=ItemResponse[TransferenciaOut]
)
def receber(item_id: int, db: DbDep, filial: FilialDep, usuario: UsuarioDep):
    doc = transferencia_service.confirmar_recebimento(
        db, item_id=item_id, filial_id=filial, usuario_id=usuario.id
    )
    return ItemResponse(data=transferencia_service.para_out(db, doc))


@router.post(
    "/transferencias/{item_id}/cancelar", response_model=ItemResponse[TransferenciaOut]
)
def cancelar(item_id: int, db: DbDep, filial: FilialDep, usuario: UsuarioDep):
    doc = transferencia_service.cancelar(
        db, item_id=item_id, filial_id=filial, usuario_id=usuario.id
    )
    return ItemResponse(data=transferencia_service.para_out(db, doc))
