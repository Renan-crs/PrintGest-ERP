"""Padrão IPv4 (D-LAN-01): só IPv4 unicast roteável de LAN é utilizável."""

from __future__ import annotations

import pytest
from printgest.core.rede import ipv4_de_rede, linhas_conexao, porta_de_url


@pytest.mark.parametrize(
    "valor,esperado",
    [
        ("192.168.3.34", "192.168.3.34"),
        ("10.0.0.5", "10.0.0.5"),
        ("172.16.0.9", "172.16.0.9"),
        ("127.0.0.1", None),
        ("127.5.0.1", None),
        ("169.254.10.20", None),
        ("0.0.0.0", None),
        ("224.0.0.1", None),
        ("240.0.0.1", None),
        ("::1", None),
        ("fe80::1", None),
        ("2001:db8::1", None),
        ("192.168.001.1", None),
        ("abc", None),
        ("", None),
        (None, None),
    ],
)
def test_ipv4_de_rede_padrao(valor, esperado):
    assert ipv4_de_rede(valor) == esperado


@pytest.mark.parametrize(
    "endereco,esperado",
    [
        ("https://192.168.3.34:8765", 8765),
        ("192.168.3.34:9000", 9000),
        ("192.168.3.34", 8765),
        ("https://servidor.local", 8765),
        ("https://servidor.local:99999", 8765),
        ("", 8765),
    ],
)
def test_porta_de_url(endereco, esperado):
    assert porta_de_url(endereco) == esperado


def test_linhas_conexao_filtra_nao_ipv4():
    linhas = dict(
        linhas_conexao(
            base_url="192.168.3.34:8765",
            modo_estacao=False,
            hostname="Aspire3",
            ips=["192.168.3.34", "fe80::1", "169.254.1.1", "127.0.0.1"],
            servidor={
                "hostname": "Aspire3",
                "lan_ip": "2001:db8::1",
                "porta": 8765,
                "host": "0.0.0.0",
                "tls_habilitado": True,
                "tls_pin": "b" * 64,
                "versao": "0.6.4",
                "empresa_cnpj": "32667694000101",
                "banco_host": "127.0.0.1",
            },
        )
    )
    assert linhas["IPs deste computador"] == "192.168.3.34"
    assert linhas["IP do servidor"] == "—"
    # PIN completo (64 hex): é o fingerprint público que a estação cola no
    # instalador — truncado, ela não instala com TLS (0.6.27).
    assert linhas["TLS no servidor"] == f"Habilitado (pin {'b' * 64})"
    # Tenant/banco da instalação do servidor (explica login não reconhecido).
    assert linhas["CNPJ do inquilino"] == "32667694000101"
    assert linhas["Banco (host)"] == "127.0.0.1"
