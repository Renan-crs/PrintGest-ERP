"""Testes do fluxo SERVIDOR <-> ESTACAO (varredura de conexão).

Cobre as correções que vieram da varredura do processo de conexão:

- **F01** — o CRUD de Agendamento não mandava `Authorization: Bearer`, e o
  router do backend exige `require_nivel(OPERADOR)`: toda chamada voltava 401.
- **F05** — a espera de 10 s do daemon local rodava também na estação, onde
  o daemon está na máquina servidora (o probe era `127.0.0.1:8765`).
- **F06** — o logout rodava na thread da UI (timeout HTTP de 12 s congelava
  a janela).
- **R13** — `PRINTGEST_API_PORT` não chegava ao cliente nem ao guardião do
  daemon: o desktop sondava a porta 8765 mesmo com o daemon em outra porta.
"""

from __future__ import annotations

import httpx
from printgest.core import daemon
from printgest.core.api import Api, base_url_padrao, porta_api


# ------------------------------------------------------------------ F01 (401)


def test_crud_agendamento_manda_o_bearer():
    """O router de Agendamento exige `require_nivel(OPERADOR)` — sem o header
    `Authorization` a API responde 401 e o módulo fica inutilizável."""
    vistos: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        vistos.append((request.method, request.url.path))
        assert request.headers.get("authorization") == "Bearer tok", (
            f"{request.method} {request.url.path} sem Authorization"
        )
        return httpx.Response(200, json={"data": {"id": 1}})

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "login": "ana"}})

    api.criar_agendamento({"titulo": "x"})
    api.obter_agendamento(1)
    api.atualizar_agendamento(1, {"titulo": "y"})
    api.concluir_agendamento(1)
    api.remover_agendamento(1)

    assert vistos == [
        ("POST", "/v1/agendamento"),
        ("GET", "/v1/agendamento/1"),
        ("PUT", "/v1/agendamento/1"),
        ("PATCH", "/v1/agendamento/1/concluir"),
        ("DELETE", "/v1/agendamento/1"),
    ]


def test_agendamento_precisa_de_token_valido():
    """Sem token o backend responde 401 — o cliente propaga o erro em PT-BR."""
    from printgest.core.api import ApiError

    def handler(request: httpx.Request) -> httpx.Response:
        if "authorization" not in request.headers:
            return httpx.Response(401, json={"detail": "Não autenticado"})
        return httpx.Response(200, json={"data": {"id": 1}})

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "login": "ana"}})
    api.criar_agendamento({"titulo": "x"})  # com token: 200

    api.encerrar_sessao()
    try:
        api.criar_agendamento({"titulo": "x"})
    except ApiError as exc:
        assert exc.status_code == 401
    else:
        raise AssertionError("esperava 401 sem token")


# ------------------------------------------------------- F05 (espera de 10 s)


def test_aguardar_daemon_pronto_nao_sonda_loopback_na_estacao(monkeypatch):
    """Estação: o daemon roda na máquina servidora. Sondar `127.0.0.1:8765`
    ali só congelava a abertura por 10 s à toa."""
    from printgest import main as mod

    sondas: list[float] = []
    monkeypatch.setattr(
        mod.daemon,
        "saude",
        lambda timeout=1.0: sondas.append(timeout) or True,
    )
    monkeypatch.setattr(mod, "modo_estacao", lambda: True)

    assert mod._aguardar_daemon_pronto(10.0) is True
    assert sondas == []


def test_aguardar_daemon_pronto_sonda_o_daemon_no_modo_servidor(monkeypatch):
    """No modo Servidor o probe local continua valendo (Neon cold start)."""
    from printgest import main as mod

    sondas: list[float] = []
    monkeypatch.setattr(
        mod.daemon,
        "saude",
        lambda timeout=1.0: sondas.append(timeout) or True,
    )
    monkeypatch.setattr(mod, "modo_estacao", lambda: False)

    assert mod._aguardar_daemon_pronto(10.0) is True
    assert sondas == [1.0]


# ------------------------------------------------------------------ F06 (UI)


def test_revogar_sessao_usa_o_token_capturado():
    """Logout em background: revoga a sessão ANTIGA, sem tocar no estado
    local (um login novo pode ter ocorrido enquanto a requisição voava)."""
    enviados: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        enviados.append(request.headers.get("authorization", ""))
        return httpx.Response(200, json={"data": {}})

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(handler))
    api.autenticar({"token": "antigo", "usuario": {"id": 1, "login": "ana"}})

    api.revogar_sessao("antigo")

    assert enviados == ["Bearer antigo"]
    # O estado local fica intacto: quem chama decide o que fazer com ele.
    assert api.token == "antigo"


def test_logout_limpa_o_token_local_e_ignera_falha_do_servidor():
    """`logout()` continua best-effort: servidor fora do ar não prende o
    usuário com um token morto."""
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede")

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "login": "ana"}})

    api.logout()

    assert api.token is None
    assert api.usuario is None


# ------------------------------------------------------------- R13 (porta)


def test_porta_api_honora_a_variavel_de_ambiente(monkeypatch):
    monkeypatch.delenv("PRINTGEST_API_PORT", raising=False)
    assert porta_api() == 8765
    assert base_url_padrao() == "http://127.0.0.1:8765"

    monkeypatch.setenv("PRINTGEST_API_PORT", "9100")
    assert porta_api() == 9100
    assert base_url_padrao() == "http://127.0.0.1:9100"


def test_porta_invalida_cai_no_padrao(monkeypatch):
    monkeypatch.setenv("PRINTGEST_API_PORT", "abc")
    assert porta_api() == 8765

    monkeypatch.setenv("PRINTGEST_API_PORT", "70000")
    assert porta_api() == 8765

    monkeypatch.setenv("PRINTGEST_API_PORT", "0")
    assert porta_api() == 8765


def test_api_sem_url_resolve_a_porta_na_criacao(monkeypatch):
    """O `.env` da instalação só é carregado DEPOIS do import do módulo: a
    porta precisa ser resolvida na hora de criar o cliente."""
    monkeypatch.delenv("PRINTGEST_API_URL", raising=False)
    monkeypatch.setenv("PRINTGEST_API_PORT", "9100")

    api = Api()
    try:
        assert api.base_url_display == "127.0.0.1:9100"
    finally:
        api.fechar()


def test_daemon_sonda_a_porta_configurada(monkeypatch):
    """O guardião do daemon precisa sondar a MESMA porta em que o daemon
    escuta — senão ele sobe um segundo processo em paralelo."""
    monkeypatch.setenv("PRINTGEST_API_PORT", "9100")
    assert daemon.url_saude() == "http://127.0.0.1:9100/health"

    monkeypatch.delenv("PRINTGEST_API_PORT", raising=False)
    assert daemon.url_saude() == daemon.SAUDE_URL


def test_daemon_sonda_https_quando_tls_ligado(monkeypatch):
    """D-LAN-02: sonda HTTP contra daemon HTTPS causaria falso-negativo."""
    monkeypatch.delenv("PRINTGEST_API_PORT", raising=False)
    monkeypatch.setenv("PRINTGEST_TLS", "true")
    assert daemon.url_saude() == "https://127.0.0.1:8765/health"
