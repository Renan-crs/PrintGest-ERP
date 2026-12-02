"""Acesso ao utilitário central de CNPJ (`shared/cnpj.py`).

Adaptador fino: a regra fica em UM único módulo, compartilhado com o desktop.
Em execução congelada (PyInstaller) o pacote `shared` vem do PYZ; em dev o
diretório raiz do repositório entra no `sys.path` abaixo.
"""

from __future__ import annotations

import sys
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[3]
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

from shared.cnpj import (
    FILIAL,
    FONTE_INFERIDO,
    FONTE_RECEITA,
    MATRIZ,
    Classificacao,
    Partes,
    classificar,
    formatar,
    formato_valido,
    mesma_empresa,
    normalizar,
    partes,
    validar,
)


def classificar_estabelecimento(valor: object) -> Classificacao:
    """Classificação com o dado cadastral configurado, quando disponível.

    Ponto de extensão único do backend: hoje vem de
    `PRINTGEST_EMPRESA_IDENTIFICADOR_ESTABELECIMENTO` (1/2); sem ele, a
    heurística da ordem 0001 marca a fonte como "inferido".
    """
    from app.core.config import settings

    return classificar(
        valor,
        dado_cadastral=getattr(
            settings, "empresa_identificador_estabelecimento", None
        ),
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
