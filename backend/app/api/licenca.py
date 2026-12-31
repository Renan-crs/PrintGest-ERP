"""Routers de licenciamento - licença validada online (PRD §3/§7).

Dois contratos convivem (a flag `PRINTGEST_REDGEST_CONTRATO` escolhe):

- **Contrato C** (default): o usuário digita a **chave de produto** na primeira
  execução e ela é validada online em `/api/v1/licencas-software/validar/`.
- **Contrato B** (`Licenca` v4.0, `docs/migracao_redgest_v4.md`): o usuário
  informa **CNPJ + código da licença** e o `licensa_service` faz o handshake em
  `/api/v1/licencas/{uuid}/ativar/`, guardando `client_id`/`client_secret`.

Rotas liberadas no modo de leitura (o middleware de licença as exclui do 423),
mas não públicas sem critério (AUD-03 / RF-AT-07):

- `GET /v1/licenca` — sem sessão, só a situação mínima da tela de ativação
  (sem CNPJ/razão social/plano/validade/uso/erro); com sessão, a completa.
- `POST /v1/licenca/ativar` e `/renovar` — sem autenticação apenas na
  instalação virgem (primeira ativação); com licença já ativada ou usuários
  com senha definida, exigem sessão de administrador. Rate limit por IP e
  registro de tentativas negadas/falhas no log de auditoria.
"""

import logging
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.deps import DbDep, UsuarioOpcionalDep
from app.models.core import Usuario
from app.models.enums import NivelAcesso
from app.schemas import ItemResponse
from app.schemas.licenca import LicencaAtivarIn, LicencaSituacaoOut
from app.services import licensa_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/licenca", tags=["licenciamento"])

# Rate limit por IP (janela deslizante de 60 s) dos POSTs de licença.
# Em memória do processo: o daemon é um processo único por instalação e o
# objetivo é conter oráculo/sabotagem na LAN, não contabilidade distribuída.
_TENTATIVAS: dict[str, deque[float]] = defaultdict(deque)
_TENTATIVAS_LOCK = threading.Lock()


def _ip(request: Request) -> str:
    return request.client.host if request.client else "desconhecido"


def _rate_limit(request: Request, acao: str) -> None:
    limite = settings.licenca_rate_limit_por_minuto
    if limite <= 0:
        return
    agora = time.monotonic()
    ip = _ip(request)
    with _TENTATIVAS_LOCK:
        janela = _TENTATIVAS[ip]
        while janela and agora - janela[0] >= 60:
            janela.popleft()
        if len(janela) >= limite:
            logger.warning(
                "Licença: rate limit excedido | acao=%s ip=%s limite=%d/min",
                acao,
                ip,
                limite,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "Muitas tentativas de licença em pouco tempo. "
                    "Aguarde um minuto e tente novamente."
                ),
            )
        janela.append(agora)


def _exigir_admin_se_configurada(
    request: Request, db: Session, usuario: Usuario | None, acao: str
) -> None:
    """Admin obrigatório fora da instalação virgem (AUD-03)."""
    if not licensa_service.exige_admin_para_licenca(db):
        return
    if usuario is None:
        logger.warning(
            "Licença: %s negado sem autenticação (instalação já configurada) | ip=%s",
            acao,
            _ip(request),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "Esta instalação já foi configurada: ativar ou renovar a "
                "licença exige login de administrador."
            ),
        )
    if usuario.nivel_acesso != NivelAcesso.ADMIN:
        logger.warning(
            "Licença: %s negado para usuário sem perfil admin | ip=%s usuario=%s",
            acao,
            _ip(request),
            usuario.id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Ativar ou renovar a licença exige perfil de administrador.",
        )


@router.get("")
def situacao(
    db: DbDep, usuario: UsuarioOpcionalDep
) -> ItemResponse[LicencaSituacaoOut]:
    if usuario is None:
        return ItemResponse(data=licensa_service.situacao_publica(db))
    return ItemResponse(data=licensa_service.situacao(db))


@router.post("/ativar")
def ativar(
    body: LicencaAtivarIn,
    request: Request,
    db: DbDep,
    usuario: UsuarioOpcionalDep,
) -> ItemResponse[LicencaSituacaoOut]:
    _rate_limit(request, "ativar")
    _exigir_admin_se_configurada(request, db, usuario, "ativar")
    try:
        return ItemResponse(
            data=licensa_service.ativar(
                db,
                chave_ativacao=body.chave_ativacao or "",
                cnpj=body.cnpj or "",
                codigo_licenca=body.codigo_licenca or "",
            )
        )
    except HTTPException as exc:
        # Auditoria sem segredo: nunca logar chave/código/CNPJ apresentados.
        logger.warning(
            "Licença: ativação falhou | ip=%s usuario=%s status=%s",
            _ip(request),
            usuario.id if usuario else None,
            exc.status_code,
        )
        raise


@router.post("/renovar")
def renovar(
    request: Request, db: DbDep, usuario: UsuarioOpcionalDep
) -> ItemResponse[LicencaSituacaoOut]:
    _rate_limit(request, "renovar")
    _exigir_admin_se_configurada(request, db, usuario, "renovar")
    try:
        return ItemResponse(data=licensa_service.renovar(db))
    except HTTPException as exc:
        logger.warning(
            "Licença: renovação falhou | ip=%s usuario=%s status=%s",
            _ip(request),
            usuario.id if usuario else None,
            exc.status_code,
        )
        raise
