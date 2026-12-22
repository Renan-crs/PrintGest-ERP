#!/usr/bin/env python
"""Testes de mutabilidade apenas para o módulo CNPJ."""

import subprocess
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_FLAGS = ["-m", "pytest", "-q", "-p", "no:warnings", "--tb=no"]
_PY_BACKEND = RAIZ / "backend" / ".venv" / "Scripts" / "python.exe"
# fallback: python do sistema quando venv incompleto
import shutil
if not _PY_BACKEND.exists():
    _PY_BACKEND = Path(shutil.which("python") or "python")


def pytest_cmd(test: str) -> list[str]:
    return [str(_PY_BACKEND)] + _FLAGS + [test]


MUTANTES = [
    (
        "classificacao_ignora_ordem_0001",
        "shared/cnpj.py",
        'return Classificacao(\n        MATRIZ if ordem == "0001" else FILIAL,\n        FONTE_INFERIDO,\n    )',
        'return Classificacao(FILIAL, FONTE_INFERIDO)',
        "tests/test_cnpj.py::TestClassificar.test_heuristica_da_ordem",
    ),
    (
        "classificacao_ignora_dado_cadastral_receita",
        "shared/cnpj.py",
        'if dado_cadastral is not None:\n        dado = str(dado_cadastral).strip().upper()\n        if dado in {"1", MATRIZ}:\n            return Classificacao(MATRIZ, FONTE_RECEITA)\n        if dado in {"2", FILIAL}:\n            return Classificacao(FILIAL, FONTE_RECEITA)',
        'if False:\n        return Classificacao(MATRIZ, FONTE_RECEITA)',
        "tests/test_cnpj.py::TestClassificar.test_dado_cadastral_da_receita_prevalece",
    ),
    (
        "validacao_ignora_dv_cnpj",
        "shared/cnpj.py",
        'return cnpj[12:] == f"{d1}{d2}"\n',
        "return True\n",
        "tests/test_cnpj.py::TestValidar.test_dv_errado",
    ),
    (
        "mesma_empresa_ignora_raiz",
        "shared/cnpj.py",
        "raiz_a, raiz_b = partes(a).raiz, partes(b).raiz\n    return bool(raiz_a) and raiz_a == raiz_b",
        "raiz_a, raiz_b = partes(a).raiz, partes(b).raiz\n    return True",
        "tests/test_cnpj.py::TestMesmaEmpresa.test_raizes_diferentes",
    ),
]


def main() -> int:
    mortos = 0
    sobreviventes = []

    for nome, archivo, antigo, novo, teste in MUTANTES:
        print(f"[{nome}] ", end="")
        caminho = RAIZ / archivo
        backup = caminho.read_text()
        if antigo not in backup:
            print("MUTAÇÃO NÃO APLICADA (trecho não encontrado)")
            sobreviventes.append(nome)
            continue
        caminho.write_text(backup.replace(antigo, novo, 1))
        try:
            result = subprocess.run(
                pytest_cmd(teste),
                cwd=RAIZ / "backend",
                capture_output=True,
                text=True,
            )
            # returncode != 0: teste falhou, ou seja, DETECTOU a mutação -> mutante MORTO
            # returncode == 0: teste passou, mutação NÃO detectada -> mutante SOBREVIVENTE
            if result.returncode != 0:
                print("MORTO")
                mortos += 1
            else:
                print("SOBREVIVENTE")
                sobreviventes.append(nome)
        finally:
            caminho.write_text(backup)

    print(f"\nResultado: {mortos} mortos, {len(sobreviventes)} sobreviventes")
    return 1 if sobreviventes else 0


if __name__ == "__main__":
    raise SystemExit(main())