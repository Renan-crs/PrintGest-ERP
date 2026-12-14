"""Diagnóstico de conexão: bloco `servidor` sem segredos (máquina/IP/porta)."""

from __future__ import annotations

from app.core.config import settings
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
    assert "empresa_cnpj" in servidor
    assert "banco_host" in servidor
    # TLS (0.6.27): PIN completo + certificado PÚBLICO para instalar estações
    # (chaves presentes mesmo com TLS desligado no ambiente de teste).
    assert "tls_pin" in servidor
    assert "tls_certificado" in servidor
    if servidor.get("tls_pin"):
        assert len(servidor["tls_pin"]) == 64
        assert "BEGIN CERTIFICATE" in (servidor.get("tls_certificado") or "")


def test_diagnostico_expoe_inquilino_e_host_do_banco(client, admin_token, monkeypatch):
    """Cenário 'login não reconhecido pós-reinstalação': o suporte precisa ver
    QUAL inquilino e QUAL banco esta instalação está servindo (sem credencial).
    """
    monkeypatch.setattr(settings, "empresa_cnpj", "11.111.111/0001-11")
    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql+psycopg://printgest:segredo-nao-expor@db.exemplo.local:5432/printgest",
    )
    resp = client.get("/v1/plataforma/diagnostico", headers=auth(client, admin_token))
    assert resp.status_code == 200, resp.text
    servidor = resp.json()["data"]["servidor"]
    assert servidor["empresa_cnpj"] == "11111111000111"  # normalizado, sem máscara
    assert servidor["banco_host"] == "db.exemplo.local"
    assert "segredo-nao-expor" not in resp.text
