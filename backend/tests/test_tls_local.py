"""D-LAN-02 (Opção A) — provisionamento do certificado TLS local."""

from __future__ import annotations

from app.core.tls_local import garantir_certificado, pin_do_certificado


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

    # Reaproveitamento: mesmo certificado, mesmo pin, sem regenerar a chave.
    segundo = garantir_certificado(diretorio=tmp_path, hostname="servidor-01")
    assert segundo.pin == primeiro.pin
    assert pin_do_certificado((tmp_path / "servidor.crt").read_bytes()) == primeiro.pin
