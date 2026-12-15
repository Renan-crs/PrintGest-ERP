# -*- mode: python ; coding: utf-8 -*-
# Especificação PyInstaller do desktop (PySide6) -> PrintGest.exe
#
# Build via scripts/empacotar.ps1 (invoca este spec a partir de installer/).
# onedir: o Qt carrega plugins (plataformas, estilos, imagens) do disco.
# `datas` embarca os ícones SVG do tema — theme.py resolve os caminhos a
# partir de __file__, que no exe aponta para dentro do bundle.
# console=False: aplicação de janela; o log do daemon fica em
# {app}\PrintGestAPI\logs\printgest-api.log.
#
# IMPORTANTE (v0.4.0): não listar hiddenimports à mão. A lista manual já
# ficou desatualizada e gerou `NameError: name 'estado_primario' is not
# defined` no executável instalado (o código empacotado era de um build
# antigo). Agora coletamos TODOS os submódulos de `printgest`
# automaticamente, então qualquer módulo novo entra no bundle sem edição.

import os
import sys

RAIZ = os.path.abspath(os.path.join(SPECPATH, ".."))
DESKTOP = os.path.join(RAIZ, "desktop")
ICONE = os.path.join(DESKTOP, "printgest", "ui", "assets", "printgest.ico")
# Instaladores por papel (0.6.28): o empacotar compila o desktop duas vezes —
# icone do SERVIDOR (padrao) e icone da ESTACAO — via PRINTGEST_ICONE_DESKTOP.
_ICONE_ENV = os.environ.get("PRINTGEST_ICONE_DESKTOP", "").strip()
if _ICONE_ENV:
    ICONE = _ICONE_ENV

# collect_submodules precisa do pacote importável neste ponto do spec.
if DESKTOP not in sys.path:
    sys.path.insert(0, DESKTOP)

from PyInstaller.utils.hooks import collect_submodules

# Todos os submódulos entram automaticamente, inclusive
# `printgest.ui.widgets_atualizacao` (banner de atualização).
# `shared/cnpj.py` é a regra única de CNPJ, usada também pelo desktop.
hiddenimports = collect_submodules("printgest") + ["shared", "shared.cnpj"]

a = Analysis(
    [os.path.join(DESKTOP, "main.py")],
    pathex=[DESKTOP, RAIZ],
    binaries=[],
    datas=[
        (
            os.path.join(DESKTOP, "printgest", "ui", "assets"),
            os.path.join("printgest", "ui", "assets"),
        ),
        # Tema Claro/Escuro/Automático: o manager lê o QSS ao lado do módulo.
        (
            os.path.join(DESKTOP, "printgest", "ui", "tema", "base.qss"),
            os.path.join("printgest", "ui", "tema"),
        ),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PrintGest",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICONE,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PrintGest",
)
