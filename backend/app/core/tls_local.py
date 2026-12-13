"""Certificado TLS local autoassinado — D-LAN-02, Opção A (RF-LAN-02).

O instalador do servidor provisiona um certificado **por instalação**, com SAN
cobrindo hostname, `localhost`, `127.0.0.1` e o IP LAN detectado. A chave fica
em arquivo com permissão restritiva; o certificado é público e seu pin
(SHA-256 do DER) é entregue às estações pelo instalador.

Nenhum segredo é logado. Um certificado existente é reaproveitado enquanto
estiver válido por mais de 30 dias; caso contrário é renovado automaticamente.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import socket
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

DIAS_VALIDADE = 825
DIAS_RENOVACAO = 30


@dataclass(frozen=True)
class CertificadoLocal:
    certfile: str
    keyfile: str
    pin: str  # SHA-256 do DER do certificado (público, não é segredo)


def pin_do_certificado(pem: bytes) -> str:
    """SHA-256 do DER do certificado — valor comparado pelo cliente."""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    cert = x509.load_pem_x509_certificate(pem)
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def ipv4_utilizavel(valor: object) -> str | None:
    """IPv4 unicast roteável no padrão LAN (D-LAN-01); `None` se fora dele.

    Rejeita loopback, link-local/APIPA (`169.254.*`), multicast, reservado e
    não-especificado — o SAN do certificado e o diagnóstico só exibem IPv4
    que uma estação realmente consegue usar.
    """
    try:
        ip = ipaddress.IPv4Address(str(valor).strip())
    except ValueError:
        return None
    if (
        ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return None
    return str(ip)


def ip_lan() -> str | None:
    """IP provável da interface LAN (sem tráfego: `connect` UDP é local)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))  # TEST-NET-1: nunca roteia de fato
            endereco = sock.getsockname()[0]
    except OSError:
        return None
    return ipv4_utilizavel(endereco)


def _reaproveitar(certfile: Path, keyfile: Path) -> CertificadoLocal | None:
    if not certfile.is_file() or not keyfile.is_file():
        return None
    try:
        from cryptography import x509

        pem = certfile.read_bytes()
        cert = x509.load_pem_x509_certificate(pem)
        if cert.not_valid_after_utc <= datetime.now(UTC) + timedelta(
            days=DIAS_RENOVACAO
        ):
            return None
        return CertificadoLocal(str(certfile), str(keyfile), pin_do_certificado(pem))
    except (OSError, ValueError):
        return None


def garantir_certificado(
    *, diretorio: str | Path | None = None, hostname: str | None = None
) -> CertificadoLocal:
    """Cria (ou reaproveita) o certificado TLS da instalação."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    pasta = Path(diretorio) if diretorio else Path.home() / ".printgest" / "tls"
    pasta.mkdir(parents=True, exist_ok=True)
    certfile = pasta / "servidor.crt"
    keyfile = pasta / "servidor.key"

    reaproveitado = _reaproveitar(certfile, keyfile)
    if reaproveitado is not None:
        return reaproveitado

    nome = (hostname or socket.gethostname() or "localhost").strip() or "localhost"
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    suj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nome)])
    agora = datetime.now(UTC)
    alternativas: list[x509.GeneralName] = [
        x509.DNSName(nome),
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
    ]
    lan = ip_lan()
    if lan:
        try:
            alternativas.append(x509.IPAddress(ipaddress.IPv4Address(lan)))
        except ValueError:
            pass
    cert = (
        x509.CertificateBuilder()
        .subject_name(suj)
        .issuer_name(suj)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - timedelta(minutes=5))
        .not_valid_after(agora + timedelta(days=DIAS_VALIDADE))
        .add_extension(x509.SubjectAlternativeName(alternativas), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(chave, hashes.SHA256())
    )
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(
        chave.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    try:
        keyfile.chmod(0o600)
    except OSError:
        pass  # Windows: restrição via ACL da pasta tls na instalação (RestringirPastaTls)
    logger.info(
        "Certificado TLS local provisionado (pin=%s)",
        pin_do_certificado(certfile.read_bytes()),
    )
    return CertificadoLocal(
        str(certfile), str(keyfile), pin_do_certificado(certfile.read_bytes())
    )
