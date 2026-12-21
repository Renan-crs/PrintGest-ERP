#!/usr/bin/env python
"""Rodar testes do desktop."""

import subprocess
from pathlib import Path

desktop_venv = Path(r"C:\Compart\Projetos\Printgest\desktop\.venv\Scripts\python.exe")
desktop_dir = Path(r"C:\Compart\Projetos\Printgest\desktop")

if not desktop_venv.exists():
    print(f"Python não encontrado em {desktop_venv}")
    exit(1)

result = subprocess.run(
    [str(desktop_venv), "-m", "pytest", "-q", "--tb=no"],
    cwd=desktop_dir,
    capture_output=True,
    text=True,
)

# Mostrar as últimas linhas do resumo
lines = result.stdout.split('\n') + result.stderr.split('\n')
for line in lines[-20:]:
    if line.strip():
        print(line)