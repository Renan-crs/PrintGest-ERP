#!/usr/bin/env python
"""Rodar testes de atualizacao."""

import subprocess
from pathlib import Path

desktop_venv = Path(r"C:\Compart\Projetos\Printgest\desktop\.venv\Scripts\python.exe")
desktop_dir = Path(r"C:\Compart\Projetos\Printgest\desktop")

if not desktop_venv.exists():
    print(f"Python nao encontrado em {desktop_venv}")
    exit(1)

result = subprocess.run(
    [str(desktop_venv), "-m", "pytest", "tests/test_atualizacao.py", "-q", "-p", "no:warnings", "--tb=short"],
    cwd=desktop_dir,
    capture_output=True,
    text=True,
)

# Mostrar as ultimas linhas do resumo
lines = result.stdout.split('\n') + result.stderr.split('\n')
for line in lines[-30:]:
    if line.strip():
        print(line)