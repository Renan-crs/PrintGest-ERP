"""Balão nativo do sistema operacional para avisos da central."""

from typing import ClassVar

from printgest.core import notificacao_sistema as ns
from PySide6.QtWidgets import QSystemTrayIcon


class _TrayFalso:
    mensagens: ClassVar[list[tuple[str, str, object, int]]] = []

    def __init__(self, icone=None, pai=None):
        pass

    def show(self):
        pass

    def showMessage(self, titulo, mensagem, tipo, duracao):
        self.mensagens.append((titulo, mensagem, tipo, duracao))

    def hide(self):
        pass

    def setParent(self, _pai):
        pass


def test_avisar_sem_system_tray_e_silencioso(app, monkeypatch):
    monkeypatch.setattr(
        QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False)
    )
    assert ns.avisar("Título", "Mensagem") is False


def test_avisar_com_tray_mostra_balao(app, monkeypatch):
    _TrayFalso.mensagens.clear()
    monkeypatch.setattr(
        QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True)
    )
    monkeypatch.setattr(ns, "_TRAY", None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", _TrayFalso.showMessage)
    monkeypatch.setattr(ns, "_TRAY", _TrayFalso())

    assert ns.avisar("Estoque crítico", "12 itens abaixo do mínimo", "erro") is True
    titulo, mensagem, _tipo, duracao = _TrayFalso.mensagens[-1]
    assert titulo == "Estoque crítico"
    assert "12 itens" in mensagem
    assert duracao == 10000
