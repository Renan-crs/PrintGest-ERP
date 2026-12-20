"""Inicialização com o Windows (0.6.39): padrão ligado e preferência local."""

from __future__ import annotations

import pytest
from printgest.core import inicializacao
from PySide6.QtCore import QSettings


def _ajustes(tmp_path) -> QSettings:
    return QSettings(str(tmp_path / "conf.ini"), QSettings.Format.IniFormat)


@pytest.fixture()
def registro(monkeypatch) -> list[str]:
    """Espia habilitar/desabilitar sem tocar no registro do Windows."""
    chamadas: list[str] = []
    monkeypatch.setattr(inicializacao, "habilitar", lambda: chamadas.append("on"))
    monkeypatch.setattr(inicializacao, "desabilitar", lambda: chamadas.append("off"))
    return chamadas


def test_padrao_e_ligado(tmp_path, registro):
    """Nunca escolhido = ligado (o instalador já criou a entrada)."""
    ajustes = _ajustes(tmp_path)
    assert inicializacao.esta_habilitada(ajustes) is True
    inicializacao.aplicar_padrao(ajustes)
    assert registro == ["on"]


def test_desligar_persiste_e_nao_religa_no_boot(tmp_path, registro):
    ajustes = _ajustes(tmp_path)
    inicializacao.definir(False, ajustes)
    assert registro == ["off"]
    # Nova leitura (outro processo) mantém a escolha...
    assert inicializacao.esta_habilitada(_ajustes(tmp_path)) is False
    # ...e o boot seguinte NÃO religa sozinho.
    inicializacao.aplicar_padrao(_ajustes(tmp_path))
    assert registro == ["off", "off"]


def test_religar(tmp_path, registro):
    ajustes = _ajustes(tmp_path)
    inicializacao.definir(False, ajustes)
    inicializacao.definir(True, ajustes)
    assert registro == ["off", "on"]
    assert inicializacao.esta_habilitada(_ajustes(tmp_path)) is True


def test_dev_nao_grava_registro(monkeypatch):
    """Em desenvolvimento (não empacotado) nada é registrado no Windows."""
    monkeypatch.delenv("_MEIPASS", raising=False)
    assert inicializacao._comando() is None
