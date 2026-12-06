"""Versionamento semântico do PrintGest (SemVer 2.0.0).

Referência: https://semver.org/lang/pt-BR/

Este módulo é a **única** implementação da regra de versão do produto — o
desktop, o backend, o instalador e o script de validação usam exatamente a
mesma lógica (é o mesmo padrão de `shared/cnpj.py`).

A **fonte canônica** da versão do app é `desktop/printgest/__init__.py`
(`__version__`). As demais cópias — `backend/app/core/config.py`,
`installer/PrintGest.iss` e o `CHANGELOG.md` — precisam concordar com ela, e
`scripts/validar_versao.py` confere isso a cada push.

Regra de tag (a que encerrou a colisão de tags do histórico):

    tag do GitHub = "v" + versão do app    (0.6.0 -> v0.6.0)

Nunca mais `tag != versão`: foi exatamente essa divergência (app 0.5.57
publicado como tag `v0.5.60`) que deixou o histórico inconsistente.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Regex oficial do SemVer 2.0.0 (semver.org).
#:
#: Regras que ela garante: `MAIOR.MENOR.CORRECAO` sem zeros à esquerda,
#: identificadores de pré-release separados por ponto e sem identificadores
#: vazios, e metadados de build opcionais.
REGEX_SEMVER = re.compile(
    r"^(?P<maior>0|[1-9]\d*)"
    r"\.(?P<menor>0|[1-9]\d*)"
    r"\.(?P<correcao>0|[1-9]\d*)"
    r"(?:-(?P<pre>(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+(?P<build>[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)

#: Os três tipos de incremento previstos pelo SemVer.
MAIOR = "major"
MENOR = "minor"
CORRECAO = "patch"
TIPOS_DE_MUDANCA = (MAIOR, MENOR, CORRECAO)

#: Prefixo obrigatório da tag do GitHub.
PREFIXO_TAG = "v"


@dataclass(frozen=True)
class Versao:
    """Uma versão SemVer decomposta."""

    maior: int
    menor: int
    correcao: int
    pre: str | None = None
    build: str | None = None

    @property
    def texto(self) -> str:
        """A versão no formato canônico (`0.6.0`, `1.0.0-rc.1`)."""
        base = f"{self.maior}.{self.menor}.{self.correcao}"
        if self.pre:
            base += f"-{self.pre}"
        if self.build:
            base += f"+{self.build}"
        return base

    @property
    def estavel(self) -> bool:
        """True quando não é pré-release (a pré-release nunca vai a produção)."""
        return self.pre is None

    @property
    def pre_1_0(self) -> bool:
        """True enquanto a API pública ainda pode quebrar (`0.x.y`)."""
        return self.maior == 0

    def __str__(self) -> str:
        return self.texto


def valida(texto: object) -> Versao | None:
    """Decompõe `texto` se for SemVer válido; `None` caso contrário."""
    if not isinstance(texto, str):
        return None
    achado = REGEX_SEMVER.match(texto.strip())
    if achado is None:
        return None
    return Versao(
        maior=int(achado.group("maior")),
        menor=int(achado.group("menor")),
        correcao=int(achado.group("correcao")),
        pre=achado.group("pre"),
        build=achado.group("build"),
    )


def eh_valida(texto: object) -> bool:
    """True quando `texto` é uma versão SemVer válida."""
    return valida(texto) is not None


def tag_de(versao: str) -> str:
    """A tag do GitHub de uma versão: `0.6.0` -> `v0.6.0`."""
    return f"{PREFIXO_TAG}{versao.strip().lstrip(PREFIXO_TAG)}"


def versao_da_tag(tag: str) -> str | None:
    """A versão de uma tag: `v0.6.0` -> `0.6.0`; `None` se não for uma tag
    de versão válida."""
    limpo = tag.strip()
    if not limpo.startswith(PREFIXO_TAG):
        return None
    versao = limpo[len(PREFIXO_TAG) :]
    return versao if eh_valida(versao) else None


def comparar(primeira: str, segunda: str) -> int:
    """Compara duas versões: -1, 0 ou 1 (como `sorted`).

    Segue a precedência do SemVer: major > minor > patch > pré-release.
    Uma pré-release é **menor** que a versão estável correspondente.
    """
    a = valida(primeira)
    b = valida(segunda)
    if a is None or b is None:
        raise ValueError(f"versão inválida: {primeira!r} ou {segunda!r}")
    for campo in ("maior", "menor", "correcao"):
        va, vb = getattr(a, campo), getattr(b, campo)
        if va != vb:
            return -1 if va < vb else 1
    if a.pre == b.pre:
        return 0
    # Sem pré-release > com pré-release.
    if a.pre is None:
        return 1
    if b.pre is None:
        return -1
    return _comparar_pre(a.pre, b.pre)


def _comparar_pre(pre_a: str, pre_b: str) -> int:
    """Precedência de pré-release: identificadores numéricos contam numericamente
    e são menores que os alfanuméricos."""
    for parte_a, parte_b in zip(pre_a.split("."), pre_b.split("."), strict=False):
        if parte_a == parte_b:
            continue
        num_a, num_b = parte_a.isdigit(), parte_b.isdigit()
        if num_a and num_b:
            return -1 if int(parte_a) < int(parte_b) else 1
        if num_a != num_b:
            return -1 if num_a else 1
        return -1 if parte_a < parte_b else 1
    # Um prefixo comum: o que tem MAIS identificadores é maior.
    return -1 if len(pre_a.split(".")) < len(pre_b.split(".")) else 1


def proxima_versao(atual: str, tipo: str) -> str:
    """A próxima versão de `atual` conforme o tipo de mudança.

    - `major`: `0.6.0` -> `1.0.0` — quebra de contrato (API/instalador).
    - `minor`: `0.6.0` -> `0.7.0` — funcionalidade nova.
    - `patch`: `0.6.0` -> `0.6.1` — correção sem funcionalidade nova.
    """
    versao = valida(atual)
    if versao is None:
        raise ValueError(f"versão inválida: {atual!r}")
    if tipo == MAIOR:
        return f"{versao.maior + 1}.0.0"
    if tipo == MENOR:
        return f"{versao.maior}.{versao.menor + 1}.0"
    if tipo == CORRECAO:
        return f"{versao.maior}.{versao.menor}.{versao.correcao + 1}"
    raise ValueError(f"tipo de mudança inválido: {tipo!r}")


def tipo_de_mudanca(anterior: str, nova: str) -> str:
    """Classifica a diferença entre duas versões: `major`, `minor` ou `patch`."""
    a = valida(anterior)
    b = valida(nova)
    if a is None or b is None:
        raise ValueError(f"versão inválida: {anterior!r} ou {nova!r}")
    if b.maior != a.maior:
        return MAIOR
    if b.menor != a.menor:
        return MENOR
    if b.correcao != a.correcao:
        return CORRECAO
    return CORRECAO


__all__ = [
    "CORRECAO",
    "MAIOR",
    "MENOR",
    "PREFIXO_TAG",
    "REGEX_SEMVER",
    "TIPOS_DE_MUDANCA",
    "Versao",
    "comparar",
    "eh_valida",
    "proxima_versao",
    "tag_de",
    "tipo_de_mudanca",
    "valida",
    "versao_da_tag",
]
