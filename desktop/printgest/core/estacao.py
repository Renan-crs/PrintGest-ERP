"""Identificação técnica da estação e registro no servidor (RF-LAN-16/RF-NF-07).

Política de produto aprovada em 07/12/2026 para o achado F02:

- o identificador técnico é um **UUIDv4 local**, persistido em
  ``~/.printgest/estacao.id``. Não é serial de hardware, não é dado pessoal e
  **nunca** é reaproveitado como fingerprint de licença (RF-LAN-17);
- o nome amigável é o hostname da máquina;
- o **re-registro é idempotente a cada login** (e a cada restauração de sessão):
  o backend reconhece o mesmo fingerprint, atualiza nome/último acesso e não
  consome nova vaga (`estacao_service.registrar`);
- se o servidor recusar (por exemplo 409 de limite de estações), a falha é
  **best-effort**: registra-se em log e o login segue normalmente — presença é
  diagnóstico, não controle de acesso;
- somente o **modo estação** registra a estação. A máquina servidora não
  consome uma vaga do próprio plano.
"""

from __future__ import annotations

import logging
import re
import socket
import uuid
from pathlib import Path

from printgest.core.logging_app import mascarar

ID_FILE = Path.home() / ".printgest" / "estacao.id"
_UUID_HEX = re.compile(r"^[0-9a-f]{32}$")

logger = logging.getLogger("printgest.desktop")


def identificador() -> str:
    """Devolve o identificador estável da estação, criando-o se necessário."""
    try:
        existente = ID_FILE.read_text(encoding="ascii").strip().lower()
        if _UUID_HEX.match(existente):
            return existente
    except OSError:
        pass

    novo = uuid.uuid4().hex
    try:
        ID_FILE.parent.mkdir(parents=True, exist_ok=True)
        ID_FILE.write_text(novo, encoding="ascii")
        try:
            ID_FILE.chmod(0o600)
        except OSError:
            pass  # Windows: DPAPI/ACL do perfil já limita o acesso
    except OSError as exc:
        logger.warning("Não foi possível persistir o id da estação: %s", type(exc).__name__)
        # Sem disco gravável, o id ainda é estável enquanto o processo vive.
    return novo


def nome() -> str:
    """Nome amigável da estação (hostname da máquina, limitado a 120 chars)."""
    try:
        return (socket.gethostname() or "Estação").strip()[:120] or "Estação"
    except OSError:
        return "Estação"


def registrar(api: object) -> bool:
    """Registra/re-registra a estação. Nunca lança para a interface."""
    try:
        api.registrar_estacao(nome(), identificador())  # type: ignore[attr-defined]
        return True
    except Exception as exc:  # noqa: BLE001 - falha de rede/limite não bloqueia login
        logger.warning("Registro da estação não concluído: %s", mascarar(str(exc)))
        return False
