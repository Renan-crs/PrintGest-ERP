"""Tema Claro, Escuro ou Automático (segue o computador). Requer Qt >= 6.5."""

from __future__ import annotations

import sys
from contextlib import contextmanager
from enum import Enum
from pathlib import Path
from string import Template

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from .tokens import DARK, LIGHT

SETTINGS_KEY = "ui/theme_mode"
# No executável PyInstaller, incluir base.qss em "datas", em ui/theme/.
QSS_PATH = Path(__file__).with_name("base.qss")


class ThemeMode(str, Enum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


def _windows_scheme() -> str | None:
    if sys.platform != "win32":
        return None
    import winreg

    path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
    except OSError:
        return None
    return "light" if value else "dark"


def detect_system_scheme() -> str:
    scheme = QGuiApplication.styleHints().colorScheme()
    if scheme == Qt.ColorScheme.Light:
        return "light"
    if scheme == Qt.ColorScheme.Dark:
        return "dark"
    return _windows_scheme() or "dark"


class ThemeManager(QObject):
    """Instanciar uma vez, logo após o QApplication e antes da primeira janela."""

    theme_changed = Signal(str)  # "light" ou "dark"

    def __init__(
        self,
        app: QApplication,
        settings: QSettings | None = None,
        font_family: str | None = None,
    ):
        super().__init__(app)
        self._app = app
        # Família resolvida do tema atual (Inter/Segoe UI): entra no QSS
        # portado, que declara font-family "Inter" como no tema único.
        self._font_family = font_family
        # QSettings: preferência por usuário do Windows e por estação
        # (mesma org/app do restante do desktop).
        self._settings = settings or QSettings("PrintGest", "PrintGest ERP")
        self._template = Template(QSS_PATH.read_text(encoding="utf-8"))
        try:
            self._mode = ThemeMode(self._settings.value(SETTINGS_KEY, "system"))
        except ValueError:
            self._mode = ThemeMode.SYSTEM
        self._effective: str | None = None
        self._temporario_claro = False
        app.setStyle("Fusion")
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._on_system_change)
        self._apply()

    @property
    def mode(self) -> ThemeMode:
        return self._mode

    @property
    def effective(self) -> str:
        return self._effective

    def color(self, token: str) -> QColor:
        """Para gráficos, delegates e widgets desenhados à mão."""
        return QColor(self._tokens()[token])

    def set_mode(self, mode: ThemeMode) -> None:
        self._mode = ThemeMode(mode)
        self._settings.setValue(SETTINGS_KEY, self._mode.value)
        self._apply()

    @contextmanager
    def temporary_light(self):
        """Força o tema claro só no bloco (impressão/PDF — RF-UI-07).

        Override de efetivo, não de modo: a preferência configurada e a
        persistida ficam intactas, e `mode` continua devolvendo a escolha
        do usuário dentro do bloco. Emite `theme_changed` nas duas viradas.
        """
        self._temporario_claro = True
        try:
            self._apply()
            yield self
        finally:
            self._temporario_claro = False
            self._apply()

    def _tokens(self) -> dict[str, str]:
        return LIGHT if self._effective == "light" else DARK

    def _on_system_change(self, *_) -> None:
        if self._mode is ThemeMode.SYSTEM and not self._temporario_claro:
            # Aplica depois de o Qt atualizar a paleta padrão.
            QTimer.singleShot(0, self._apply)

    def _sync_native(self) -> None:
        """Qt >= 6.8: barra de título e diálogos nativos acompanham a escolha."""
        hints = QGuiApplication.styleHints()
        if not hasattr(hints, "setColorScheme"):
            return
        if self._temporario_claro:
            hints.setColorScheme(Qt.ColorScheme.Light)
        elif self._mode is ThemeMode.SYSTEM:
            hints.unsetColorScheme()
        else:
            hints.setColorScheme(
                Qt.ColorScheme.Light
                if self._mode is ThemeMode.LIGHT
                else Qt.ColorScheme.Dark
            )

    def _apply(self) -> None:
        self._sync_native()
        effective = (
            "light"
            if self._temporario_claro
            else detect_system_scheme()
            if self._mode is ThemeMode.SYSTEM
            else self._mode.value
        )
        changed = effective != self._effective
        self._effective = effective
        t = self._tokens()

        palette = QPalette()
        roles = {
            "Window": "bg",
            "WindowText": "text",
            "Base": "surface",
            "AlternateBase": "surface_alt",
            "Text": "text",
            "Button": "surface_alt",
            "ButtonText": "text",
            "Highlight": "primary",
            "HighlightedText": "on_primary",
            "ToolTipBase": "surface_alt",
            "ToolTipText": "text",
            "PlaceholderText": "text_muted",
            "Link": "focus",
        }
        for role, token in roles.items():
            palette.setColor(getattr(QPalette.ColorRole, role), QColor(t[token]))
        for role in ("WindowText", "Text", "ButtonText"):
            palette.setColor(
                QPalette.ColorGroup.Disabled,
                getattr(QPalette.ColorRole, role),
                QColor(t["text_muted"]),
            )
        self._app.setPalette(palette)
        valores = dict(t)
        ativos = Path(__file__).resolve().parent.parent / "assets"
        valores["asset_check"] = (ativos / "check.svg").as_posix()
        valores["asset_ponto"] = (ativos / "ponto.svg").as_posix()
        valores["asset_seta"] = (ativos / "seta-combo.svg").as_posix()
        qss = self._template.substitute(valores)
        if self._font_family:
            qss = qss.replace('"Inter"', f'"{self._font_family}"')
        self._app.setStyleSheet(qss)
        if changed:
            self.theme_changed.emit(effective)
