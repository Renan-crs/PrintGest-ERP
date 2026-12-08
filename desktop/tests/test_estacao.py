"""F02/RF-LAN-16 — registro idempotente da estação no servidor."""

from __future__ import annotations

import re

import pytest
from printgest.core import estacao


@pytest.fixture()
def arquivo_id(tmp_path, monkeypatch):
    alvo = tmp_path / ".printgest" / "estacao.id"
    monkeypatch.setattr(estacao, "ID_FILE", alvo)
    return alvo


class _ApiFake:
    def __init__(self, falhar: bool = False) -> None:
        self.chamadas: list[tuple[str, str]] = []
        self.falhar = falhar

    def registrar_estacao(self, nome: str, fingerprint: str) -> dict:
        if self.falhar:
            raise RuntimeError("ESTACAO_LIMITE_EXCEDIDO")
        self.chamadas.append((nome, fingerprint))
        return {"id": 1}


def test_identificador_e_estavel_e_nao_sensivel(arquivo_id):
    primeiro = estacao.identificador()
    segundo = estacao.identificador()

    assert re.fullmatch(r"[0-9a-f]{32}", primeiro)
    assert primeiro == segundo
    assert arquivo_id.read_text(encoding="ascii") == primeiro


def test_registro_usa_hostname_e_identificador(arquivo_id, monkeypatch):
    monkeypatch.setattr(estacao.socket, "gethostname", lambda: "ESTACAO-01")
    api = _ApiFake()

    assert estacao.registrar(api) is True
    assert estacao.registrar(api) is True  # re-registro idempotente

    esperado = ("ESTACAO-01", estacao.identificador())
    assert api.chamadas == [esperado, esperado]


def test_limite_excedido_nao_impede_login(arquivo_id):
    assert estacao.registrar(_ApiFake(falhar=True)) is False
