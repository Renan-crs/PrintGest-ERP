"""Diagnóstico de conexão: bloco `servidor` sem segredos (máquina/IP/porta)."""

from __future__ import annotations

from tests.conftest import auth


def test_diagnostico_traz_identidade_do_servidor(client, admin_token):
    resp = client.get("/v1/plataforma/diagnostico", headers=auth(client, admin_token))
    assert resp.status_code == 200, resp.text
    dados = resp.json()["data"]

    servidor = dados["servidor"]
    assert servidor["hostname"]
    assert servidor["porta"] == 8765 or servidor["porta"] > 0
    assert "versao" in servidor
    # Nenhum segredo no bloco novo: sem chave/token/senha de qualquer tipo.
    texto = str(servidor).lower()
    for marcador in ("client_secret", "senha", "password", "bearer"):
        assert marcador not in texto
