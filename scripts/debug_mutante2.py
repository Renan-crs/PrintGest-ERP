#!/usr/bin/env python
"""Debug: testar um mutante específico."""

import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_FLAGS = ["-m", "pytest", "-q", "-p", "no:warnings", "--tb=long"]
_PY_BACKEND = RAIZ / "backend" / ".venv" / "Scripts" / "python.exe"
import shutil
if not _PY_BACKEND.exists():
    _PY_BACKEND = Path(shutil.which("python") or "python")

# Teste específico
teste = "tests/test_cnpj.py::TestClassificar::test_heuristica_da_ordem"

archivo = RAIZ / "shared/cnpj.py"
backup = archivo.read_text()

# Mutação 1
antigo = 'return Classificacao(\n        MATRIZ if ordem == "0001" else FILIAL,\n        FONTE_INFERIDO,\n    )'
novo = 'return Classificacao(FILIAL, FONTE_INFERIDO)'

if antigo in backup:
    archivo.write_text(backup.replace(antigo, novo, 1))
    try:
        result = subprocess.run(
            [str(_PY_BACKEND)] + _FLAGS + [teste],
            cwd=RAIZ / "backend",
            capture_output=True,
            text=True,
        )
        print("STDOUT:", result.stdout[-3000:] if len(result.stdout) > 3000 else result.stdout)
        print("STDERR:", result.stderr[-500:] if len(result.stderr) > 500 else result.stderr)
    finally:
        archivo.write_text(backup)
else:
    print("trecho não encontrado")
    print("Procurando por: ", repr(antigo))
    # Procurar proximidade
    for i, line in enumerate(backup.split('\n')):
        if 'MATRIZ if ordem' in line:
            print(f"Linha {i}: {line}")