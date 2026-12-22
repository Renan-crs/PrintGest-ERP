r"""Garante o Local API Service no ar na instalacao empacotada.

Em dev o backend é subido à mão (`run_dev.py`) e o desktop apenas conversa com
`127.0.0.1:8765`. Na instalacao não existe "terminal" — o próprio desktop
verifica o `/health` e, quando o daemon não responde, sobe o
`PrintGestAPI.exe` instalado ao lado (layout do instalador:

    {app}\PrintGest\PrintGest.exe          <- este executavel
    {app}\PrintGestAPI\PrintGestAPI.exe    <- daemon (Local API Service)

O exe do daemon cuida do resto: migrations Alembic e o uvicorn em 127.0.0.1:8765.
O modulo é deliberadamente sem Qt (testavel puro); o `main.py` desenha o dialogo de espera.

NOTA: A partir da v0.3.5, o sistema usa Neon como banco de dados gerenciado.
PostgreSQL embarcado foi removido do instalador.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from printgest.core import tls_cliente
from printgest.core.api import PORTA_PADRAO, porta_api

SAUDE_URL = "http://127.0.0.1:8765/health"
TEMPO_LIMITE_SUBIDA_SEGUNDOS = 120.0  # Aumentado de 90s para 2min (Neon cold start)


def url_saude() -> str:
    """URL do `/health` do daemon local, honrando `PRINTGEST_API_PORT`.

    O daemon escuta na porta configurada (`PRINTGEST_API_PORT`, padrão 8765).
    Sondar a 8765 fixa daria falso-negativo: o desktop acharia o daemon
    "fora do ar" e subiria um segundo processo enquanto o primeiro está no ar.
    """
    # D-LAN-02: com TLS ligado o daemon serve HTTPS; sondar HTTP daria
    # falso-negativo e o desktop tentaria subir um segundo processo.
    esquema = tls_cliente.esquema()
    if porta_api() == PORTA_PADRAO:
        # Porta padrão: mantém a constante monkeypatchável pelos testes.
        return SAUDE_URL.replace("http://", f"{esquema}://", 1)
    return f"{esquema}://127.0.0.1:{porta_api()}/health"


def saude(timeout: float = 1.0) -> bool:
    """True quando o Local API Service responde ao /health.

    Tenta conexão HTTP primeiro, mas se falhar por permissões SSL,
    verifica se a porta está aberta como fallback.
    """
    import logging

    import httpx

    logger = logging.getLogger("printgest.daemon")
    url = url_saude()

    # Primeiro tenta HTTP com httpx
    try:
        resp = httpx.get(url, timeout=timeout)
        if resp.status_code == 200:
            logger.debug("Health check OK - status 200")
            return True
        if resp.status_code == 503:
            # Degradado (sem banco/offline): processo NO AR, só não opera.
            # Contar como "pronto" evita ressuscitar um segundo daemon.
            try:
                corpo = resp.json()
            except ValueError:
                corpo = {}
            if isinstance(corpo, dict) and corpo.get("status") == "degraded":
                logger.debug("Health check degradado (banco indisponível)")
                return True
        logger.debug("Health check retornou status %s", resp.status_code)
        return False
    except PermissionError:
        # Erro de permissão SSL - verificar se porta está aberta
        logger.debug(
            "PermissionError ao acessar health endpoint via HTTP, usando fallback TCP"
        )
        return _porta_aberta(url, timeout)
    except OSError as e:
        import errno

        if e.errno == errno.ECONNREFUSED:
            logger.debug("Conexao recusada (ECONNREFUSED) - verificando porta TCP")
        else:
            logger.debug("OSError ao acessar health endpoint: %s", e)
        return _porta_aberta(url, timeout)
    except httpx.HTTPError as e:
        # Protocolo desencontrado (TLS x HTTP, nas duas direções): porta
        # aberta NÃO significa daemon saudável — é daemon de outra versão no
        # ar. Sem fallback TCP: `garantir` encerra o processo da porta e sobe
        # o empacotado, que fala o protocolo configurado nesta instalação.
        from printgest.core.tls_cliente import eh_erro_protocolo_tls

        if eh_erro_protocolo_tls(str(e)) or isinstance(e, httpx.RemoteProtocolError):
            logger.debug("Health check com protocolo divergente: %s", e)
            return False
        # Conexao recusada ou timeout - verificar porta como fallback
        logger.debug("HTTPError ao acessar health endpoint: %s", e)
        return _porta_aberta(url, timeout)


def _porta_aberta(url: str, timeout: float = 1.0) -> bool:
    """Verifica se o host/porta da URL de saúde aceita conexão TCP (sem HTTP)."""
    from urllib.parse import urlsplit

    partes = urlsplit(url)
    host = partes.hostname or "127.0.0.1"
    porta = partes.port or (443 if partes.scheme == "https" else 80)
    try:
        with socket.create_connection((host, porta), timeout=timeout):
            return True
    except OSError:
        return False


def caminho_do_backend() -> Path | None:
    """`PrintGestAPI.exe` da instalacao; None em dev (nao empacotado)."""
    explicito = os.environ.get("PRINTGEST_API_EXE", "").strip()
    if explicito:
        caminho = Path(explicito)
        return caminho if caminho.exists() else None
    if getattr(sys, "frozen", False):
        irma = Path(sys.executable).resolve().parent.parent
        candidato = irma / "PrintGestAPI" / "PrintGestAPI.exe"
        return candidato if candidato.exists() else None
    return None


def encerrar_na_porta(porta: int) -> None:
    """Encerra o processo que ESCUTA na porta do daemon (best-effort, Windows).

    Usado antes de subir o daemon empacotado quando a sonda falhou: um daemon
    antigo (outra instalação/versão, outra pasta) sobrevive desanexado ao
    desktop e seguiria segurando a 8765 — o novo subiria em vão e o cliente
    falaria com o protocolo da versão velha (erro WRONG_VERSION_NUMBER).
    """
    if sys.platform != "win32":
        return
    import logging

    logger = logging.getLogger("printgest.daemon")
    try:
        saida = subprocess.run(
            [
                str(
                    Path(os.environ.get("SystemRoot", r"C:\Windows"))
                    / "System32"
                    / "netstat.exe"
                ),
                "-ano",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return
    marca = f":{porta} "
    for linha in (saida.stdout or "").splitlines():
        if marca not in linha or "LISTENING" not in linha.upper():
            continue
        partes = linha.split()
        if not partes or not partes[-1].isdigit():
            continue
        pid = partes[-1]
        if pid == "0":
            continue
        logger.info("Encerrando daemon antigo na porta %s (PID %s)", porta, pid)
        try:
            subprocess.run(
                ["taskkill", "/PID", pid, "/F"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
        return


def subir(caminho: Path) -> None:
    """Lanca o daemon desanexado, sem janela de console e sem pipe aberto."""
    subprocess.Popen(
        [str(caminho)],
        cwd=str(caminho.parent),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
        close_fds=True,
    )


def garantir(
    segundos: float = TEMPO_LIMITE_SUBIDA_SEGUNDOS, a_cada_iteracao=None
) -> bool:
    """Sobe o daemon quando necessario; True quando o /health responde.

    `a_cada_iteracao` e chamado a cada volta do laço de espera (o `main.py`
    passa `QApplication.processEvents` para manter o dialogo vivo).
    """
    import logging

    logger = logging.getLogger("printgest.daemon")

    if saude(timeout=3.0):
        return True
    caminho = caminho_do_backend()
    if caminho is None:
        # Nao empacotado (dev): nada para subir — o roteador trata o daemon
        # ausente com o dialogo padrao "Local API Service indisponivel".
        logger.debug("Daemon nao empacotado - nada para subir")
        return saude(timeout=3.0)

    if a_cada_iteracao is not None:
        a_cada_iteracao()
    # Sonda falhou com o empacotado presente: pode haver daemon antigo de
    # outra instalação segurando a porta (protocolo/versão velha). Encerra
    # quem escuta nela antes de subir o nosso — senão o novo nem sobe.
    encerrar_na_porta(porta_api())
    logger.info("Subindo PrintGestAPI.exe de %s", caminho)
    subir(caminho)
    limite = time.monotonic() + segundos
    tentativas = 0
    while time.monotonic() < limite:
        if a_cada_iteracao is not None:
            a_cada_iteracao()
        if saude(timeout=1.0):
            elapsed = time.monotonic() - (limite - segundos)
            logger.info("Daemon pronto apos %.1f segundos", elapsed)
            return True
        tentativas += 1
        if tentativas % 4 == 0:  # Log a cada 1 segundo
            elapsed = time.monotonic() - (limite - segundos)
            logger.debug("Aguardando daemon... %.0fs de %ds", elapsed, int(segundos))
        time.sleep(0.25)
    logger.warning("Timeout (%ds) aguardando daemon", int(segundos))
    return False
