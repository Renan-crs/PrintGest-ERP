"""Cofre da senha do PostgreSQL embarcado (por instalação).

A senha do superusuário local é aleatória por instalação (SCRAM) e fica
neste arquivo, cifrada pelo DPAPI de escopo de máquina (`cofre.proteger`),
no perfil do usuário que roda o daemon — nunca no `.env` (que é lido pelo
instalador/ACL) nem derivada de valor público do template. Fora desta
máquina o blob é inútil; dentro dela, só processos do mesmo perfil leem o
arquivo. Se o DPAPI estiver indisponível, `cofre.proteger` já degrada para
texto puro com aviso em log (mesmo comportamento do cofre de licenças).
"""

from __future__ import annotations

import os
from pathlib import Path

from app.core import cofre
from app.core.config import settings


def caminho() -> Path:
    """Arquivo do cofre (irmão do cofre de integrações, quando configurado)."""
    configurado = (settings.cofre_integracoes_arquivo or "").strip()
    if configurado:
        return Path(configurado).with_name("postgres.dat")
    local = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if local:
        return Path(local) / "PrintGest" / "postgres.dat"
    return Path.home() / ".printgest" / "postgres.dat"


def ler() -> str:
    """Senha salva; `""` quando não há cofre legível nesta máquina."""
    arquivo = caminho()
    if not arquivo.exists():
        return ""
    try:
        bruto = arquivo.read_text(encoding="utf-8")
    except OSError:
        return ""
    return cofre.revelar(bruto.strip())


def guardar(senha: str) -> None:
    """Grava a senha cifrada (cria a pasta; nunca registra o valor)."""
    arquivo = caminho()
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(cofre.proteger(senha), encoding="utf-8")
