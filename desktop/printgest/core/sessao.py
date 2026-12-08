"""Sessão persistente do usuário (auto-login do desktop).

Regra de produto: o usuário logado só repete o login quando **reinicia o
computador** ou clica em **Sair** — fechar/abrir o programa, inatividade ou
reinício do daemon NÃO pedem login novamente.

Implementação:

- a cópia local fica em ``~/.printgest/session.json``. Desde a correção do
  achado R10 (RF-LAN-19), o payload é cifrado com DPAPI no Windows e gravado em
  base64 com marcador de versão; em dev/CI (sem DPAPI) o fallback é identidade;
- arquivos de versões anteriores (token em claro) ainda são lidos e migrados
  para o formato cifrado na primeira leitura válida;
- o hash SHA-256 continua sendo apenas **integridade** — a validade real é do
  servidor, que guarda só o SHA-256 do token;
- a cópia local é **ligada à inicialização do Windows**: gravamos o boot time no
  login; ao abrir, se o boot mudou, o computador foi reiniciado → login;
- NÃO há expiração por tempo no desktop (nem de inatividade): quem decide a
  validade é o servidor (`usuario_sessao`, TTL deslizante longo — ver
  `session_ttl_minutes` no backend). Um token recusado (401) limpa a sessão.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import time
from pathlib import Path
from typing import Any

from printgest.core import cofre_local

SESSION_FILE = Path.home() / ".printgest" / "session.json"
_VERSAO_ATUAL = 2

# Tolerância na comparação do boot time (relógios e arredondamentos).
_TOLERANCIA_BOOT_SEGUNDOS = 5.0


def tempo_boot() -> float | None:
    """Epoch (segundos) da inicialização do sistema; `None` se não detectável.

    Windows: uptime via `GetTickCount64` (ms desde o boot) → boot = agora − uptime.
    POSIX: campo `btime` do `/proc/stat`. Sem os dois, devolve `None` e a
    verificação de reboot é pulada (comportamento tolerante).
    """
    try:
        import sys

        if sys.platform == "win32":
            import ctypes

            uptime_ms = ctypes.windll.kernel32.GetTickCount64()  # type: ignore[attr-defined]
            return time.time() - uptime_ms / 1000.0
        for linha in Path("/proc/stat").read_text(encoding="ascii").splitlines():
            if linha.startswith("btime"):
                return float(linha.split()[1])
    except (OSError, ValueError, AttributeError):
        return None
    return None


def _garantir_diretorio() -> None:
    """Garante que o diretório de sessão existe."""
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)


def _hash_sessao(token: str, usuario: dict[str, Any]) -> str:
    """Hash de integridade da cópia local (não é criptografia)."""
    dados = json.dumps({"token": token, "usuario": usuario}, sort_keys=True)
    return hashlib.sha256(dados.encode("utf-8")).hexdigest()[:16]


def salvar_sessao(token: str, usuario: dict[str, Any]) -> None:
    """Salva a sessão cifrada (DPAPI no Windows), atada ao boot atual."""
    _garantir_diretorio()
    dados = {
        "token": token,
        "usuario": usuario,
        "boot": tempo_boot(),
        "hash": _hash_sessao(token, usuario),
    }
    bruto = json.dumps(dados).encode("utf-8")
    registro = {
        "versao": _VERSAO_ATUAL,
        "protegido": cofre_local.protegido_pelo_sistema(),
        "dados": base64.b64encode(cofre_local.proteger(bruto)).decode("ascii"),
    }
    SESSION_FILE.write_text(json.dumps(registro), encoding="utf-8")
    try:
        SESSION_FILE.chmod(0o600)
    except OSError:
        pass  # Windows: a proteção é o DPAPI atado ao usuário


def _abrir(registro: Any) -> tuple[dict[str, Any] | None, bool]:
    """Devolve ``(dados, legado)``; `legado=True` quando o arquivo era claro."""
    if not isinstance(registro, dict):
        return None, False
    if registro.get("versao") != _VERSAO_ATUAL:
        return registro if isinstance(registro, dict) else None, True
    if registro.get("protegido") and not cofre_local.protegido_pelo_sistema():
        # Blob cifrado no Windows não pode ser lido em outro sistema.
        return None, False
    try:
        blob = base64.b64decode(str(registro.get("dados", "")), validate=True)
        dados = json.loads(cofre_local.desproteger(blob).decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, OSError, ValueError):
        return None, False
    return (dados, False) if isinstance(dados, dict) else (None, False)


def carregar_sessao() -> dict[str, Any] | None:
    """Devolve a sessão salva, ou `None` (limpando o arquivo) quando inválida.

    Inválida quando: arquivo ausente/corrompido, hash divergente, descriptografia
    falhada ou o sistema foi **reiniciado** desde o login (boot time diferente).
    Um arquivo legado (token em claro) é migrado para o formato cifrado após
    passar por todas as validações.
    """
    if not SESSION_FILE.exists():
        return None
    try:
        dados, legado = _abrir(json.loads(SESSION_FILE.read_text(encoding="utf-8")))
        if dados is None:
            return None
        if "token" not in dados or "usuario" not in dados:
            return None

        # Integridade da cópia local.
        hash_esperado = _hash_sessao(dados["token"], dados["usuario"])
        if dados.get("hash") != hash_esperado:
            limpar_sessao()
            return None

        # Computador reiniciado desde o login → nova sessão.
        boot_gravado = dados.get("boot")
        boot_atual = tempo_boot()
        if (
            boot_gravado is not None
            and boot_atual is not None
            and abs(boot_atual - float(boot_gravado)) > _TOLERANCIA_BOOT_SEGUNDOS
        ):
            limpar_sessao()
            return None

        if legado:
            try:
                salvar_sessao(dados["token"], dados["usuario"])
            except OSError:
                pass  # migração é best-effort; a sessão continua válida
        return dados
    except (json.JSONDecodeError, OSError, TypeError, ValueError, binascii.Error):
        pass
    return None


def limpar_sessao() -> None:
    """Remove os dados de sessão local."""
    if SESSION_FILE.exists():
        SESSION_FILE.unlink()


def sessao_existe() -> bool:
    """Verifica se há uma sessão salva válida."""
    return carregar_sessao() is not None
