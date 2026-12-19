"""Valida a versão do PrintGest em todas as fontes + a tag do Git.

Versão (SemVer 2.0.0 — https://semver.org/lang/pt-BR/) precisa ser **igual**
em todos estes lugares:

    1. desktop/printgest/__init__.py   -> `__version__ = "X"`   (canônica)
    2. backend/app/core/config.py      -> `version: str = "X"`
    3. installer/PrintGest.iss         -> `#define VersaoApp "X"`
    4. CHANGELOG.md                    -> seção `## [X]`
    5. tag do GitHub                   -> `vX`  (exatamente `v` + versão)

Uso:

    python scripts/validar_versao.py                # arquivos + changelog
    python scripts/validar_versao.py --exigir-tag   # exige a tag vX no Git
    python scripts/validar_versao.py --tag v0.6.0   # confere uma tag específica
    python scripts/validar_versao.py --exigir-head  # a tag tem de apontar para o HEAD
    python scripts/validar_versao.py --bump minor   # imprime a próxima versão

 Sai com código 1 quando há qualquer inconsistência — é o que a CI consome.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

# O relatório sai em português: em console Windows (cp1252) o "ç" viraria
# erro de codificação. `errors="replace"` evita o crash — o texto continua
# legível em UTF-8 (CI e terminals modernos).
for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

from shared.versao import (
    eh_valida,
    proxima_versao,
    tag_de,
    valida,
    versao_da_tag,
)

# --------------------------------------------------------------------------
# Onde a versão mora (e como cada arquivo a declara)
# --------------------------------------------------------------------------

ARQUIVO_CANONICO = Path("desktop/printgest/__init__.py")
ARQUIVO_BACKEND = Path("backend/app/core/config.py")
ARQUIVO_INSTALADOR = Path("installer/PrintGest.iss")
ARQUIVO_CHANGELOG = Path("CHANGELOG.md")

_RE_DESKTOP = re.compile(r'^__version__\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
_RE_BACKEND = re.compile(
    r'^\s*version\s*:\s*str\s*=\s*["\']([^"\']+)["\']', re.MULTILINE
)
_RE_INSTALADOR = re.compile(r'^\s*#define\s+VersaoApp\s+"([^"]+)"', re.MULTILINE)
_RE_CHANGELOG = re.compile(r"^##\s+\[([^\]]+)\]", re.MULTILINE)


@dataclass
class Resultado:
    """Uma checagem: passou ou falhou (com o motivo)."""

    titulo: str
    ok: bool
    detalhe: str = ""

    @property
    def marca(self) -> str:
        return "[ok]  " if self.ok else "[FALHA]"


# --------------------------------------------------------------------------
# Leitura das versões
# --------------------------------------------------------------------------


def _ler(arquivo: Path) -> str:
    return arquivo.read_text(encoding="utf-8")


def versao_canonica(raiz: Path = RAIZ) -> str | None:
    """A versão em `desktop/printgest/__init__.py` (fonte da verdade)."""
    achado = _RE_DESKTOP.search(_ler(raiz / ARQUIVO_CANONICO))
    return achado.group(1) if achado else None


def versao_backend(raiz: Path = RAIZ) -> str | None:
    achado = _RE_BACKEND.search(_ler(raiz / ARQUIVO_BACKEND))
    return achado.group(1) if achado else None


def versao_instalador(raiz: Path = RAIZ) -> str | None:
    achado = _RE_INSTALADOR.search(_ler(raiz / ARQUIVO_INSTALADOR))
    return achado.group(1) if achado else None


def versoes_changelog(raiz: Path = RAIZ) -> list[str]:
    """Todas as versões citadas como seção `## [X]` no CHANGELOG."""
    return _RE_CHANGELOG.findall(_ler(raiz / ARQUIVO_CHANGELOG))


# --------------------------------------------------------------------------
# Git (opcional — o script funciona sem Git, só perde a checagem de tag)
# --------------------------------------------------------------------------


def _git(raiz: Path, *args: str) -> str | None:
    try:
        resultado = subprocess.run(
            ["git", *args],
            cwd=raiz,
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if resultado.returncode != 0:
        return None
    return resultado.stdout.strip()


def tags_do_git(raiz: Path = RAIZ) -> list[str] | None:
    """Todas as tags do repositório (`None` se o Git não estiver disponível)."""
    saida = _git(raiz, "tag", "--list")
    if saida is None:
        return None
    return [linha.strip() for linha in saida.splitlines() if linha.strip()]


def commit_da_tag(tag: str, raiz: Path = RAIZ) -> str | None:
    """O commit de uma tag (`None` se a tag não existir)."""
    saida = _git(raiz, "rev-list", "-n", "1", tag)
    return saida or None


def commit_atual(raiz: Path = RAIZ) -> str | None:
    return _git(raiz, "rev-parse", "HEAD") or None


# --------------------------------------------------------------------------
# As checagens
# --------------------------------------------------------------------------


def checar_arquivos(raiz: Path = RAIZ) -> list[Resultado]:
    """Confere se as 4 fontes de versão concordam entre si e com o SemVer."""
    resultados: list[Resultado] = []

    canonica = versao_canonica(raiz)
    if canonica is None:
        return [
            Resultado(
                f"versão canônica ({ARQUIVO_CANONICO.as_posix()})",
                False,
                'não encontrei `__version__ = "..."`',
            )
        ]

    resultados.append(
        Resultado(
            f"versão canônica ({ARQUIVO_CANONICO.as_posix()})",
            eh_valida(canonica),
            canonica if eh_valida(canonica) else f"'{canonica}' não é SemVer válido",
        )
    )

    for rotulo, arquivo, obtida in (
        ("backend", ARQUIVO_BACKEND, versao_backend(raiz)),
        ("instalador", ARQUIVO_INSTALADOR, versao_instalador(raiz)),
    ):
        if obtida is None:
            resultados.append(
                Resultado(
                    f"versão do {rotulo} ({arquivo.as_posix()})",
                    False,
                    "não encontrada",
                )
            )
        elif obtida != canonica:
            resultados.append(
                Resultado(
                    f"versão do {rotulo} ({arquivo.as_posix()})",
                    False,
                    f"'{obtida}' != canônica '{canonica}'",
                )
            )
        else:
            resultados.append(
                Resultado(f"versão do {rotulo} ({arquivo.as_posix()})", True, obtida)
            )

    secoes = versoes_changelog(raiz)
    if canonica in secoes:
        resultados.append(
            Resultado(f"CHANGELOG tem a seção [{canonica}]", True, canonica)
        )
    else:
        resultados.append(
            Resultado(
                "CHANGELOG tem a seção da versão",
                False,
                f"não achei `## [{canonica}]` (seções: {', '.join(secoes[:6])}...)",
            )
        )

    return resultados


def checar_tags(
    raiz: Path = RAIZ,
    exigir_tag: bool = False,
    tag_esperada: str | None = None,
    exigir_head: bool = False,
) -> list[Resultado]:
    """Confere a regra `tag = v<versão>`.

    - A tag da versão atual precisa existir (quando `--exigir-tag`).
    - Nenhuma outra tag pode "representar" a mesma versão com outro nome
      (foi o que aconteceu com `v0.5.58/59/60` para o app `0.5.57`).
    - A tag precisa apontar para o HEAD **só** quando `--exigir-head` (job de
      release). Numa checagem de push normal a tag é antiga por definição:
      depois de publicar a v0.6.0 o `main` continua recebendo commits, e
      exigir que a tag "alcance" o HEAD deixaria o CI vermelho a cada
      commit seguinte.
    """
    resultados: list[Resultado] = []
    canonica = versao_canonica(raiz)
    if canonica is None:
        return [Resultado("tag do GitHub", False, "sem versão canônica")]

    tags = tags_do_git(raiz)
    if tags is None:
        return [
            Resultado(
                "tag do GitHub",
                not exigir_tag,
                "Git indisponível — checagem de tag pulada",
            )
        ]

    esperada = tag_de(canonica)

    def _mesma_versao(tag: str) -> bool:
        """`vX.Y.Z` ou pré-release `vX.Y.Z-<pre>` do mesmo núcleo (SemVer §9)."""
        versao_tag = versao_da_tag(tag)
        return versao_tag is not None and (
            versao_tag == canonica or versao_tag.startswith(f"{canonica}-")
        )

    if tag_esperada:
        if not _mesma_versao(tag_esperada):
            resultados.append(
                Resultado(
                    f"tag informada ({tag_esperada})",
                    False,
                    f"a tag da versão {canonica} deve ser '{esperada}' "
                    f"ou um pré-release '{esperada}-<pre>'",
                )
            )
        else:
            resultados.append(
                Resultado(f"tag informada ({tag_esperada})", True, "confere")
            )

    # A tag do release pode ser a final ou o pré-release dela (ex.:
    # v0.6.35-beta.1) — a versão embutida mantém o núcleo numérico.
    encontrada = esperada if esperada in tags else next(
        (t for t in tags if _mesma_versao(t)), None
    )
    if encontrada is None:
        resultados.append(
            Resultado(
                f"tag '{esperada}' existe",
                not exigir_tag,
                "ainda não criada (normal antes do release)",
            )
        )
        return resultados

    resultados.append(Resultado(f"tag '{esperada}' existe", True, encontrada))

    commit_tag = commit_da_tag(encontrada, raiz)
    commit_head = commit_atual(raiz)
    if commit_tag and commit_head:
        if commit_tag == commit_head:
            resultados.append(
                Resultado(
                    f"tag '{esperada}' aponta para o HEAD", True, commit_tag[:10]
                )
            )
        elif exigir_head:
            resultados.append(
                Resultado(
                    f"tag '{esperada}' aponta para o HEAD",
                    False,
                    f"tag={commit_tag[:10]} HEAD={commit_head[:10]}",
                )
            )
        else:
            # Sem --exigir-head a tag é antiga por definição (o main já
            # andou depois do release). Só se informa onde ela aponta.
            resultados.append(
                Resultado(
                    f"tag '{esperada}' aponta para um commit",
                    True,
                    commit_tag[:10],
                )
            )

    # Nenhuma tag "alternativa" para a mesma versão.
    alternativas = [
        tag for tag in tags if tag != esperada and versao_da_tag(tag) == canonica
    ]
    if alternativas:
        resultados.append(
            Resultado(
                "sem tag duplicada para a mesma versão",
                False,
                f"a versão {canonica} também aparece em: {', '.join(alternativas)}",
            )
        )
    else:
        resultados.append(
            Resultado("sem tag duplicada para a mesma versão", True, "ok")
        )

    return resultados


def checar_bump(raiz: Path = RAIZ) -> list[Resultado]:
    """A versão do app deve ser **igual ou maior** que a da última tag."""
    canonica = versao_canonica(raiz)
    if canonica is None:
        return [Resultado("versão não regrediu", False, "sem versão canônica")]
    tags = tags_do_git(raiz)
    if not tags:
        return [Resultado("versão não regrediu", True, "sem tags no repositório")]
    versoes = [v for v in (versao_da_tag(tag) for tag in tags) if v]
    if not versoes:
        return [Resultado("versão não regrediu", True, "nenhuma tag de versão")]
    from shared.versao import comparar

    maior = max(
        versoes, key=lambda v: (valida(v).maior, valida(v).menor, valida(v).correcao)
    )
    if comparar(canonica, maior) < 0:
        return [
            Resultado(
                "versão não regrediu",
                False,
                f"a canônica é {canonica}, mas já existe a tag {tag_de(maior)}",
            )
        ]
    return [Resultado("versão não regrediu", True, f"{canonica} >= {maior}")]


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Valida o versionamento SemVer do PrintGest.",
    )
    parser.add_argument(
        "--exigir-tag",
        action="store_true",
        help="exige que a tag v<versão> já exista no Git (use no job de release)",
    )
    parser.add_argument(
        "--tag",
        default=None,
        help="confere uma tag específica (deve ser v<versão>)",
    )
    parser.add_argument(
        "--exigir-head",
        action="store_true",
        help=(
            "exige que a tag v<versão> aponte para o HEAD (use no job de "
            "release; num push normal a tag é antiga por definição)"
        ),
    )
    parser.add_argument(
        "--bump",
        choices=("major", "minor", "patch"),
        default=None,
        help="imprime a próxima versão para o tipo de mudança informado",
    )
    parser.add_argument(
        "--raiz",
        default=str(RAIZ),
        help="raiz do repositório (padrão: a pasta do script)",
    )
    args = parser.parse_args(argv)

    raiz = Path(args.raiz).resolve()

    if args.bump:
        canonica = versao_canonica(raiz)
        if canonica is None:
            print("ERRO: não encontrei a versão canônica.", file=sys.stderr)
            return 1
        print(proxima_versao(canonica, args.bump))
        return 0

    resultados = checar_arquivos(raiz)
    resultados += checar_tags(
        raiz,
        exigir_tag=args.exigir_tag,
        tag_esperada=args.tag,
        exigir_head=args.exigir_head,
    )
    resultados += checar_bump(raiz)

    canonica = versao_canonica(raiz)
    titulo = f"PrintGest {canonica or '(versão não encontrada)'}"
    print(f"== {titulo} ==")
    for resultado in resultados:
        detalhe = f" — {resultado.detalhe}" if resultado.detalhe else ""
        print(f"{resultado.marca} {resultado.titulo}{detalhe}")

    falhas = [r for r in resultados if not r.ok]
    if falhas:
        print()
        print(f"FALHOU: {len(falhas)} checagem(ns) com problema.")
        return 1
    print()
    print("OK: versionamento consistente.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
