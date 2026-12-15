"""Gera os `.ico` dos ícones vetoriais oficiais.

O Windows precisa de um .ico para o executável (PyInstaller `icon=`) e para o
instalador (Inno `SetupIconFile`). Este script rasteriza os SVGs nos tamanhos
padrão usando o próprio Qt (mesma renderização do app) e empacota com Pillow
(ferramenta de build; não vira dependência de runtime).

Pares fonte → destino (ver docs/guia_integracao_marca.md):
- `printgest-icone.svg` → `printgest.ico` (servidor: setup, janela, exe);
- `printgest-estacao-icone.svg` → `printgest-estacao.ico` (só o exe/janela
  da ESTAÇÃO, via PRINTGEST_ICONE_DESKTOP no build por papel).

Uso:
    desktop\\.venv\\Scripts\\python.exe desktop\\tools\\gerar_ico.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "printgest" / "ui" / "assets"
PARES = [
    (ASSETS / "printgest-icone.svg", ASSETS / "printgest.ico"),
    (ASSETS / "printgest-estacao-icone.svg", ASSETS / "printgest-estacao.ico"),
]
TAMANHOS = [16, 24, 32, 48, 64, 128, 256]


def main() -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PIL import Image
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    QApplication(sys.argv[:1])
    for svg, ico in PARES:
        icone = QIcon(str(svg))
        if icone.isNull():
            raise SystemExit(f"ícone não carregou: {svg}")

        imagens: list = []
        for tamanho in TAMANHOS:
            pm = icone.pixmap(QSize(tamanho, tamanho))
            img = Image.frombytes(
                "RGBA",
                (pm.width(), pm.height()),
                pm.toImage()
                .convertToFormat(pm.toImage().Format.Format_RGBA8888)
                .constBits()
                .tobytes(),
            )
            # Qt entrega BGRA na memória em little-endian; RGBA8888 já é ordem certa
            imagens.append((img, tamanho))
            print(f"rasterizado {tamanho}px ({svg.name})")

        # O ICO usa a maior como base; Pillow gera as demais do mesmo buffer.
        base = max(imagens, key=lambda par: par[1])[0]
        base.save(
            ico,
            format="ICO",
            sizes=[(t, t) for _, t in imagens],
        )
        print(f"OK: {ico} ({ico.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
