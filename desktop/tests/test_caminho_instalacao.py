"""Caminho de instalação customizado (0.6.47): regra estática do instalador.

Espelho do validar_regra_instalador.ps1 (seção 8e), como já feito para o
autostart: sem ISCC/Windows aqui, o que dá para provar é que os guardrails
continuam no fonte — página de destino só em instalação nova, atualização
sempre na pasta registrada, destino validado e ACL da raiz fora de
Program Files. O comportamento em si é o roteiro de VM do relatório.
"""

from __future__ import annotations

from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
ISS = (RAIZ / "installer" / "PrintGest.iss").read_text(encoding="utf-8")
VALIDADOR = (RAIZ / "scripts" / "validar_regra_instalador.ps1").read_text(
    encoding="utf-8"
)


def test_pagina_destino_so_instalacao_nova():
    assert "DisableDirPage=no" in ISS
    assert "AppendDefaultDirName=no" in ISS
    assert "DefaultDirName={code:PastaDestinoPadrao}" in ISS
    assert "UsePreviousAppDir=no" in ISS  # legado AppData não é reaproveitado
    assert "function ShouldSkipPage" in ISS
    assert "PageID = wpSelectDir" in ISS
    assert "PastaInstalacaoExistente <> ''" in ISS


def test_atualizacao_sempre_na_pasta_registrada():
    assert "function PastaInstalacaoExistente" in ISS
    assert "InstallLocation" in ISS
    assert r"Pos('\APPDATA\'" in ISS  # legado por-usuário não vira destino
    prepare = ISS.split("function PrepareToInstall", 1)[1].split("\nend;", 1)[0]
    assert "PastaInstalacaoExistente" in prepare
    assert "ValidarDestino(Destino" in prepare
    # O aborto por destino divergente vem antes de encerrar processos.
    assert prepare.index("PastaInstalacaoExistente") < prepare.index(
        "EncerrarProcesso('PrintGest.exe')"
    )


def test_destino_validado():
    assert "function ValidarDestino" in ISS
    assert "GetDriveType" in ISS  # só disco local fixo (3)
    assert "GetSpaceOnDisk" in ISS  # espaço mínimo
    assert "ValidarDestino(WizardDirValue" in ISS  # wizard valida na página


def test_acl_raiz_fora_program_files():
    assert "procedure RestringirRaizApp" in ISS
    assert "/inheritance:r" in ISS
    assert "S-1-5-32-545:(OI)(CI)RX" in ISS  # Usuários: leitura/execução
    # Aplicada antes de copiar (ssInstall) e reafirmada no ssPostInstall.
    assert ISS.count("RestringirRaizApp;") >= 2
    assert "CurStep = ssInstall" in ISS


def test_validador_espelha_as_regras():
    for trecho in (
        "PastaDestinoPadrao",
        "ShouldSkipPage",
        "ValidarDestino",
        "RestringirRaizApp",
        "pasta_instalacao_atual",
        "/DIR=",
    ):
        assert trecho in VALIDADOR, trecho
