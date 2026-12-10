"""D-LAN-02 (Opção A) — provisionamento do certificado TLS local."""

from __future__ import annotations

from app.core.tls_local import (
    garantir_certificado,
    ipv4_utilizavel,
    pin_do_certificado,
)


def test_env_printgest_tls_liga_o_tls_do_backend(monkeypatch):
    """Regressão (log 10/12): o instalador grava PRINTGEST_TLS=true, mas o
    campo se chamava `tls_habilitado` (env PRINTGEST_TLS_HABILITADO) e o
    servidor empacotado subia em HTTP puro."""
    from app.core.config import Settings

    monkeypatch.setenv("PRINTGEST_TLS", "true")
    monkeypatch.delenv("PRINTGEST_TLS_HABILITADO", raising=False)
    settings = Settings(_env_file=None)
    assert settings.tls is True
    assert settings.tls_habilitado is True


def test_certificado_tem_san_e_pin_estavel(tmp_path):
    primeiro = garantir_certificado(diretorio=tmp_path, hostname="servidor-01")

    assert len(primeiro.pin) == 64
    assert (tmp_path / "servidor.crt").is_file()
    assert (tmp_path / "servidor.key").is_file()

    from cryptography import x509

    cert = x509.load_pem_x509_certificate((tmp_path / "servidor.crt").read_bytes())
    san = cert.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    assert "servidor-01" in san.get_values_for_type(x509.DNSName)
    assert "localhost" in san.get_values_for_type(x509.DNSName)
    assert san.get_values_for_type(x509.IPAddress)

    # Padrão IPv4 (D-LAN-01): só unicast roteável entra no SAN/diagnóstico.
    assert ipv4_utilizavel("192.168.3.34") == "192.168.3.34"
    assert ipv4_utilizavel("10.0.0.5") == "10.0.0.5"
    for invalido in ("127.0.0.1", "169.254.1.1", "0.0.0.0", "224.0.0.1", "::1", "abc"):
        assert ipv4_utilizavel(invalido) is None

    # Reaproveitamento: mesmo certificado, mesmo pin, sem regenerar a chave.
    segundo = garantir_certificado(diretorio=tmp_path, hostname="servidor-01")
    assert segundo.pin == primeiro.pin
    assert pin_do_certificado((tmp_path / "servidor.crt").read_bytes()) == primeiro.pin
