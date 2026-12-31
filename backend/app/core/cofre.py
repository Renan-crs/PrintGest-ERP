"""Cofre do SO para segredos locais (doc de integração RedGest §9.4).

A doc exige que a **chave de ativação** fique em cofre do sistema operacional
(Windows: DPAPI / macOS: Keychain / Linux: Secret Service) e não em texto puro
no banco. Aqui a chave é guardada **cifrada com DPAPI em escopo de máquina**
(`CRYPTPROTECT_LOCAL_MACHINE`): qualquer processo daquele computador consegue
ler, mas o valor é inútil fora dele — isso protege backup/dump do banco sem
exigir uma segunda credencial nem amarrar o segredo ao perfil do usuário que
ativou (o Local API Service pode rodar como serviço, com outra conta).

- `proteger(texto)` → `"dpapi:v1:<base64>"`.
- `revelar(valor)` → volta ao texto; blob ilegível (banco copiado para outra
  máquina) devolve `""`, o que força nova ativação em vez de enviar lixo ao
  RedGest.

AUD-02 (fail-closed): fora de dev/test explícito, texto puro **não** é aceito
em nenhuma direção — `proteger` levanta `CofreIndisponivel` se o DPAPI não
estiver disponível (ou `PRINTGEST_COFRE=nenhum`), em vez de gravar o segredo
em claro com um aviso; e `revelar` devolve `""` para valores sem o prefixo
`dpapi:v1:` (linha legada ou plantada no banco não vira credencial válida —
a instalação reativa a licença). Em dev/test o texto puro continua aceito,
porque a suíte e o desenvolvimento rodam fora do Windows.
"""

from __future__ import annotations

import base64
import ctypes
import logging
import platform

from app.core.config import settings

logger = logging.getLogger(__name__)

PREFIXO = "dpapi:v1:"


class CofreIndisponivel(RuntimeError):
    """Cofre do SO indisponível fora de dev/test: recusar, nunca texto puro."""


def _texto_puro_permitido() -> bool:
    """Texto puro só em dev/test explícito (AUD-02)."""
    return settings.ambiente_desenvolvimento


# CRYPTPROTECT_LOCAL_MACHINE: o blob vale para a máquina, não para o usuário.
_ESCOPO_MAQUINA = 0x04
_DESCRICAO = "printgest-licenca"


class _Blob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _cript32():
    """Carrega `crypt32` (só Windows); `None` quando indisponível."""
    if platform.system() != "Windows":
        return None
    try:
        return ctypes.WinDLL("crypt32", use_last_error=True)
    except (OSError, AttributeError):  # pragma: no cover - Windows sem crypt32
        logger.warning("crypt32 indisponível: cofre do SO desligado.")
        return None


def disponivel() -> bool:
    """`True` quando o cofre do SO está configurado e existe nesta máquina."""
    return (settings.cofre or "").lower() == "dpapi" and _cript32() is not None


def _executar(dados: bytes, *, proteger_dados: bool) -> bytes | None:
    """Chama CryptProtectData/CryptUnprotectData; `None` em falha."""
    lib = _cript32()
    if lib is None:
        return None
    origem = ctypes.create_string_buffer(dados, len(dados))
    entrada = _Blob(len(dados), ctypes.cast(origem, ctypes.POINTER(ctypes.c_ubyte)))
    saida = _Blob()
    if proteger_dados:
        ok = lib.CryptProtectData(
            ctypes.byref(entrada),
            _DESCRICAO,
            None,
            None,
            None,
            _ESCOPO_MAQUINA,
            ctypes.byref(saida),
        )
    else:
        ok = lib.CryptUnprotectData(
            ctypes.byref(entrada),
            None,
            None,
            None,
            None,
            _ESCOPO_MAQUINA,
            ctypes.byref(saida),
        )
    if not ok:
        logger.warning(
            "DPAPI falhou ao %s o segredo da licença (erro %s).",
            "proteger" if proteger_dados else "revelar",
            ctypes.get_last_error(),  # type: ignore[attr-defined]  # só Windows
        )
        return None
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(saida.pbData)  # type: ignore[attr-defined]


def proteger(texto: str) -> str:
    """Guarda o segredo no cofre; devolve o valor pronto para o banco.

    Fora de dev/test, sem DPAPI utilizável levanta `CofreIndisponivel` —
    gravar em texto puro degradando em silêncio era o bypass da AUD-02.
    """
    if not texto:
        return ""
    if not disponivel():
        if _texto_puro_permitido():
            return texto
        raise CofreIndisponivel(
            "Cofre do sistema operacional (DPAPI) indisponível nesta "
            "instalação: o segredo NÃO será gravado em texto puro. "
            "Verifique PRINTGEST_COFRE=dpapi e se o serviço roda no Windows."
        )
    cifrado = _executar(texto.encode("utf-8"), proteger_dados=True)
    if not cifrado:
        if _texto_puro_permitido():
            return texto
        raise CofreIndisponivel(
            "O DPAPI falhou ao proteger o segredo: ele NÃO será gravado em "
            "texto puro. Verifique o serviço no Windows e tente novamente."
        )
    return PREFIXO + base64.b64encode(cifrado).decode("ascii")


def revelar(valor: str | None) -> str:
    """Devolve o segredo em claro; `""` quando o blob é ilegível nesta máquina."""
    if not valor:
        return ""
    if not valor.startswith(PREFIXO):
        if _texto_puro_permitido():
            # Dev/test sem DPAPI: o valor guardado já é texto puro.
            return valor
        # AUD-02: linha legada em texto puro ou valor plantado direto no
        # banco não é credencial válida em produção — força reativação em
        # vez de aceitar a "chave" escrita por quem tem escrita no banco.
        logger.error(
            "Segredo de licença sem o prefixo do cofre recusado fora de "
            "dev/test (texto puro não é aceito); reative a licença."
        )
        return ""
    if _cript32() is None:
        return ""
    try:
        cifrado = base64.b64decode(valor[len(PREFIXO) :], validate=True)
    except (ValueError, TypeError):
        logger.warning("Chave de licença no cofre está corrompida.")
        return ""
    claro = _executar(cifrado, proteger_dados=False)
    if not claro:
        logger.warning(
            "Não foi possível abrir a chave de licença no cofre (banco de outra máquina?)."
        )
        return ""
    return claro.decode("utf-8", errors="replace")
