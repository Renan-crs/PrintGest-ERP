"""Notificação do sistema operacional (balão do Windows) para avisos do ERP.

Reaproveita as `Notificacao` publicadas na central de banners da UI: quando o
aviso é de severidade `erro` ou `atencao`, um balão nativo complementa o banner
mesmo que a janela esteja minimizada. Falta de system tray (ambientes headless,
Linux sem daemon de notificação) é silenciosa — o banner continua funcionando.
"""

from __future__ import annotations

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

_TRAY: QSystemTrayIcon | None = None


def disponivel() -> bool:
    """True quando a área de notificação do SO está disponível."""
    try:
        return bool(QSystemTrayIcon.isSystemTrayAvailable())
    except Exception:  # pragma: no cover - plataforma sem Qt tray
        return False


def _tipo(severidade: str) -> QSystemTrayIcon.MessageIcon:
    if severidade == "erro":
        return QSystemTrayIcon.MessageIcon.Critical
    if severidade == "atencao":
        return QSystemTrayIcon.MessageIcon.Warning
    return QSystemTrayIcon.MessageIcon.Information


def avisar(
    titulo: str, mensagem: str, severidade: str = "info", icone: QIcon | None = None
) -> bool:
    """Mostra o balão; devolve False quando não há system tray."""
    global _TRAY
    if not disponivel():
        return False
    aplicativo = QApplication.instance()
    if aplicativo is None:
        return False
    if _TRAY is None:
        _TRAY = QSystemTrayIcon(icone or QIcon(), aplicativo)
        _TRAY.show()
    duracao = 10000 if severidade == "erro" else 5000
    _TRAY.showMessage(str(titulo), str(mensagem)[:240], _tipo(severidade), duracao)
    return True


def encerrar() -> None:
    """Fecha o ícone (usado no shutdown do app)."""
    global _TRAY
    if _TRAY is not None:
        _TRAY.hide()
        _TRAY.setParent(None)
        _TRAY = None
