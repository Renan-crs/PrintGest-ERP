"""Inicialização do PrintGest junto com o Windows (0.6.39).

Padrão **LIGADO**, com dono único: só o app grava a entrada em
``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` (por usuário
do Windows). O instalador NÃO grava autostart — até a 0.6.45 ele gravava
via Inno ``HKA``, que em modo administrativo é HKLM, e o logon abria dois
``PrintGest.exe`` (HKLM + HKCU); a atualização apaga o valor legado em
HKLM. A preferência local (QSettings) pode desligar, e é respeitada a
cada execução (nunca religa sozinha). Usuário que nunca abriu o app não
recebe autostart herdado da máquina — recebe ao abrir a primeira vez.

Em desenvolvimento (executável não empacotado) nada é gravado no registro:
registrar o ``python.exe`` do venv no boot do Windows seria um efeito
colateral indesejado.
"""

from __future__ import annotations

import logging
import sys

logger = logging.getLogger("printgest.desktop")

NOME_ENTRADA = "PrintGest"
CHAVE_PREFERENCIA = "inicio_com_windows"
CAMINHO_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
_LIGADO = {"1", "true", "yes", "on", "sim"}


def _ajustes(ajustes=None):
    if ajustes is not None:
        return ajustes
    from PySide6.QtCore import QSettings

    return QSettings("PrintGest", "PrintGest ERP")


def _comando() -> str | None:
    """Linha do registro: só o exe instalado; ``None`` em desenvolvimento."""
    if not getattr(sys, "frozen", False):
        return None
    return f'"{sys.executable}"'


def entrada_existe() -> bool:
    """True quando o Windows já abriria o PrintGest no próximo logon."""
    try:
        import winreg
    except ImportError:  # fora do Windows (CI de portabilidade)
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CAMINHO_RUN) as chave:
            winreg.QueryValueEx(chave, NOME_ENTRADA)
        return True
    except OSError:
        return False


def habilitar() -> None:
    """Cria/atualiza a entrada do usuário atual (HKCU\\...\\Run)."""
    comando = _comando()
    if comando is None:
        return
    try:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, CAMINHO_RUN) as chave:
            winreg.SetValueEx(chave, NOME_ENTRADA, 0, winreg.REG_SZ, comando)
    except OSError:
        logger.warning(
            "Não foi possível habilitar a inicialização com o Windows",
            exc_info=True,
        )


def desabilitar() -> None:
    """Remove a entrada (sem erro se ela não existir)."""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, CAMINHO_RUN, 0, winreg.KEY_SET_VALUE
        ) as chave:
            winreg.DeleteValue(chave, NOME_ENTRADA)
    except (ImportError, OSError):
        pass


def esta_habilitada(ajustes=None) -> bool:
    """Preferência do usuário; nunca escolhida = padrão LIGADO."""
    valor = _ajustes(ajustes).value(CHAVE_PREFERENCIA)
    if valor is None:
        return True
    return str(valor).strip().lower() in _LIGADO


def definir(ligada: bool, ajustes=None) -> None:
    """Grava a escolha das configurações e aplica na hora."""
    ajustes = _ajustes(ajustes)
    ajustes.setValue(CHAVE_PREFERENCIA, "true" if ligada else "false")
    ajustes.sync()
    if ligada:
        habilitar()
    else:
        desabilitar()


def aplicar_padrao(ajustes=None) -> None:
    """No boot do app: garante o estado escolhido (1ª vez = liga)."""
    if esta_habilitada(ajustes):
        habilitar()
    else:
        desabilitar()
