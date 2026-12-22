"""D-LAN-02 — cliente TLS fail-closed: nunca `verify=False`."""

from __future__ import annotations

import hashlib

import pytest
from printgest.core import tls_cliente


def test_desligado_usa_http_e_sem_contexto(monkeypatch):
    monkeypatch.delenv("PRINTGEST_TLS", raising=False)
    assert tls_cliente.habilitado() is False
    assert tls_cliente.esquema() == "http"
    assert tls_cliente.contexto() is None


def test_pin_invalido_e_recusado(monkeypatch, tmp_path):
    monkeypatch.setenv("PRINTGEST_TLS", "true")
    monkeypatch.setenv("PRINTGEST_TLS_PIN", "abc")
    with pytest.raises(ValueError, match="PIN do certificado inválido"):
        tls_cliente.contexto()


def test_certificado_ausente_e_recusado(monkeypatch, tmp_path):
    monkeypatch.setenv("PRINTGEST_TLS", "true")
    monkeypatch.delenv("PRINTGEST_TLS_PIN", raising=False)
    monkeypatch.setenv("PRINTGEST_TLS_CERT", str(tmp_path / "nao-existe.crt"))
    with pytest.raises(FileNotFoundError):
        tls_cliente.contexto()


def test_pin_divergente_e_recusado(monkeypatch, tmp_path):
    """Mesmo com arquivo presente, pin divergente impede a conexão."""
    caminho = tmp_path / "servidor.crt"
    caminho.write_text("-----BEGIN CERTIFICATE-----\nfake\n-----END CERTIFICATE-----\n")
    monkeypatch.setenv("PRINTGEST_TLS", "true")
    monkeypatch.setenv("PRINTGEST_TLS_CERT", str(caminho))
    monkeypatch.setenv("PRINTGEST_TLS_PIN", hashlib.sha256(b"outro").hexdigest())
    monkeypatch.setattr(
        tls_cliente.ssl, "PEM_cert_to_DER_cert", lambda pem: b"certificado-real"
    )
    with pytest.raises(ValueError, match="PIN do certificado do servidor divergente"):
        tls_cliente.contexto()


def test_reconhece_erro_de_certificado():
    assert tls_cliente.eh_erro_tls("[SSL: CERTIFICATE_VERIFY_FAILED]") is True
    assert tls_cliente.eh_erro_tls("certificado inválido") is True
    assert tls_cliente.eh_erro_tls("ConnectError: fora do ar") is False


def test_reconhece_protocolo_divergente():
    assert (
        tls_cliente.eh_erro_protocolo_tls(
            "[SSL: WRONG_VERSION_NUMBER] wrong version number"
        )
        is True
    )
    assert (
        tls_cliente.eh_erro_protocolo_tls("EOF occurred in violation of protocol")
        is True
    )
    assert (
        tls_cliente.eh_erro_protocolo_tls("[SSL: CERTIFICATE_VERIFY_FAILED]") is False
    )
    assert tls_cliente.eh_erro_protocolo_tls("ConnectError: fora do ar") is False
    # Direção inversa (HTTP puro contra servidor HTTPS): o servidor fecha a
    # conexão no handshake e o httpcore resume assim — log real de produção.
    assert (
        tls_cliente.eh_erro_protocolo_tls(
            "Server disconnected without sending a response."
        )
        is True
    )


def test_mensagem_protocolo_estacao_sem_tls_pede_reinstalar_com_certificados(
    monkeypatch,
):
    """Estação instalada sem TLS falando HTTP com servidor HTTPS: a correção
    é reinstalar com certificado+PIN, não 'atualizar versões' (0.6.27)."""
    monkeypatch.delenv("PRINTGEST_TLS", raising=False)
    texto = tls_cliente.mensagem_erro_protocolo(estacao=True)
    assert "sem TLS" in texto
    assert "certificado" in texto.lower()
    assert "PIN" in texto
    # Servidor local (ou estação com TLS): mensagem genérica de versão.
    assert (
        tls_cliente.mensagem_erro_protocolo(estacao=False)
        == tls_cliente.MENSAGEM_PROTOCOLO
    )
    monkeypatch.setenv("PRINTGEST_TLS", "true")
    assert (
        tls_cliente.mensagem_erro_protocolo(estacao=True)
        == tls_cliente.MENSAGEM_PROTOCOLO
    )
