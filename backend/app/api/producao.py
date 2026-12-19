"""Fichas de consumo, custo/margem e baixa de produção (guia V2).

Somente operações aditivas e opt-in: itens sem ficha seguem o fluxo legado.
Baixa real exige OPERADOR+ (mesmo gate do módulo de estoque); cadastro de
ficha exige GERENTE+ (mesmo gate de preço de cadastro).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.deps import DbDep, FilialDep, UsuarioDep, require_nivel
from app.models.cadastros import Produto
from app.models.enums import NivelAcesso
from app.models.movimento import OrdemServico, OrdemServicoItem
from app.models.producao import FichaConsumo, OsItemConsumo
from app.schemas import ItemResponse, ListaResponse
from app.schemas.common import MetaPaginacao
from app.schemas.producao import (
    BaixarConsumoIn,
    ConsumoOut,
    CustoServicoOut,
    FichaConsumoIn,
    FichaConsumoOut,
)
from app.services import custo_service, producao_service, tenants

router = APIRouter(prefix="/producao", tags=["produção"])


def _exigir_item_da_os(
    db: Session, filial_id: int | None, os_id: int, item_id: int
) -> None:
    """OS ATIVA do escopo e item pertencente a ela (0.6.33).

    Antes o `os_id` da rota era ignorado: consumo lia/baixava item de OUTRA
    OS da mesma filial, inclusive de OS excluída ou cancelada.
    """
    os_obj = (
        db.query(OrdemServico)
        .filter(
            OrdemServico.id == os_id,
            OrdemServico.ativo.is_(True),
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
        )
        .first()
    )
    item = (
        db.query(OrdemServicoItem)
        .filter(
            OrdemServicoItem.id == item_id,
            OrdemServicoItem.ordem_servico_id == os_id,
        )
        .first()
    )
    if os_obj is None or item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Item não encontrado nesta ordem de serviço.",
        )


def _produto_no_escopo(db: Session, produto_id: int, filial_id: int | None) -> Produto:
    produto = (
        db.query(Produto)
        .filter(
            Produto.id == produto_id,
            tenants.criterio_filial(db, Produto.filial_id, filial_id),
        )
        .first()
    )
    if produto is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Produto não encontrado."
        )
    return produto


@router.get("/fichas")
def listar_fichas(
    db: DbDep, filial: FilialDep, produto_id: int | None = None
) -> ListaResponse[FichaConsumoOut]:
    query = db.query(FichaConsumo).filter(
        tenants.criterio_filial(db, FichaConsumo.filial_id, filial)
    )
    if produto_id is not None:
        query = query.filter(FichaConsumo.produto_id == produto_id)
    itens = query.order_by(FichaConsumo.id.desc()).limit(200).all()
    return ListaResponse(
        data=[FichaConsumoOut.model_validate(f) for f in itens],
        meta=MetaPaginacao(total=query.count(), limit=200, offset=0),
    )


@router.post(
    "/fichas",
    status_code=201,
    dependencies=[Depends(require_nivel(NivelAcesso.GERENTE))],
)
def criar_ficha(
    body: FichaConsumoIn, db: DbDep, filial: FilialDep, usuario: UsuarioDep
) -> ItemResponse[FichaConsumoOut]:
    produto = _produto_no_escopo(db, body.produto_id, filial)
    insumo = _produto_no_escopo(db, body.insumo_id, filial)
    if insumo.tipo.value != "produto" or not insumo.controla_estoque:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="O insumo precisa ser um produto com controle de estoque.",
        )
    if (
        body.vigencia_fim is not None
        and body.vigencia_inicio is not None
        and body.vigencia_fim <= body.vigencia_inicio
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="vigencia_fim deve ser maior que vigencia_inicio.",
        )
    if produto.tipo.value == "servico" and produto.controla_estoque:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Serviço não pode controlar estoque.",
        )
    # 0.6.35: duas fichas vigentes do MESMO produto+insumo dobram custo e
    # consumo previsto (cada uma soma). Rejeita sobreposição de vigência.
    inicio_novo = body.vigencia_inicio or datetime.now(UTC)
    sobrepostas = (
        db.query(FichaConsumo.id)
        .filter(
            FichaConsumo.filial_id == produto.filial_id,
            FichaConsumo.produto_id == produto.id,
            FichaConsumo.insumo_id == insumo.id,
            or_(
                FichaConsumo.vigencia_fim.is_(None),
                FichaConsumo.vigencia_fim > inicio_novo,
            ),
        )
    )
    if body.vigencia_fim is not None:
        sobrepostas = sobrepostas.filter(
            FichaConsumo.vigencia_inicio < body.vigencia_fim
        )
    if sobrepostas.first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Já existe ficha de consumo vigente para este produto e insumo. "
                "Encerre a ficha atual antes de criar outra."
            ),
        )
    ficha = FichaConsumo(
        uuid=str(uuid.uuid4()),
        # A ficha de consumo pertence ao PRODUTO que está sendo produzido
        # (mesma filial do catálogo): o gestor/matriz não pode criar a ficha
        # na matriz e deixar o produto (e sua filial) sem a receita.
        filial_id=produto.filial_id,
        produto_id=produto.id,
        insumo_id=insumo.id,
        quantidade_por_unidade=body.quantidade_por_unidade,
        perda_percentual=body.perda_percentual,
        custo_processo_unitario=body.custo_processo_unitario,
        vigencia_inicio=body.vigencia_inicio or datetime.now(UTC),
        vigencia_fim=body.vigencia_fim,
        criado_por=usuario.id,
    )
    db.add(ficha)
    db.commit()
    db.refresh(ficha)
    return ItemResponse(data=FichaConsumoOut.model_validate(ficha))


@router.post(
    "/fichas/{ficha_id}/encerrar",
    dependencies=[Depends(require_nivel(NivelAcesso.GERENTE))],
)
def encerrar_ficha(
    ficha_id: int, db: DbDep, filial: FilialDep, _usuario: UsuarioDep
) -> ItemResponse[FichaConsumoOut]:
    ficha = (
        db.query(FichaConsumo)
        .filter(
            FichaConsumo.id == ficha_id,
            tenants.criterio_filial(db, FichaConsumo.filial_id, filial),
        )
        .first()
    )
    if ficha is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ficha não encontrada."
        )
    if ficha.vigencia_fim is not None:
        # 0.6.35: encerrar de novo empurraria o fim da vigência para agora
        # (uma ficha já vencida voltaria a valer).
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ficha já encerrada.",
        )
    ficha.vigencia_fim = datetime.now(UTC)
    db.commit()
    db.refresh(ficha)
    return ItemResponse(data=FichaConsumoOut.model_validate(ficha))


@router.get("/produtos/{produto_id}/custo")
def custo_do_produto(
    produto_id: int, db: DbDep, filial: FilialDep
) -> ItemResponse[CustoServicoOut]:
    """Custo/margem de referência (preço vigente em `produto.preco_venda`)."""
    produto = _produto_no_escopo(db, produto_id, filial)
    custo, consumo, alertas = custo_service.calcular_custo_no_banco(
        db, filial_id=filial, produto_id=produto_id
    )
    preco = Decimal(str(produto.preco_venda or 0))
    return ItemResponse(
        data=CustoServicoOut(
            custo_unitario=custo,
            margem_bruta=custo_service.calcular_margem_bruta(preco, custo),
            consumo_previsto=consumo,
            alertas=alertas,
        )
    )


@router.get("/os/{os_id}/itens/{item_id}/consumo")
def consumo_do_item(
    os_id: int, item_id: int, db: DbDep, filial: FilialDep
) -> ListaResponse[ConsumoOut]:
    _exigir_item_da_os(db, filial, os_id, item_id)
    itens = (
        db.query(OsItemConsumo)
        .filter(
            tenants.criterio_filial(db, OsItemConsumo.filial_id, filial),
            OsItemConsumo.ordem_servico_item_id == item_id,
        )
        .all()
    )
    return ListaResponse(
        data=[ConsumoOut.model_validate(c) for c in itens],
        meta=MetaPaginacao(total=len(itens), limit=200, offset=0),
    )


@router.post("/os/{os_id}/itens/{item_id}/baixar-consumo")
def baixar_consumo(
    os_id: int,
    item_id: int,
    body: BaixarConsumoIn,
    db: DbDep,
    filial: FilialDep,
    usuario: UsuarioDep,
) -> ListaResponse[ConsumoOut]:
    _exigir_item_da_os(db, filial, os_id, item_id)
    consumos = producao_service.baixar_consumo(
        db,
        filial_id=filial,
        os_id=os_id,
        item_id=item_id,
        usuario_id=usuario.id,
        body=body,
    )
    return ListaResponse(
        data=[ConsumoOut.model_validate(c) for c in consumos],
        meta=MetaPaginacao(total=len(consumos), limit=200, offset=0),
    )


def registrar(api: APIRouter) -> None:
    api.include_router(
        router, dependencies=[Depends(require_nivel(NivelAcesso.OPERADOR))]
    )
