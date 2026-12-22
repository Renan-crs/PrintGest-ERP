"""Informações de rede desta máquina e do servidor (diagnóstico de conexão).

Fonte única do que as telas exibem sobre endereço: hostname local, IPs IPv4 da
LAN (loopback sempre descartado — `127.0.0.1` aponta para a própria estação e
nunca deve ser copiado para outra máquina) e a formatação das linhas do
diagnóstico de conexão.

**Padrão IPv4 (D-LAN-01):** a homologação usa IPv4 na LAN. Só entram endereços
IPv4 unicast roteáveis (privados típicos `192.168.*`/`10.*`/`172.16-31.*` ou
globais); loopback, link-local/APIPA (`169.254.*`), multicast, reservados e
não-especificado (`0.0.0.0`) são descartados. IPv6 nunca é exibido como IP de
servidor — o certificado TLS só tem SAN de hostname + IPv4.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


def ipv4_de_rede(valor: object) -> str | None:
    """Endereço IPv4 utilizável como destino na LAN; `None` se fora do padrão.

    Aceita somente dotted-decimal IPv4 unicast roteável, já normalizado.
    Rejeita IPv6, loopback, APIPA/link-local, multicast, reservado e
    não-especificado, além de formato inválido (incl. zeros à esquerda).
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


def porta_de_url(endereco: str, padrao: int = 8765) -> int:
    """Porta de uma URL/endereço (`host:porta`), com fallback no padrão D-LAN-01."""
    texto = (endereco or "").strip()
    if "://" not in texto:
        texto = "//" + texto
    try:
        porta = urlparse(texto).port
    except ValueError:
        return padrao
    return porta or padrao


def hostname_local() -> str:
    """Nome desta máquina (hostname do sistema)."""
    try:
        return socket.gethostname() or "—"
    except OSError:
        return "—"


def ips_da_rede() -> list[str]:
    """IPs IPv4 locais que as estações podem usar para alcançar este servidor.

    `127.0.0.1` é loopback (aponta para a própria estação) e é sempre
    descartado — era exatamente o valor que o operador copiava e causava
    "erro de conexão" no instalador da estação.
    """
    ips: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = ipv4_de_rede(info[4][0])
            if ip is not None and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    if not ips:
        # Fallback sem enviar pacote: descobre o IP da interface de saída.
        sonda = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sonda.connect(("192.0.2.1", 80))  # rede de documentação, sem tráfego
            ip = ipv4_de_rede(sonda.getsockname()[0])
            if ip is not None:
                ips.append(ip)
        except OSError:
            pass
        finally:
            sonda.close()
    return ips


def _texto(valor: object) -> str:
    return str(valor) if valor not in (None, "") else "—"


def linhas_conexao(
    *,
    base_url: str,
    modo_estacao: bool,
    hostname: str,
    ips: list[str],
    servidor: dict | None,
) -> list[tuple[str, str]]:
    """Linhas (rótulo, valor) do diagnóstico de conexão da tela de Diagnóstico.

    `servidor` é o bloco `servidor` do diagnóstico do backend (a máquina que
    hospeda o Local API Service); `base_url` é o endereço que ESTE cliente usa
    para falar com ele. O PIN TLS é exibido COMPLETO: é o fingerprint público
    do certificado (não é segredo) e é exatamente o que o operador precisa
    colar no instalador da estação — truncado, a estação não instala (0.6.27).
    """
    srv = servidor if isinstance(servidor, dict) else {}
    ips_validos = [ip for ip in (ipv4_de_rede(v) for v in ips) if ip is not None]
    pin = srv.get("tls_pin")
    if pin:
        pin_txt = f"Habilitado (pin {pin})"
    elif srv.get("tls_habilitado"):
        pin_txt = "Habilitado"
    else:
        pin_txt = "Desabilitado"
    return [
        (
            "Modo desta instalação",
            "Estação (servidor remoto)" if modo_estacao else "Servidor local",
        ),
        ("Este computador", hostname or "—"),
        (
            "IPs deste computador",
            ", ".join(ips_validos) if ips_validos else "— (sem IP de rede detectado)",
        ),
        ("Endereço configurado", base_url or "—"),
        ("Máquina do servidor", _texto(srv.get("hostname"))),
        ("IP do servidor", _texto(ipv4_de_rede(srv.get("lan_ip")))),
        ("Porta do servidor", _texto(srv.get("porta"))),
        ("Bind da API no servidor", _texto(srv.get("host"))),
        ("Versão do servidor", _texto(srv.get("versao"))),
        ("CNPJ do inquilino", _texto(srv.get("empresa_cnpj"))),
        ("Banco (host)", _texto(srv.get("banco_host"))),
        ("TLS no servidor", pin_txt),
    ]
