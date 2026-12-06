"""Binding do Local API Service — **fail-closed**.

O daemon escuta em `0.0.0.0` (aceitar estações na rede) só quando o
operador configurou isso EXPLICITAMENTE (`PRINTGEST_API_HOST=0.0.0.0`, que
é o que o instalador grava quando a opção "servidor atende estações na rede"
está marcada).

Antes, a AUSÊNCIA da variável no `os.environ` virava `0.0.0.0` — e em
desenvolvimento o `.env` NÃO é carregado no `os.environ`, então até o dev
expunha login, licença e `/docs` para toda a rede local.
"""

from __future__ import annotations

from pathlib import Path

import run_server


def test_host_padrao_fica_no_loopback():
    """Sem configuracao explicita, o padrao e `127.0.0.1` — nada de rede."""
    assert run_server.resolver_host("127.0.0.1") == "127.0.0.1"
    assert run_server.resolver_host("") == "127.0.0.1"
    assert run_server.resolver_host("   ") == "127.0.0.1"


def test_abrir_para_a_rede_exige_configuracao_explicita():
    """`0.0.0.0` só quando configurado — é o que o instalador grava."""
    assert run_server.resolver_host("0.0.0.0") == "0.0.0.0"
    assert run_server.resolver_host(" 0.0.0.0 ") == "0.0.0.0"


def test_modo_estacao_nunca_abre_para_a_rede():
    """Estação não tem daemon: se algum for iniciado, só local."""
    assert run_server.resolver_host("0.0.0.0", modo_estacao=True) == "127.0.0.1"


def test_o_run_server_nao_tem_mais_o_fallback_fail_open():
    """Regressão: o `0.0.0.0` implícito (ausência da variável) foi removido."""
    codigo = Path(run_server.__file__).read_text(encoding="utf-8")
    assert 'os.environ.get("PRINTGEST_API_HOST") is None' not in codigo
