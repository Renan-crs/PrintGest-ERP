"""Cofre local do desktop — DPAPI do Windows para a cópia da sessão (R10).

Em Windows a cópia local do token é cifrada com ``CryptProtectData`` no escopo
do **usuário atual** (sem ``CRYPTPROTECT_LOCAL_MACHINE``), com
``CRYPTPROTECT_UI_FORBIDDEN`` para nunca abrir diálogo de senha. O descritor de
segurança do perfil e o DPAPI impedem que outro usuário — ou um processo que
apenas lê o arquivo — reutilize o token.

Em outros sistemas (desenvolvimento/CI) a função é identidade: o produto suporta
apenas Windows 10/11 64 bits (RF-NF-08) e não há DPAPI. Esse fallback **não** é
uma solução de segurança e não deve ser habilitado em uma instalação de produção.
"""

from __future__ import annotations

import ctypes
import sys

CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_ulong),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def protegido_pelo_sistema() -> bool:
    """`True` quando o runtime pode cifrar com DPAPI (Windows)."""
    return sys.platform == "win32"


def _proteger_win32(dados: bytes) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # `buffer` precisa viver até a chamada terminar: a API guarda um ponteiro.
    buffer = ctypes.create_string_buffer(dados)
    entrada = _DATA_BLOB(
        len(dados), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
    )
    saida = _DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(entrada),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(saida),
    )
    if not ok:
        raise OSError(ctypes.get_last_error())
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        kernel32.LocalFree(saida.pbData)


def _desproteger_win32(blob: bytes) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    buffer = ctypes.create_string_buffer(blob)
    entrada = _DATA_BLOB(
        len(blob), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
    )
    saida = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(entrada),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(saida),
    )
    if not ok:
        raise OSError(ctypes.get_last_error())
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        kernel32.LocalFree(saida.pbData)


def proteger(dados: bytes) -> bytes:
    """Cifra com DPAPI no Windows; identidade apenas em dev/test."""
    return _proteger_win32(dados) if protegido_pelo_sistema() else dados


def desproteger(blob: bytes) -> bytes:
    """Decifra com DPAPI no Windows; identidade apenas em dev/test."""
    return _desproteger_win32(blob) if protegido_pelo_sistema() else blob
