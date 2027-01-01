r"""Garante o Local API Service no ar na instalacao empacotada.

Em dev o backend é subido à mão (`run_dev.py`) e o desktop apenas conversa com
`127.0.0.1:8765`. Na instalacao não existe "terminal" — o próprio desktop
verifica o `/health` e, quando o daemon não responde, sobe o
`PrintGestAPI.exe` instalado ao lado (layout do instalador:

    {app}\PrintGest\PrintGest.exe          <- este executavel
    {app}\PrintGestAPI\PrintGestAPI.exe    <- daemon (Local API Service)

O exe do daemon cuida do resto: migrations Alembic e o uvicorn em 127.0.0.1:8765.
O modulo é deliberadamente sem Qt (testavel puro); o `main.py` desenha o dialogo de espera.

Dono do daemon no perfil Servidor é a tarefa agendada ONSTART/SYSTEM do
instalador; o desktop é só contingência. Por isso `garantir` nunca mata
processo SYSTEM nem processo que não seja o `PrintGestAPI.exe`: na corrida
do logon logo após o boot, o daemon SYSTEM pode estar em migrations/cold
start e a sonda falhar — matar e substituir por um daemon do usuário faria
o servidor morrer no logoff e as estações perderem o acesso.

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
NOME_TAREFA_AGENDADA = "PrintGest Local API"  # mesma do instalador (ONSTART/SYSTEM)
# Com a tarefa presente, quanto esperar a sonda antes de decidir que o
# daemon do boot morreu e a contingência pode subir (porta livre).
ESPERA_TAREFA_SEGUNDOS = 30.0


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


def tarefa_agendada_existe() -> bool:
    """True quando a tarefa ONSTART/SYSTEM do instalador existe (dono do daemon)."""
    if sys.platform != "win32":
        return False
    try:
        resultado = subprocess.run(
            ["schtasks", "/Query", "/TN", NOME_TAREFA_AGENDADA],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return resultado.returncode == 0


def _pid_na_porta(porta: int) -> str | None:
    """PID que ESCUTA na porta (netstat -ano), ou None se a porta está livre."""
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
        return None
    marca = f":{porta} "
    for linha in (saida.stdout or "").splitlines():
        if marca not in linha or "LISTENING" not in linha.upper():
            continue
        partes = linha.split()
        if partes and partes[-1].isdigit() and partes[-1] != "0":
            return partes[-1]
    return None


def _nome_do_processo(pid: str) -> str | None:
    """Nome da imagem do PID (tasklist), ou None se não der para confirmar."""
    try:
        saida = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    primeira = (saida.stdout or "").strip().splitlines()
    if not primeira:
        return None
    nome = primeira[0].split('","')[0].strip().strip('"')
    # tasklist sem resultado devolve uma frase localizada, não CSV.
    return nome if nome.lower().endswith(".exe") else None


def _processo_eh_system(pid: str) -> bool:
    """True quando o PID roda como SYSTEM (daemon da tarefa ONSTART)."""
    try:
        saida = subprocess.run(
            [
                "tasklist",
                "/FI",
                f"PID eq {pid}",
                "/FI",
                r"USERNAME eq NT AUTHORITY\SYSTEM",
                "/FO",
                "CSV",
                "/NH",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return "printgestapi.exe" in (saida.stdout or "").lower()


def encerrar_na_porta(porta: int) -> bool:
    """Encerra um daemon PrintGestAPI antigo que ESCUTA na porta (Windows).

    Só mata com identidade confirmada: PID cuja imagem é
    ``PrintGestAPI.exe`` e que NÃO roda como SYSTEM. Processo alheio na
    porta, daemon SYSTEM (dono = tarefa ONSTART) e PID não confirmado
    nunca são mortos — o chamador decide esperar ou desistir. Retorna
    True quando encerrou alguém (ou a porta já estava livre).
    """
    if sys.platform != "win32":
        return True
    import logging

    logger = logging.getLogger("printgest.daemon")
    pid = _pid_na_porta(porta)
    if pid is None:
        return True
    nome = _nome_do_processo(pid)
    if nome is None or nome.lower() != "printgestapi.exe":
        logger.warning(
            "Porta %s ocupada por processo não confirmado como PrintGestAPI "
            "(PID %s, imagem %r) — não vou encerrar processo alheio.",
            porta,
            pid,
            nome,
        )
        return False
    if _processo_eh_system(pid):
        logger.warning(
            "Daemon SYSTEM na porta %s (PID %s) ainda subindo — não vou "
            "derrubar o dono da tarefa ONSTART.",
            porta,
            pid,
        )
        return False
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
        return False
    return True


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


def _aguardar_saude(segundos: float, a_cada_iteracao=None) -> bool:
    """Sonda o /health até responder ou estourar o prazo."""
    import logging

    logger = logging.getLogger("printgest.daemon")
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
    return False


def garantir(
    segundos: float = TEMPO_LIMITE_SUBIDA_SEGUNDOS, a_cada_iteracao=None
) -> bool:
    """Sobe o daemon quando necessario; True quando o /health responde.

    `a_cada_iteracao` e chamado a cada volta do laço de espera (o `main.py`
    passa `QApplication.processEvents` para manter o dialogo vivo).

    Dono único: com a tarefa ONSTART/SYSTEM presente, espera a sonda —
    nunca mata o processo SYSTEM nem sobe um segundo por cima. A
    contingência do desktop só sobe se a porta estiver livre (daemon do
    boot realmente morreu). Sem tarefa (estação/servidor sem autostart),
    mantém o comportamento anterior, mas só encerra PrintGestAPI.exe
    confirmado e fora de SYSTEM.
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

    if tarefa_agendada_existe():
        # Corrida do logon pós-boot: o daemon SYSTEM pode estar em
        # migrations/cold start. Esperar a sonda é o comportamento certo;
        # matar/substituir faria o servidor morrer no logoff.
        espera = min(segundos, ESPERA_TAREFA_SEGUNDOS)
        logger.info(
            "Tarefa '%s' presente: aguardando o daemon SYSTEM responder "
            "(até %.0fs) em vez de subir um segundo.",
            NOME_TAREFA_AGENDADA,
            espera,
        )
        if _aguardar_saude(espera, a_cada_iteracao):
            return True
        if sys.platform == "win32" and _pid_na_porta(porta_api()) is not None:
            # Algo escuta na porta (provavelmente o SYSTEM ainda subindo,
            # ou processo alheio): não matar, não duplicar. Segue sondando
            # pelo restante do prazo e desiste sem tocar no processo.
            restante = max(0.0, segundos - espera)
            if restante > 0 and _aguardar_saude(restante, a_cada_iteracao):
                return True
            logger.warning(
                "Porta %s ocupada sem /health e com tarefa SYSTEM presente "
                "— não vou matar nem duplicar o daemon.",
                porta_api(),
            )
            return False
        logger.warning(
            "Daemon da tarefa SYSTEM não respondeu e a porta está livre — "
            "subindo contingência pelo desktop."
        )
    elif not encerrar_na_porta(porta_api()):
        # Porta ocupada por processo alheio/SYSTEM/não confirmado: subir
        # morreria no bind e matar seria errado. Erro visível no log.
        logger.warning(
            "Não foi possível liberar a porta %s com segurança — daemon "
            "não será subido por cima de outro processo.",
            porta_api(),
        )
        return False

    logger.info("Subindo PrintGestAPI.exe de %s", caminho)
    subir(caminho)
    if _aguardar_saude(segundos, a_cada_iteracao):
        return True
    logger.warning("Timeout (%ds) aguardando daemon", int(segundos))
    return False
