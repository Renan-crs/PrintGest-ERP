"""Instância única do desktop por sessão do Windows.

Até a 0.6.45 o logon podia abrir dois ``PrintGest.exe`` (entrada HKLM do
instalador + entrada HKCU do app) e nada impedia a duplicidade. O mutex
nomeado ``Local\\...`` é por sessão de logon: outro usuário logado na mesma
máquina continua podendo abrir o dele, mas o mesmo usuário nunca fica com
duas janelas/processos.

Fora do Windows (dev/CI de portabilidade) é no-op. Falha ao criar o mutex
nunca bloqueia a abertura (fail-open): duplicar é ruim, não abrir é pior.
O módulo é sem Qt (testável puro); quem decide sair/focar é o ``main.py``.
"""

from __future__ import annotations

import logging
import sys

logger = logging.getLogger("printgest.desktop")

NOME_MUTEX = r"Local\PrintGestERP-Desktop"
_ERRO_JA_EXISTE = 183  # ERROR_ALREADY_EXISTS
_SW_RESTORE = 9

# Handle do mutex da instância dona: precisa viver enquanto o processo viver,
# senão o Windows libera o nome e a próxima abertura vira "primeira" de novo.
_handle = None


def _kernel32():
    import ctypes

    # use_last_error: o GetLastError do ctypes só é confiável assim.
    return ctypes.WinDLL("kernel32", use_last_error=True)


def _ultimo_erro(kernel32) -> int:
    get_last_error = getattr(kernel32, "GetLastError", None)
    if get_last_error is not None:
        return int(get_last_error())
    import ctypes

    return int(ctypes.get_last_error())


def adquirir(nome: str = NOME_MUTEX, *, _kernel32_injetado=None) -> bool:
    """True se esta é a instância dona; False se já há uma aberta na sessão."""
    global _handle
    if _kernel32_injetado is None and sys.platform != "win32":
        return True
    try:
        kernel32 = _kernel32_injetado or _kernel32()
        handle = kernel32.CreateMutexW(None, False, nome)
        if not handle:
            logger.warning(
                "Mutex de instância única não criado (erro %s) — abrindo assim mesmo.",
                _ultimo_erro(kernel32),
            )
            return True
        if _ultimo_erro(kernel32) == _ERRO_JA_EXISTE:
            kernel32.CloseHandle(handle)
            return False
    except Exception:
        logger.warning(
            "Falha no mutex de instância única — abrindo assim mesmo.",
            exc_info=True,
        )
        return True
    _handle = handle
    return True


def focar_existente(titulo: str = "PrintGest ERP", *, _user32_injetado=None) -> bool:
    """Traz a janela da instância já aberta para frente (best-effort)."""
    if _user32_injetado is None and sys.platform != "win32":
        return False
    try:
        if _user32_injetado is not None:
            user32 = _user32_injetado
        else:
            import ctypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
        janela = user32.FindWindowW(None, titulo)
        if not janela:
            # Janela principal ainda não existe (login/ativação têm outro
            # título): a segunda instância sai do mesmo jeito, sem duplicar.
            return False
        if user32.IsIconic(janela):
            user32.ShowWindow(janela, _SW_RESTORE)
        user32.SetForegroundWindow(janela)
        return True
    except Exception:
        logger.warning("Não foi possível focar a janela existente.", exc_info=True)
        return False


def liberar(*, _kernel32_injetado=None) -> None:
    """Libera o mutex (testes/encerramento ordenado)."""
    global _handle
    if _handle is None:
        return
    try:
        kernel32 = _kernel32_injetado or _kernel32()
        kernel32.CloseHandle(_handle)
    except Exception:
        pass
    _handle = None
