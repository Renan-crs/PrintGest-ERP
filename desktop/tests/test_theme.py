"""Tema Claro/Escuro/Automático (U1): manager, tokens, seletor e impressão."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from printgest.ui.tema import DARK, LIGHT, ThemeManager, ThemeMode
from printgest.ui.tema import manager as module
from printgest.ui.tema.selector import ThemeSelector
from PySide6.QtCore import QSettings
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])


def ratio(a: str, b: str) -> float:
    def lum(h):
        c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("t", [LIGHT, DARK], ids=["claro", "escuro"])
def test_contraste(t):
    texto = [
        (fg, bg)
        for fg in ("text", "text_muted")
        for bg in ("bg", "surface", "surface_alt")
    ]
    texto += [("on_primary", "primary"), ("on_primary", "primary_hover")]
    texto += [(f"{s}_fg", f"{s}_bg") for s in ("danger", "warning", "success")]
    # Tokens legados do QSS portado também são texto sobre superfícies.
    texto += [
        (fg, bg)
        for fg in ("texto", "texto_muted")
        for bg in ("canvas", "surface", "surface_muted")
    ]
    for fg, bg in texto:
        assert ratio(t[fg], t[bg]) >= 4.5, (fg, bg, ratio(t[fg], t[bg]))
    for fg in ("control_border", "focus"):
        for bg in ("bg", "surface"):
            assert ratio(t[fg], t[bg]) >= 3, (fg, bg, ratio(t[fg], t[bg]))


def _settings(tmp_path):
    return QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)


def test_padrao_automatico_segue_o_sistema(tmp_path, monkeypatch):
    system = {"value": "light"}
    monkeypatch.setattr(module, "detect_system_scheme", lambda: system["value"])
    m = ThemeManager(app, _settings(tmp_path))
    assert (m.mode, m.effective) == (ThemeMode.SYSTEM, "light")

    system["value"] = "dark"  # usuário muda o Windows com o app aberto
    QGuiApplication.styleHints().colorSchemeChanged.emit(
        QGuiApplication.styleHints().colorScheme()
    )
    app.processEvents()
    assert m.effective == "dark"


def test_escolha_manual_ignora_sistema_e_persiste(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "detect_system_scheme", lambda: "dark")
    m = ThemeManager(app, _settings(tmp_path))
    ThemeSelector(m).setCurrentIndex(1)  # Claro
    app.processEvents()
    assert m.effective == "light"
    assert ThemeManager(app, _settings(tmp_path)).mode is ThemeMode.LIGHT


def test_valor_invalido_volta_para_automatico(tmp_path):
    s = _settings(tmp_path)
    s.setValue(module.SETTINGS_KEY, "roxo")
    assert ThemeManager(app, s).mode is ThemeMode.SYSTEM


def test_temporary_light_forca_claro_sem_persistir(tmp_path, monkeypatch):
    """RF-UI-07: impressão/PDF em claro temporário, modo salvo intacto."""
    monkeypatch.setattr(module, "detect_system_scheme", lambda: "dark")
    m = ThemeManager(app, _settings(tmp_path))
    assert m.effective == "dark"
    with m.temporary_light():
        assert m.effective == "light"
        assert m.mode is ThemeMode.SYSTEM
    assert m.effective == "dark"
    assert m.mode is ThemeMode.SYSTEM


def test_itemview_tem_fundo_e_texto_do_tema(tmp_path, monkeypatch):
    """Regressão do screenshot 0.6.21: lista em escuro era preto-sobre-preto."""
    monkeypatch.setattr(module, "detect_system_scheme", lambda: "dark")
    m = ThemeManager(app, _settings(tmp_path))
    m.set_mode(ThemeMode.DARK)
    folha = app.styleSheet()
    assert "QListWidget::item" in folha
    assert DARK["surface"] in folha  # fundo da lista = surface, não canvas


def test_cor_tema_usa_manager_quando_presente(tmp_path, monkeypatch):
    from printgest.ui.tela_principal import _COR_ATRASO, _cor_tema

    monkeypatch.setattr(module, "detect_system_scheme", lambda: "dark")
    m = ThemeManager(app, _settings(tmp_path))
    app.setProperty("themeManager", m)
    try:
        assert _cor_tema("erro", _COR_ATRASO).name() == DARK["erro"].lower()
    finally:
        app.setProperty("themeManager", None)


def test_tokens_legados_presentes_nos_dois_temas():
    """O QSS portado referencia os tokens legados: faltar um quebra o tema."""
    for token in (
        "canvas",
        "surface",
        "surface_muted",
        "borda",
        "borda_forte",
        "texto",
        "texto_muted",
        "primary",
        "primary_hover",
        "primary_active",
        "primary_container",
        "on_primary",
        "sucesso",
        "sucesso_container",
        "atencao",
        "atencao_hover",
        "atencao_container",
        "atencao_borda",
        "erro",
        "erro_container",
        "erro_borda",
        "focus",
        "acao",
        "borda_campo",
    ):
        assert token in LIGHT, token
        assert token in DARK, token
