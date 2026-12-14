"""Routers de Relatórios — agregações gerenciais somente leitura.

RBAC: GERENTE+ (mesma regra do menu). Vendas por período reaproveita
`GET /v1/dashboard/resumo` na tela; aqui vivem os rankings e aniversariantes,
que não tinham endpoint dedicado.
"""

from datetime import date

from fastapi import APIRouter, Depends, Query

from app.deps import DbDep, FilialDep, require_nivel
from app.models.enums import NivelAcesso
from app.schemas.common import ItemResponse, ListaResponse, MetaPaginacao
from app.schemas.relatorios import (
    AniversarianteOut,
    ClienteMaisComprouOut,
    ServicoMaisExecutadoOut,
    VendaDiaOut,
    VendaPeriodoOut,
)
from app.services import relatorios_service

router = APIRouter(
    prefix="/relatorios",
    tags=["relatórios"],
    dependencies=[Depends(require_nivel(NivelAcesso.GERENTE))],
)


@router.get("/clientes", response_model=ListaResponse[ClienteMaisComprouOut])
def clientes(
    db: DbDep,
    filial: FilialDep,
    dias: int = Query(default=90, ge=1, le=3650),
    limite: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    itens, total = relatorios_service.clientes_pagina(
        db, filial_id=filial, dias=dias, limite=limite, offset=offset
    )
    return ListaResponse(
        data=itens,
        meta=MetaPaginacao(total=total, limit=max(1, limite), offset=offset),
    )


@router.get("/servicos", response_model=ListaResponse[ServicoMaisExecutadoOut])
def servicos(
    db: DbDep,
    filial: FilialDep,
    dias: int = Query(default=90, ge=1, le=3650),
    limite: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    itens, total = relatorios_service.servicos_pagina(
        db, filial_id=filial, dias=dias, limite=limite, offset=offset
    )
    return ListaResponse(
        data=itens,
        meta=MetaPaginacao(total=total, limit=max(1, limite), offset=offset),
    )


@router.get("/vendas", response_model=ItemResponse[VendaPeriodoOut])
def vendas(
    db: DbDep,
    filial: FilialDep,
    de: date = Query(...),
    ate: date = Query(...),
    comparar: bool = Query(default=False),
):
    """Série de receita (balcão OK + OS firmadas) com comparação opcional."""
    return ItemResponse(
        data=relatorios_service.vendas_periodo(
            db, filial_id=filial, de=de, ate=ate, comparar=comparar
        )
    )


@router.get("/vendas/dia", response_model=ItemResponse[VendaDiaOut])
def vendas_dia(db: DbDep, filial: FilialDep, data: date = Query(...)):
    """Detalhe de um dia: itens de balcão e OS firmadas que compõem o total."""
    return ItemResponse(
        data=relatorios_service.vendas_do_dia(db, filial_id=filial, dia=data)
    )


@router.get("/aniversariantes", response_model=ListaResponse[AniversarianteOut])
def aniversariantes(
    db: DbDep,
    filial: FilialDep,
    mes: int | None = Query(default=None, ge=1, le=12),
):
    itens = relatorios_service.aniversariantes(db, filial_id=filial, mes=mes)
    return ListaResponse(
        data=itens, meta=MetaPaginacao(total=len(itens), limit=len(itens), offset=0)
    )
