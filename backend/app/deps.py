"""Dependências FastAPI: sessão de banco, autenticação, RBAC e escopo de filial."""

from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_token
from app.db import SessionLocal
from app.models.core import Usuario, UsuarioSessao
from app.models.enums import NivelAcesso

RANK = {
    NivelAcesso.ADMIN: 4,
    NivelAcesso.GERENTE: 3,
    NivelAcesso.OPERADOR: 2,
    NivelAcesso.CAIXA: 1,
}


def get_db() -> Session:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


DbDep = Annotated[Session, Depends(get_db)]


def _autenticar(token: str, db: Session) -> Usuario:
    token_hash = hash_token(token)
    sessao = (
        db.query(UsuarioSessao)
        .filter(
            UsuarioSessao.token_hash == token_hash,
            UsuarioSessao.encerrada.is_(False),
        )
        .first()
    )
    if not sessao:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão inválida. Faça login novamente.",
        )
    agora = datetime.now(UTC)
    if sessao.expira_em < agora:
        sessao.encerrada = True
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão expirada por inatividade. Faça login novamente.",
        )
    # Teto absoluto: o TTL deslizante não pode virar sessão eterna.
    if settings.session_max_dias > 0 and sessao.criado_em is not None:
        criado = sessao.criado_em
        if criado.tzinfo is None:
            criado = criado.replace(tzinfo=UTC)
        if agora >= criado + timedelta(days=settings.session_max_dias):
            sessao.encerrada = True
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sessão expirada por tempo máximo. Faça login novamente.",
            )
    usuario = db.get(Usuario, sessao.usuario_id)
    if not usuario or not usuario.ativo:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuário inativo ou inexistente.",
        )
    # P0 fail-closed: sessão pré-existente também não atravessa a remoção
    # do tenant num banco remoto (o daemon nem sobe nesse estado; isto cobre
    # o estado resolvido em runtime, ex.: cofre apagado com o serviço no ar).
    from app.services import tenants as _tenants

    if _tenants.banco_remoto_sem_tenant():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão inválida. Faça login novamente.",
        )
    # A sessão também precisa ser DO inquilino hoje resolvido: token emitido
    # noutra instalação (mesmo banco) ou CNPJ trocado em runtime não segura.
    if not _tenants.usuario_do_tenant(db, usuario):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão inválida. Faça login novamente.",
        )
    # A2: o bloqueio por tentativas precisa valer em TEMPO REAL também para
    # sessões já abertas. Antes, `verificar_bloqueio` só rodava no login — um
    # usuário bloqueado enquanto estava logado continuava usando o sistema até
    # o token expirar. Agora toda requisição autenticada revalida o bloqueio
    # (423), garantindo revogação imediata (P16).
    verificar_bloqueio(usuario, agora)
    # Expiração deslizante ECONÔMICA por inatividade: o TTL renova a cada
    # requisição, mas a gravação só acontece quando falta menos da metade do
    # prazo. Antes, cada requisição fazia UPDATE+COMMIT — uma viagem extra ao
    # Neon (WAN) por chamada, perceptível na lentidão geral do sistema.
    restante = sessao.expira_em - agora
    if restante < timedelta(minutes=settings.session_ttl_minutes / 2):
        sessao.expira_em = agora + timedelta(minutes=settings.session_ttl_minutes)
        db.commit()
    return usuario


# Contexto de auditoria para os handlers de erro (preenchido nas dependencies).
usuario_logado: ContextVar[int | None] = ContextVar("usuario_logado", default=None)
filial_logada: ContextVar[int | None] = ContextVar("filial_logada", default=None)


def get_usuario_atual(
    db: DbDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Usuario:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticação necessária (Bearer token).",
        )
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de autenticação vazio.",
        )
    usuario = _autenticar(token, db)
    usuario_logado.set(usuario.id)
    filial_logada.set(usuario.filial_id)
    return usuario


UsuarioDep = Annotated[Usuario, Depends(get_usuario_atual)]


def get_usuario_opcional(
    db: DbDep,
    authorization: str | None = Header(default=None),
) -> Usuario | None:
    """Usuário da sessão, se houver — `None` sem header (AUD-03).

    Para rotas que precisam funcionar antes do login (ativação de licença na
    instalação virgem) mas ganham privilégio/detalhe com sessão. Header
    presente porém inválido NÃO degrada para anônimo: responde 401 como
    qualquer rota autenticada, para um token morto não virar bypass silencioso.
    """
    if not authorization or not authorization.strip():
        return None
    return get_usuario_atual(db, authorization)


UsuarioOpcionalDep = Annotated[Usuario | None, Depends(get_usuario_opcional)]


def require_nivel(*niveis: NivelAcesso):
    """Permite apenas usuários com nível igual ou superior ao menor nível informado."""

    rank_minimo = min(RANK.get(n, 1) for n in niveis) if niveis else 1

    def _check(usuario: UsuarioDep) -> Usuario:
        if RANK.get(usuario.nivel_acesso, 0) < rank_minimo:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Acesso negado: nível de permissão insuficiente.",
            )
        return usuario

    return _check


def require_perfis(*niveis: NivelAcesso):
    """Permite apenas os perfis listados (RBAC **não hierárquico** — PRD v2.1 §5).

    Diferente de `require_nivel`, não usa o rank: `caixa` vê Financeiro/Fiscal,
    enquanto `operador` (rank maior) não vê. É o que o menu v2.1 expressa.
    """
    permitidos = set(niveis)

    def _check(usuario: UsuarioDep) -> Usuario:
        if usuario.nivel_acesso not in permitidos:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Acesso negado: nível de permissão insuficiente.",
            )
        return usuario

    return _check


def get_filial_atual(usuario: UsuarioDep) -> int | None:
    """Filial efetiva do usuário. Retorna None quando o usuário não pertence a
    nenhuma filial (usuário da matriz/gestor geral), permitindo ver todos os dados."""
    return usuario.filial_id


FilialDep = Annotated[int, Depends(get_filial_atual)]


def verificar_bloqueio(usuario: Usuario, agora: datetime) -> None:
    if usuario.bloqueado_em and usuario.bloqueado_em > agora:
        remaining = usuario.bloqueado_em - agora
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=(
                "Usuário temporariamente bloqueado por excesso de tentativas. "
                f"Tente novamente em {int(remaining.total_seconds() // 60) + 1} min."
            ),
        )
