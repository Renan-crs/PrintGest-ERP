"""Acesso ao utilitário central de CNPJ (`shared/cnpj.py`).

Adaptador fino — a regra de estabelecimento NÃO é reimplementada no desktop.
Em execução congelada (PyInstaller) o pacote `shared` vem do PYZ; em dev o
diretório raiz do repositório entra no `sys.path` abaixo.
"""

from __future__ import annotations

import sys
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[3]
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

from shared.cnpj import (  # noqa: E402
    FILIAL,
    FONTE_INFERIDO,
    FONTE_RECEITA,
    MATRIZ,
    Classificacao,
    Partes,
    classificar,
    classificar_estabelecimento,
    formatar,
    formato_valido,
    mesma_empresa,
    normalizar,
    partes,
    validar,
)

__all__ = [
    "FILIAL",
    "FONTE_INFERIDO",
    "FONTE_RECEITA",
    "MATRIZ",
    "Classificacao",
    "Partes",
    "classificar",
    "classificar_estabelecimento",
    "formatar",
    "formato_valido",
    "mesma_empresa",
    "normalizar",
    "partes",
    "validar",
]
