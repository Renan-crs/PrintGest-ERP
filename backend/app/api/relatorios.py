"""Routers de Relatórios — agregações gerenciais somente leitura.

RBAC: GERENTE+ (mesma regra do menu). Vendas por período reaproveita
`GET /v1/dashboard/resumo` na tela; aqui vivem os rankings e aniversariantes,
que não tinham endpoint dedicado.
"""

from fastapi import APIRouter, Depends, Query

from app.deps import DbDep, FilialDep, require_nivel
from app.models.enums import NivelAcesso
from app.schemas.common import ListaResponse, MetaPaginacao
from app.schemas.relatorios import (
    AniversarianteOut,
    ClienteMaisComprouOut,
    ServicoMaisExecutadoOut,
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
):
    itens = relatorios_service.clientes_mais_compram(
        db, filial_id=filial, dias=dias, limite=limite
    )
    return ListaResponse(
        data=itens, meta=MetaPaginacao(total=len(itens), limit=len(itens), offset=0)
    )


@router.get("/servicos", response_model=ListaResponse[ServicoMaisExecutadoOut])
def servicos(
    db: DbDep,
    filial: FilialDep,
    dias: int = Query(default=90, ge=1, le=3650),
    limite: int = Query(default=20, ge=1, le=200),
):
    itens = relatorios_service.servicos_mais_executados(
        db, filial_id=filial, dias=dias, limite=limite
    )
    return ListaResponse(
        data=itens, meta=MetaPaginacao(total=len(itens), limit=len(itens), offset=0)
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
