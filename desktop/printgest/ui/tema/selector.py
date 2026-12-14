"""Controle para Configurações > Aparência."""

from PySide6.QtWidgets import QComboBox

from .manager import ThemeManager, ThemeMode


class ThemeSelector(QComboBox):
    def __init__(self, manager: ThemeManager, parent=None):
        super().__init__(parent)
        self.setAccessibleName("Tema")
        for label, mode in (
            ("Automático (seguir o computador)", ThemeMode.SYSTEM),
            ("Claro", ThemeMode.LIGHT),
            ("Escuro", ThemeMode.DARK),
        ):
            self.addItem(label, mode.value)
        self.setCurrentIndex(self.findData(manager.mode.value))
        self.currentIndexChanged.connect(
            lambda _: manager.set_mode(ThemeMode(self.currentData()))
        )
