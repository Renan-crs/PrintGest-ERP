"""Download validado e disparo do instalador (Fase 2, sem code signing).

O instalador é lançado em processo **destacado**: o `PrepareToInstall` do
`PrintGest.iss` encerra `PrintGest.exe` e `PrintGestAPI.exe`, então o processo
que disparou a atualização não pode ser o desktop. Após a instalação silenciosa,
a própria `[Run]` do instalador reabre o aplicativo (sem `skipifsilent`).

O instalador não é assinado nesta fase: o Windows SmartScreen pode exibir um
aviso. Isso é informado ao usuário antes do download e não pode ser suppressado
aqui — a única forma correta é adquirir certificado de code signing.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import subprocess
import sys
from pathlib import Path, PureWindowsPath

import httpx

from printgest.core.atualizacao import novo_cliente

_HOST_GITHUB = "github.com"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
# O setup do SERVIDOR carrega PostgreSQL embarcado (~266 MB) e era recusado
# pelo limite antigo de 200 MB ("Instalador excede o tamanho permitido").
# 400 MB cobre o servidor com folga; a estação fica em ~39 MB.
_TAMANHO_MAX = 400 * 1024 * 1024

logger = logging.getLogger("printgest.desktop")


class ErroAtualizacao(RuntimeError):
    """Falha de download ou validação do instalador."""


def diretorio_downloads() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return base / "PrintGest" / "updates"


def _sha256(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def _validar(info: dict) -> tuple[str, str, str]:
    arquivo = str(info.get("arquivo") or "")
    if (
        not arquivo.lower().endswith(".exe")
        or "/" in arquivo
        or "\\" in arquivo
        or arquivo.startswith(".")
    ):
        raise ErroAtualizacao("Nome de instalador inválido no manifesto.")
    url = str(info.get("download_url") or "")
    try:
        if httpx.URL(url).host.lower() != _HOST_GITHUB:
            raise ErroAtualizacao("URL de download fora do GitHub.")
    except ErroAtualizacao:
        raise
    except Exception as exc:
        raise ErroAtualizacao("URL de download inválida.") from exc
    esperado = str(info.get("sha256") or "").lower()
    if not _SHA256.fullmatch(esperado):
        raise ErroAtualizacao("Hash SHA-256 inválido no manifesto.")
    return arquivo, url, esperado


def baixar_instalador(info: dict, cliente: httpx.Client | None = None) -> Path:
    """Baixa o instalador e devolve o caminho somente se o SHA-256 conferir."""
    arquivo, url, esperado = _validar(info)
    destino = diretorio_downloads() / arquivo
    if destino.exists() and _sha256(destino) == esperado:
        logger.info("Instalador já baixado e validado: %s", arquivo)
        return destino

    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_suffix(".download")
    pertence_ao_chamador = cliente is None
    cliente = cliente or novo_cliente(timeout=30.0)
    try:
        with cliente.stream("GET", url) as resposta:
            if resposta.status_code != 200:
                raise ErroAtualizacao(f"Download falhou (HTTP {resposta.status_code}).")
            tamanho = 0
            with temporario.open("wb") as saida:
                for bloco in resposta.iter_bytes(chunk_size=1024 * 1024):
                    tamanho += len(bloco)
                    if tamanho > _TAMANHO_MAX:
                        raise ErroAtualizacao("Instalador excede o tamanho permitido.")
                    saida.write(bloco)
    except (httpx.HTTPError, OSError) as exc:
        temporario.unlink(missing_ok=True)
        raise ErroAtualizacao("Falha de rede ao baixar o instalador.") from exc
    except ErroAtualizacao:
        temporario.unlink(missing_ok=True)
        raise
    finally:
        if pertence_ao_chamador:
            cliente.close()

    if _sha256(temporario) != esperado:
        temporario.unlink(missing_ok=True)
        raise ErroAtualizacao(
            "O arquivo baixado não confere com o SHA-256 da release. "
            "Nada foi executado."
        )
    temporario.replace(destino)
    logger.info("Instalador validado: %s (%s bytes)", arquivo, destino.stat().st_size)
    return destino


def pasta_instalacao_atual() -> Path | None:
    """Pasta ``{app}`` desta instalação, ou ``None`` fora do pacote.

    No pacote o desktop vive em ``{app}\\PrintGest\\PrintGest.exe``; a
    atualização silenciosa precisa mirar essa pasta (``/DIR=``) — sem isso,
    numa instalação fora do C: (ex.: ``D:\\PrintGest``) o Setup criaria uma
    segunda instalação vazia em Program Files e os dados reais ficariam
    órfãos no disco escolhido (0.6.47).
    """
    if not getattr(sys, "frozen", False):
        return None
    exe = PureWindowsPath(sys.executable)
    if exe.parent.name.lower() != "printgest":
        return None
    return Path(str(exe.parent.parent))


def comando_instalador(caminho: Path, pasta: Path | None = None) -> list[str]:
    """Linha de comando do Setup silencioso, sempre na pasta atual."""
    comando = [str(caminho), "/VERYSILENT", "/NORESTART"]
    if pasta is not None:
        comando.append(f"/DIR={pasta}")
    return comando


def iniciar_instalador(caminho: Path) -> int:
    """Dispara o Setup em processo destacado e devolve o PID."""
    if not caminho.is_file() or caminho.suffix.lower() != ".exe":
        raise ErroAtualizacao("Instalador não encontrado.")
    flags = 0
    for nome in (
        "CREATE_NO_WINDOW",
        "DETACHED_PROCESS",
        "CREATE_NEW_PROCESS_GROUP",
    ):
        flags |= getattr(subprocess, nome, 0)
    processo = subprocess.Popen(
        comando_instalador(caminho, pasta_instalacao_atual()),
        creationflags=flags,
        close_fds=True,
        cwd=str(caminho.parent),
    )
    logger.info("Instalador iniciado (pid=%s): %s", processo.pid, caminho.name)
    return processo.pid
