"""Router raiz da API — prefixo `/v1` com todos os módulos da Fase 1."""

from fastapi import APIRouter

from app.api import (
    agendamento,
    cadastros,
    config,
    financeiro,
    fiscal,
    integracoes,
    plataforma,
    precificacao,
    producao,
    projetos,
    relatorios,
    variacoes,
)
from app.api.auth import router as auth_router
from app.api.balcao import router as balcao_router
from app.api.dashboard import router as dashboard_router
from app.api.estoque import router as estoque_router
from app.api.licenca import router as licenca_router
from app.api.movimento import router as movimento_router
from app.api.pdv import router as pdv_router
from app.api.usuarios import router as usuarios_router

api = APIRouter(prefix="/v1")

api.include_router(auth_router)
cadastros.registrar(api)
agendamento.registrar(api)
financeiro.registrar(api)
fiscal.registrar(api)
config.registrar(api)
integracoes.registrar(api)
plataforma.registrar(api)
projetos.registrar(api)
variacoes.registrar(api)
precificacao.registrar(api)
producao.registrar(api)
api.include_router(movimento_router)
api.include_router(balcao_router)
api.include_router(estoque_router)
api.include_router(pdv_router)
api.include_router(usuarios_router)
api.include_router(relatorios.router)
api.include_router(licenca_router)
api.include_router(dashboard_router)


__all__ = ["api"]
