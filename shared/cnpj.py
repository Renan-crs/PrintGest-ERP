"""CNPJ — regra única de normalização, validação e classificação de estabelecimento.

Fonte normativa: Receita Federal do Brasil. O CNPJ tem 14 posições:

    raiz (1-8) | ordem do estabelecimento (9-12) | DV1 (13) | DV2 (14)

- Ordem ``0001`` = MATRIZ; ``0002``, ``0003``… = FILIAIS.
- Desde julho/2026 as 12 primeiras posições aceitam ``0-9`` e ``A-Z`` (CNPJ
  alfanumérico); os DVs continuam numéricos. CNPJs numéricos antigos seguem
  válidos e iguais.
- **A ordem 0001 é heurística, não verdade absoluta**: no modelo alfanumérico
  uma filial pode ser a matriz com ordem diferente. A fonte de verdade é o
  dado cadastral da Receita (``Identificador Matriz/Filial``: 1=matriz, 2=filial;
  o Comprovante de Inscrição e Situação Cadastral mostra MATRIZ/FILIAL).

Este módulo é o ÚNICO lugar com essa regra. Os dois executáveis o importam
via adaptadores finos (`app.core.cnpj` e `printgest.core.cnpj`).

IMPORTANTE — dois conceitos independentes, nunca derivados um do outro:

1. **Tipo de estabelecimento** (Receita): MATRIZ ou FILIAL — função `classificar`.
2. **Papel da instalação** (PrintGest/RedGest): o servidor que guarda os mestres
   (MATRIZ) ou o que os recebe (FILIAL) — campo `filial.papel`, editável.

Uma instalação com papel FILIAL pode usar o CNPJ de uma matriz e vice-versa.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

MATRIZ = "MATRIZ"
FILIAL = "FILIAL"
FONTE_RECEITA = "receita"
FONTE_INFERIDO = "inferido"

# 12 posições alfanuméricas + 2 dígitos verificadores.
_CNPJ_RE = re.compile(r"^[0-9A-Z]{12}[0-9]{2}$")
_NAO_CNPJ_RE = re.compile(r"[^0-9A-Z]")

# Pesos do módulo 11 (Serpro): DV1 sobre 12 posições; DV2 sobre 12 + DV1.
_PESOS_DV1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_PESOS_DV2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


@dataclass(frozen=True)
class Partes:
    raiz: str
    ordem: str
    dv: str


@dataclass(frozen=True)
class Classificacao:
    """Resultado de `classificar` — sempre traz a fonte para auditoria."""

    tipo: str
    fonte: str


def somente_caracteres(valor: Any) -> str:
    """Maiúsculas e sem máscara/espaços — SEM completar zeros à esquerda.

    Usado na digitação/máscara: um campo parcialmente preenchido (``"1"``)
    não pode virar ``"00000000000001"``.
    """
    return re.sub(
        _NAO_CNPJ_RE, "", str(valor if valor is not None else "").strip().upper()
    )


def normalizar(valor: Any) -> str:
    """Caracteres válidos e recuperação dos zeros perdidos por int/float.

    Nunca remove letras: o CNPJ alfanumérico (12.ABC.345/01DE-35) é válido.
    """
    texto = somente_caracteres(valor)
    # Campo numérico (int/float/JSON number) perde os zeros à esquerda. O caso
    # documentado é o de 12 dígitos (até 2 zeros na raiz): completa para 14.
    # Entradas menores ("123") continuam inválidas — NÃO são CNPJ aceitável.
    if texto.isdigit() and len(texto) == 12:
        texto = texto.zfill(14)
    return texto


def formato_valido(valor: Any) -> bool:
    """Só o formato (14 posições), sem conferir os dígitos verificadores."""
    return bool(_CNPJ_RE.match(normalizar(valor)))


def _dv(base: str, pesos: tuple[int, ...]) -> int:
    # ASCII - 48: '0'-'9' -> 0-9; 'A'=17, ..., 'Z'=42.
    soma = sum((ord(c) - 48) * peso for c, peso in zip(base, pesos))
    resto = soma % 11
    return 0 if resto < 2 else 11 - resto


def validar(valor: Any) -> bool:
    """Confere formato e os dois dígitos verificadores (módulo 11)."""
    cnpj = normalizar(valor)
    if not _CNPJ_RE.match(cnpj):
        return False
    d1 = _dv(cnpj[:12], _PESOS_DV1)
    d2 = _dv(cnpj[:12] + str(d1), _PESOS_DV2)
    return cnpj[12:] == f"{d1}{d2}"


def partes(valor: Any) -> Partes:
    """Fatia o CNPJ **normalizado** (nunca a string mascarada)."""
    cnpj = normalizar(valor)
    return Partes(raiz=cnpj[:8], ordem=cnpj[8:12], dv=cnpj[12:14])


def classificar(valor: Any, dado_cadastral: Any = None) -> Classificacao:
    """Tipo de estabelecimento e a fonte da decisão.

    `dado_cadastral` é o PONTO DE EXTENSÃO para o dado da Receita: aceita
    ``1``/``MATRIZ`` e ``2``/``FILIAL``. Quando informado, prevalece sobre a
    heurística e a fonte passa a ser ``"receita"``. Sem ele, usa-se a ordem
    ``0001`` e a fonte é registrada como ``"inferido"``.
    """
    if dado_cadastral is not None:
        dado = str(dado_cadastral).strip().upper()
        if dado in {"1", MATRIZ}:
            return Classificacao(MATRIZ, FONTE_RECEITA)
        if dado in {"2", FILIAL}:
            return Classificacao(FILIAL, FONTE_RECEITA)
    ordem = partes(valor).ordem
    return Classificacao(
        MATRIZ if ordem == "0001" else FILIAL,
        FONTE_INFERIDO,
    )


def classificar_estabelecimento(valor: Any, dado_cadastral: Any = None) -> Classificacao:
    """Alias para `classificar` — nome mais explícito para o backend."""
    return classificar(valor, dado_cadastral)


def mesma_empresa(a: Any, b: Any) -> bool:
    """Compara SOMENTE a raiz (8 primeiras posições normalizadas)."""
    raiz_a, raiz_b = partes(a).raiz, partes(b).raiz
    return bool(raiz_a) and raiz_a == raiz_b


def formatar(valor: Any) -> str:
    """Máscara ``00.000.000/0000-00`` para exibição/entrada (aceita letras)."""
    bruto = somente_caracteres(valor)[:14]
    if len(bruto) <= 2:
        return bruto
    if len(bruto) <= 5:
        return f"{bruto[:2]}.{bruto[2:]}"
    if len(bruto) <= 8:
        return f"{bruto[:2]}.{bruto[2:5]}.{bruto[5:]}"
    if len(bruto) <= 12:
        return f"{bruto[:2]}.{bruto[2:5]}.{bruto[5:8]}/{bruto[8:]}"
    return f"{bruto[:2]}.{bruto[2:5]}.{bruto[5:8]}/{bruto[8:12]}-{bruto[12:]}"
