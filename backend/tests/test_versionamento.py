"""Versionamento SemVer do PrintGest — regra, fontes e tag.

Cobre três camadas:

1. `shared/versao.py` — a regra SemVer (parsing, comparação, bump);
2. `scripts/validar_versao.py` — a leitura das 4 fontes de versão;
3. o **repositório real** — a versão vigente é consistente e a regra da tag
   (`v` + versão) não tem exceção.

O repositório real é o que importa: um validador que passa só nos testes
falsos não protege nada.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from scripts import validar_versao
from shared.versao import (
    comparar,
    eh_valida,
    proxima_versao,
    tag_de,
    tipo_de_mudanca,
    valida,
    versao_da_tag,
)

# --------------------------------------------------------------------- regra


@pytest.mark.parametrize(
    "texto",
    [
        "0.0.0",
        "0.6.0",
        "1.0.0",
        "10.20.30",
        "1.0.0-rc.1",
        "1.0.0-alpha",
        "1.0.0+build.7",
    ],
)
def test_versoes_semver_validas(texto):
    assert eh_valida(texto)
    assert valida(texto).texto == texto


@pytest.mark.parametrize(
    "texto",
    [
        "",
        "1",
        "1.0",
        "1.0.0.0",
        "v1.0.0",  # o "v" é da TAG, não da versão
        "01.0.0",  # zero à esquerda
        "1.00.0",
        "1.0.0-",
        "1.0.0-rc..1",
        "1.0.0-01",  # identificador numérico com zero à esquerda
        "1.0.0+",
        "01.0",
        None,
        123,
    ],
)
def test_versoes_semver_invalidas(texto):
    assert not eh_valida(texto)
    assert valida(texto) is None


def test_comparacao_de_versoes():
    assert comparar("0.6.0", "0.6.1") == -1
    assert comparar("0.7.0", "0.6.9") == 1
    assert comparar("0.6.0", "0.6.0") == 0
    # Pré-release é MENOR que a estável correspondente.
    assert comparar("1.0.0-rc.1", "1.0.0") == -1
    assert comparar("1.0.0", "1.0.0-rc.1") == 1
    # Entre pré-releases: a numérica menor vem primeiro.
    assert comparar("1.0.0-rc.1", "1.0.0-rc.2") == -1
    assert comparar("1.0.0-alpha", "1.0.0-rc.1") == -1
    # Metadados de build não alteram a precedência.
    assert comparar("1.0.0+a", "1.0.0+b") == 0


def test_comparacao_rejeita_versao_invalida():
    with pytest.raises(ValueError, match="inválida"):
        comparar("1.0", "1.0.0")


def test_bump_segue_o_tipo_de_mudanca():
    assert proxima_versao("0.6.0", "major") == "1.0.0"
    assert proxima_versao("0.6.0", "minor") == "0.7.0"
    assert proxima_versao("0.6.0", "patch") == "0.6.1"
    # De 1.0.0 em diante o MAIOR volta a zerar os outros dois.
    assert proxima_versao("1.4.7", "major") == "2.0.0"
    assert proxima_versao("1.4.7", "minor") == "1.5.0"


def test_tipo_de_mudanca():
    assert tipo_de_mudanca("0.5.9", "0.6.0") == "minor"
    assert tipo_de_mudanca("0.6.0", "0.6.1") == "patch"
    assert tipo_de_mudanca("0.6.0", "1.0.0") == "major"


def test_regra_da_tag():
    """A tag é SEMPRE `v` + versão — a regra que encerrou a colisão do
    histórico (v0.5.58/59/60 para o app 0.5.57)."""
    assert tag_de("0.6.0") == "v0.6.0"
    assert tag_de("v0.6.0") == "v0.6.0"
    assert versao_da_tag("v0.6.0") == "0.6.0"
    assert versao_da_tag("0.6.0") is None
    assert versao_da_tag("v0.6") is None
    assert versao_da_tag("release-1") is None


# ------------------------------------------------------- fontes no repositorio


def test_fonte_canonica_e_o_desktop():
    """`desktop/printgest/__init__.py` é a fonte da verdade — o build lê
    dela (`scripts/empacotar.ps1`)."""
    versao = validar_versao.versao_canonica(RAIZ)
    assert versao is not None
    assert eh_valida(versao)
    # O build do instalador lê exatamente esta linha.
    texto = (RAIZ / "desktop/printgest/__init__.py").read_text(encoding="utf-8")
    assert f'__version__ = "{versao}"' in texto


def test_as_quatro_fontes_concordam():
    canonica = validar_versao.versao_canonica(RAIZ)
    assert validar_versao.versao_backend(RAIZ) == canonica
    assert validar_versao.versao_instalador(RAIZ) == canonica
    assert canonica in validar_versao.versoes_changelog(RAIZ)


def test_changelog_tem_a_secao_da_versao_canonica():
    canonica = validar_versao.versao_canonica(RAIZ)
    changelog = (RAIZ / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{canonica}]" in changelog
    # A seção da versão vigente vem antes das antigas (ordem decrescente).
    secoes = validar_versao.versoes_changelog(RAIZ)
    assert secoes[0] == canonica


def test_repositorio_real_passa_na_validacao():
    """O validador tem que passar no repositório de verdade — senão ele é
    decorativo."""
    resultados = validar_versao.checar_arquivos(RAIZ)
    falhas = [r for r in resultados if not r.ok]
    assert not falhas, [f"{r.titulo}: {r.detalhe}" for r in falhas]


def test_script_rodando_devolve_codigo_de_saida_zero():
    assert validar_versao.main(["--raiz", str(RAIZ)]) == 0


# ------------------------------------------------------------------ git/tag


def test_nenhuma_tag_alternativa_para_a_versao_vigente():
    """Nenhuma outra tag pode representar a mesma versão do app."""
    canonica = validar_versao.versao_canonica(RAIZ)
    tags = validar_versao.tags_do_git(RAIZ)
    if tags is None:
        pytest.skip("Git indisponível")
    alternativas = [
        tag
        for tag in tags
        if tag != tag_de(canonica) and versao_da_tag(tag) == canonica
    ]
    assert not alternativas, f"versão {canonica} também está em {alternativas}"


def test_tag_antiga_nao_quebra_o_push_normal():
    """Depois do release o `main` continua recebendo commits: a tag vX é
    antiga por definição e NÃO pode reprovar a checagem de push.

    Sem isso, o CI de versionamento ficaria vermelho a cada commit depois
    de um release.
    """
    canonica = validar_versao.versao_canonica(RAIZ)
    tags = validar_versao.tags_do_git(RAIZ)
    if tags is None:
        pytest.skip("Git indisponível")
    if tag_de(canonica) not in tags:
        pytest.skip("ainda sem tag para a versão vigente")

    resultados = validar_versao.checar_tags(RAIZ)
    falhas = [r for r in resultados if not r.ok]
    assert not falhas, [f"{r.titulo}: {r.detalhe}" for r in falhas]


def test_exigir_head_reprova_quando_a_tag_diverge_do_head():
    """No job de release a tag tem que apontar para o HEAD — com
    `--exigir-head` a divergência vira falha."""
    canonica = validar_versao.versao_canonica(RAIZ)
    tags = validar_versao.tags_do_git(RAIZ)
    if tags is None:
        pytest.skip("Git indisponível")
    if tag_de(canonica) not in tags:
        pytest.skip("ainda sem tag para a versão vigente")

    commit_tag = validar_versao.commit_da_tag(tag_de(canonica), RAIZ)
    commit_head = validar_versao.commit_atual(RAIZ)
    if not commit_tag or not commit_head or commit_tag == commit_head:
        pytest.skip("a tag já aponta para o HEAD")

    resultados = validar_versao.checar_tags(RAIZ, exigir_head=True)
    falhas = [r for r in resultados if not r.ok]
    assert falhas, "com --exigir-head a tag divergente do HEAD tem de reprovar"
