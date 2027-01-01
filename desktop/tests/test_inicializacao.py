"""Inicialização com o Windows: padrão ligado, preferência local e dono único.

0.6.46: só o app grava, e só em HKCU. O instalador gravava via HKA=HKLM
em modo admin e o logon abria dois PrintGest.exe.
"""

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


class _WinregFake:
    """winreg mínimo: registra em qual hive cada operação caiu."""

    HKEY_CURRENT_USER = "HKCU"
    HKEY_LOCAL_MACHINE = "HKLM"
    KEY_SET_VALUE = 0x0002
    REG_SZ = 1

    def __init__(self):
        self.operacoes: list[tuple] = []

    def CreateKey(self, hive, caminho):
        self.operacoes.append(("CreateKey", hive, caminho))
        return _ChaveFake(self, hive)

    def OpenKey(self, hive, caminho, *_a):
        self.operacoes.append(("OpenKey", hive, caminho))
        return _ChaveFake(self, hive)


class _ChaveFake:
    def __init__(self, registro, hive):
        self._registro = registro
        self._hive = hive

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _instalar_winreg_fake(monkeypatch) -> _WinregFake:
    import sys
    import types

    fake = _WinregFake()
    fake.SetValueEx = lambda chave, nome, _r, _tipo, valor: fake.operacoes.append(
        ("SetValueEx", chave._hive, nome, valor)
    )
    fake.DeleteValue = lambda chave, nome: fake.operacoes.append(
        ("DeleteValue", chave._hive, nome)
    )
    fake.QueryValueEx = lambda chave, nome: ('"C:\\PrintGest.exe"', 1)
    modulo = types.ModuleType("winreg")
    modulo.__dict__.update(fake.__dict__)
    modulo.HKEY_CURRENT_USER = fake.HKEY_CURRENT_USER
    modulo.HKEY_LOCAL_MACHINE = fake.HKEY_LOCAL_MACHINE
    modulo.KEY_SET_VALUE = fake.KEY_SET_VALUE
    modulo.REG_SZ = fake.REG_SZ
    modulo.CreateKey = fake.CreateKey
    modulo.OpenKey = fake.OpenKey
    modulo.SetValueEx = fake.SetValueEx
    modulo.DeleteValue = fake.DeleteValue
    modulo.QueryValueEx = fake.QueryValueEx
    monkeypatch.setitem(sys.modules, "winreg", modulo)
    return fake


def test_habilitar_desabilitar_so_tocam_hkcu(monkeypatch):
    fake = _instalar_winreg_fake(monkeypatch)
    monkeypatch.setattr(inicializacao.sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        inicializacao.sys, "executable", r"C:\Program Files\PrintGest\PrintGest.exe"
    )
    inicializacao.habilitar()
    inicializacao.desabilitar()
    assert fake.operacoes, "nenhuma operação de registro registrada"
    assert all(op[1] == "HKCU" for op in fake.operacoes), fake.operacoes
    assert any(op[0] == "SetValueEx" and op[2] == "PrintGest" for op in fake.operacoes)
    assert any(op[0] == "DeleteValue" and op[2] == "PrintGest" for op in fake.operacoes)


def test_instalador_nao_grava_autostart_e_limpa_legado():
    """Regra estática (espelho do validar_regra_instalador.ps1)."""
    import re
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[2]
    iss = (raiz / "installer" / "PrintGest.iss").read_text(encoding="utf-8")
    assert not re.search(r"(?m)^Root:\s*(HKA|HKLM)[^\r\n]*CurrentVersion\\Run", iss), (
        "instalador voltou a gravar autostart em HKA/HKLM"
    )
    assert "procedure LimparAutostartLegado" in iss
    assert "RegDeleteValue(HKLM," in iss
    assert "WOW6432Node" in iss
    assert "procedure CurUninstallStepChanged" in iss
    assert "RegDeleteValue(HKCU," in iss
    validador = (raiz / "scripts" / "validar_regra_instalador.ps1").read_text(
        encoding="utf-8"
    )
    assert "LimparAutostartLegado" in validador
