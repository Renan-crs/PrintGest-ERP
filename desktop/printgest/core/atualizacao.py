"""Descoberta de nova versão via manifesto publicado na release do GitHub.

Fase 1 da análise de atualização: **apenas avisa**. Nenhum download, nenhuma
instalação, nenhuma alteração de sessão. Falha de rede, 404 ou manifesto
malformado são registrados no log e resultam em `None` — o sistema continua
funcionando exatamente como antes.

O manifesto `latest.json` é um asset da última release, então a URL é fixa e
não depende de autenticação nem da API local.

TIPO_DE_RELAXE:
- "release" (padrão): notifica normalmente.
- "beta": NÃO notifica - versão beta é apenas para testes em ambiente controlado.
- "alpha": NÃO notifica - versão alpha é apenas para testes em ambiente controlado.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from typing import Any

import httpx

URL_MANIFESTO = (
    "https://github.com/Renan-crs/PrintGest-ERP/releases/latest/download/latest.json"
)
# Instaladores separados por papel (0.6.24+): cada modo lê o SEU manifesto
# e baixa o SEU instalador — estação nunca recebe o setup de servidor.
URL_MANIFESTO_SERVIDOR = (
    "https://github.com/Renan-crs/PrintGest-ERP/releases/latest/download/latest-servidor.json"
)
URL_MANIFESTO_ESTACAO = (
    "https://github.com/Renan-crs/PrintGest-ERP/releases/latest/download/latest-estacao.json"
)
_HOST_GITHUB = "github.com"
_VERSAO = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

# Tipos de release que NÃO devem gerar notificação
_TIPOS_NAO_NOTIFICAR = {"beta", "alpha"}

logger = logging.getLogger("printgest.desktop")

_LOCK_SSLKEYLOG = threading.Lock()


def novo_cliente(timeout: float = 5.0) -> httpx.Client:
    """Cria o cliente HTTP do GitHub sem herdar `SSLKEYLOGFILE` do ambiente.

    O `ssl.create_default_context()` usado pelo httpx ao montar o contexto TLS
    abre o arquivo apontado por `SSLKEYLOGFILE`. Em algumas máquinas essa
    variável é injetada por software de segurança e aponta para
    ``\\\\?\\Volume{...}\\virtual_file.log``, sem permissão de escrita para o
    usuário comum: a construção do cliente falha com `PermissionError` antes
    de qualquer requisição. O mesmo padrão já é usado pelo cliente da API
    local em `core/api.py`.

    A variável é restaurada logo após a construção (que é onde o contexto é
    criado), preservando a configuração de TLS/proxy do restante do processo.
    """
    with _LOCK_SSLKEYLOG:
        keylog = os.environ.pop("SSLKEYLOGFILE", None)
        try:
            return httpx.Client(timeout=timeout, follow_redirects=True)
        finally:
            if keylog is not None:
                os.environ["SSLKEYLOGFILE"] = keylog


def _tupla_versao(valor: str) -> tuple[int, int, int]:
    """Extrai `MAIOR.MENOR.PATCH`, ignorando prefixo `v` e sufixos."""
    match = _VERSAO.match(str(valor).strip())
    if not match:
        return (0, 0, 0)
    return tuple(int(parte) for parte in match.groups())


def _sem_prefixo(valor: str) -> str:
    """Remove o `v` da tag (`v0.6.33-beta.1` -> `0.6.33-beta.1`).

    O `shared.versao` trabalha com a versão pura; o prefixo pertence à tag.
    """
    texto = str(valor).strip()
    if len(texto) > 1 and texto[0] in "vV" and texto[1].isdigit():
        return texto[1:]
    return texto


def versao_e_maior(atual: str, disponivel: str) -> bool:
    """True quando `disponivel` é mais nova que `atual` (precedência SemVer).

    Usa `shared.versao.comparar` — a implementação ÚNICA da regra no produto
    (mesma do desktop, backend e validar_versao). Assim
    `0.6.33 > 0.6.33-beta.1 > 0.6.33-beta` sem casos especiais.
    """
    from shared.versao import comparar

    try:
        return comparar(_sem_prefixo(disponivel), _sem_prefixo(atual)) > 0
    except ValueError:
        # Versão legada fora do SemVer: decide só pelo núcleo numérico.
        return _tupla_versao(disponivel) > _tupla_versao(atual)


def e_pre_release(valor: str) -> bool:
    """True quando a versão é um pré-lançamento SemVer (ex.: 0.6.33-beta.1)."""
    from shared.versao import valida

    versao = valida(_sem_prefixo(valor))
    return versao is not None and versao.pre is not None


def _manifesto_valido(dados: Any, estacao: bool = False) -> bool:
    if not isinstance(dados, dict):
        return False
    if not _VERSAO.match(str(dados.get("versao", ""))):
        return False
    arquivo = str(dados.get("arquivo", ""))
    if not arquivo.lower().endswith(".exe"):
        return False
    # O instalador precisa ser DO papel desta máquina (nunca cruzar). O nome
    # legado unificado (PrintGest-Setup-*, pré-separação) só vale no servidor:
    # numa estação, o setup silencioso nasceria como servidor.
    nome = arquivo.lower()
    if estacao:
        if "estacao" not in nome or "servidor" in nome:
            return False
    elif "estacao" in nome or (
        "servidor" not in nome and not nome.startswith("printgest-setup-")
    ):
        return False
    if not _SHA256.match(str(dados.get("sha256", ""))):
        return False
    url = str(dados.get("url", ""))
    try:
        if httpx.URL(url).host.lower() != _HOST_GITHUB:
            return False
    except Exception:
        return False
    return True


def carregar_manifesto(
    cliente: httpx.Client | None = None, estacao: bool = False
) -> dict | None:
    """Busca e valida o manifesto DO PAPEL desta máquina; nunca levanta."""
    pertence_ao_chamador = cliente is None
    url = URL_MANIFESTO_ESTACAO if estacao else URL_MANIFESTO_SERVIDOR
    try:
        cliente = cliente or novo_cliente()
        resp = cliente.get(url)
        if resp.status_code != 200:
            logger.info("Sem atualização: manifesto HTTP %s", resp.status_code)
            return None
        dados = resp.json()
        if not _manifesto_valido(dados, estacao=estacao):
            logger.warning("Manifesto de atualização inválido; ignorado.")
            return None
        return dados
    except (httpx.HTTPError, ValueError, TypeError, OSError) as exc:
        # `PermissionError` (SSLKEYLOGFILE) é subclass de OSError e acontecia
        # na criação do client, fora do try — vazava para a tarefa em background.
        logger.info("Verificação de atualização indisponível: %s", type(exc).__name__)
        return None
    finally:
        if pertence_ao_chamador and cliente is not None:
            cliente.close()


def verificar(
    versao_atual: str, cliente: httpx.Client | None = None, estacao: bool = False
) -> dict | None:
    """Devolve dados para o banner somente se houver versão mais nova.
    
    NÃO notifica sobre releases beta ou alpha — esses tipos são apenas para
    testes em ambiente controlado. Um beta só vira notificação quando for
    promovido a release.
    """
    manifesto = carregar_manifesto(cliente, estacao=estacao)
    if manifesto is None:
        return None
    # Release latest notifica instalações pré-release E latest; só o próprio
    # pré-release não notifica (abaixo). Pela precedência SemVer a versão final
    # já vence o beta de mesmo número (0.6.33 > 0.6.33-beta.1).
    if not versao_e_maior(versao_atual, manifesto["versao"]):
        return None
    
    # Não notifica sobre beta/alpha - apenas para testes controlados
    tipo = str(manifesto.get("tipo", "release")).lower()
    if tipo in _TIPOS_NAO_NOTIFICAR:
        logger.info("Versao %s e %s - notificação suprimida para ambiente de testes", 
                    manifesto["versao"], tipo)
        return None
    
    notas = manifesto.get("notas") or []
    if isinstance(notas, str):
        notas = [notas]
    return {
        "versao_nova": manifesto["versao"],
        "arquivo": manifesto["arquivo"],
        "sha256": manifesto["sha256"],
        "download_url": manifesto["url"],
        # Página da release para o botão "Ver atualização" (a `url` baixa o .exe).
        "release_url": str(manifesto.get("release_url") or manifesto["url"]),
        "revisoes": [str(n) for n in notas[:3]],
        "data": str(manifesto.get("data", "")),
        "tipo": tipo,
    }
