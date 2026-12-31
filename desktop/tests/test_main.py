"""Testes do roteador dev com licenciamento desabilitado (`PRINTGEST_LICENCA_DESABILITADA`)."""

from __future__ import annotations

import os

import httpx
from printgest.core.api import Api
from printgest.ui.tela_principal import TelaPrincipal

_REQUISICOES: list[str] = []


def _handler(request: httpx.Request) -> httpx.Response:
    _REQUISICOES.append(request.url.path)
    return httpx.Response(404, json={"detail": "rota não esperada"})


def test_flag_env_parseia_booleanos(monkeypatch):
    from printgest import main as mod

    # AUD-02: o bypass só existe em dev/test explícito.
    monkeypatch.setenv("PRINTGEST_ENV", "dev")
    for ligado in ("true", "1", "yes", "on", "sim", "TRUE"):
        monkeypatch.setenv("PRINTGEST_LICENCA_DESABILITADA", ligado)
        assert mod._licenca_desabilitada() is True
    for desligado in ("false", "0", "no", "", "qualquer-coisa"):
        monkeypatch.setenv("PRINTGEST_LICENCA_DESABILITADA", desligado)
        assert mod._licenca_desabilitada() is False


def test_flag_ignorada_fora_de_dev(monkeypatch):
    """AUD-02: no pacote do cliente a flag não pula a etapa de licença."""
    from printgest import main as mod

    monkeypatch.setenv("PRINTGEST_LICENCA_DESABILITADA", "true")
    for env in ("producao", "local", "", "qualquer-coisa"):
        monkeypatch.setenv("PRINTGEST_ENV", env)
        assert mod._licenca_desabilitada() is False
    monkeypatch.delenv("PRINTGEST_ENV", raising=False)
    assert mod._licenca_desabilitada() is False


def test_pos_login_sem_licenca_abre_dashboard_direto(app, monkeypatch):
    _REQUISICOES.clear()
    from printgest.main import _Roteador

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    roteador = _Roteador(api)
    monkeypatch.setattr(roteador, "_licenca_desabilitada", True)

    roteador._pos_login(
        {"token": "tok", "usuario": {"id": 1, "nome": "Ana", "login": "ana"}}
    )

    assert isinstance(roteador._janela, TelaPrincipal)
    assert api.autenticado is True
    assert _REQUISICOES == []  # sem chamada a /v1/licenca


def test_pos_login_com_licenca_ativa_consulta_licenca(app, pumpar, monkeypatch):
    _REQUISICOES.clear()
    from printgest.main import _Roteador

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    roteador = _Roteador(api)
    monkeypatch.setattr(roteador, "_licenca_desabilitada", False)
    monkeypatch.setattr(roteador, "_sem_daemon", lambda msg: None)

    roteador._pos_login(
        {"token": "tok", "usuario": {"id": 1, "nome": "Ana", "login": "ana"}}
    )

    pumpar(lambda: any(p == "/v1/licenca" for p in _REQUISICOES))


# ------------------------------------------------ instalação: serial primeiro


def _handler_licenca(status: str):
    """Responde `/v1/licenca` como o daemon faria (envelope `data`)."""

    def handler(request: httpx.Request) -> httpx.Response:
        _REQUISICOES.append(request.url.path)
        return httpx.Response(
            200,
            json={"data": {"status": status, "modo_leitura": False, "contrato": "c"}},
        )

    return handler


def test_iniciar_sem_licenca_abre_ativacao_antes_do_login(app, monkeypatch):
    """Programa licenciado por serial: na instalação pede o serial primeiro."""
    _REQUISICOES.clear()
    from printgest.main import _Roteador
    from printgest.ui.ativacao import AtivacaoWindow

    api = Api(
        base_url="http://daemon.test",
        transport=httpx.MockTransport(_handler_licenca("nao_ativada")),
    )
    roteador = _Roteador(api)
    monkeypatch.setattr(roteador, "_licenca_desabilitada", False)

    roteador.iniciar()

    assert isinstance(roteador._janela, AtivacaoWindow)
    assert roteador._janela._token is None  # ativação antes de autenticar
    # D3: a tela também faz o diagnóstico automático do servidor local.
    # Sem sessão salva, a checagem de boot só ocorre se o `tempo_boot` for
    # usável — a ordem esperada é: sessão (nenhuma) → licença → diagnóstico.
    assert _REQUISICOES[-2:] == ["/v1/licenca", "/health"]


def test_iniciar_com_licenca_ja_ativada_nao_pede_serial(app, monkeypatch):
    """Já ativada (execuções seguintes): vai direto ao login, sem serial."""
    _REQUISICOES.clear()
    from printgest.main import _Roteador
    from printgest.ui.login import LoginWindow

    api = Api(
        base_url="http://daemon.test",
        transport=httpx.MockTransport(_handler_licenca("ativa")),
    )
    roteador = _Roteador(api)
    monkeypatch.setattr(roteador, "_licenca_desabilitada", False)

    roteador.iniciar()

    assert isinstance(roteador._janela, LoginWindow)
    # O LoginWindow faz o diagnóstico do daemon (`/health`) ao abrir.
    assert [c for c in _REQUISICOES if c != "/health"] == ["/v1/licenca"]


def test_ativacao_na_instalacao_leva_ao_login(app, monkeypatch):
    """Concluído o serial, o fluxo segue para o login (não pede de novo)."""
    _REQUISICOES.clear()
    from printgest.main import _Roteador
    from printgest.ui.login import LoginWindow

    api = Api(
        base_url="http://daemon.test",
        transport=httpx.MockTransport(_handler_licenca("nao_ativada")),
    )
    roteador = _Roteador(api)
    monkeypatch.setattr(roteador, "_licenca_desabilitada", False)

    roteador.iniciar()
    roteador._janela.ativada.emit()

    assert isinstance(roteador._janela, LoginWindow)


def test_flag_dev_pula_o_serial_e_abre_login(app, monkeypatch):
    """`PRINTGEST_LICENCA_DESABILITADA` mantém o atalho de desenvolvimento."""
    _REQUISICOES.clear()
    from printgest.main import _Roteador
    from printgest.ui.login import LoginWindow

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    roteador = _Roteador(api)
    monkeypatch.setattr(roteador, "_licenca_desabilitada", True)

    roteador.iniciar()

    assert isinstance(roteador._janela, LoginWindow)
    # Não consulta a licença; só o `/health` do diagnóstico do LoginWindow.
    assert all(c == "/health" for c in _REQUISICOES)


def test_modo_estacao_pula_o_serial_e_vai_ao_login(app):
    """D6/P5: estação não pede serial — a licença é do servidor da gráfica."""
    _REQUISICOES.clear()
    from printgest.main import _Roteador
    from printgest.ui.login import LoginWindow

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    roteador = _Roteador(api, estacao=True)

    roteador.iniciar()

    assert isinstance(roteador._janela, LoginWindow)
    # Nenhuma chamada de LICENÇA no modo Estação (o /health é do LoginWindow).
    assert all(c == "/health" for c in _REQUISICOES)


# --------------------------------- licença revogada: inserir licença nova


def test_modo_leitura_inserir_nova_licenca_abre_ativacao_com_token(app):
    """Revogada: `Inserir nova licença` abre a ativação com a sessão vigente."""
    _REQUISICOES.clear()
    from printgest.main import _Roteador
    from printgest.ui.ativacao import AtivacaoWindow
    from printgest.ui.modoleitura import ModoLeituraWindow

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    roteador = _Roteador(api)
    roteador._token = "tok"
    sit = {
        "status": "revogada",
        "estado": "revogada",
        "modo_leitura": True,
        "contrato": "b",
    }

    roteador._abrir_modo_leitura(sit)
    assert isinstance(roteador._janela, ModoLeituraWindow)

    roteador._janela.reativar.emit()
    assert isinstance(roteador._janela, AtivacaoWindow)
    assert roteador._janela._token == "tok"  # ativação com a sessão vigente


def test_ativacao_apos_modo_leitura_vai_ao_login_sem_usuario(app):
    """Sem usuário autenticado, concluída a ativação o fluxo cai no login."""
    _REQUISICOES.clear()
    from printgest.main import _Roteador
    from printgest.ui.login import LoginWindow

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    roteador = _Roteador(api)
    roteador._token = "tok"
    sit = {"estado": "revogada", "modo_leitura": True, "contrato": "b"}

    roteador._abrir_modo_leitura(sit)
    roteador._janela.reativar.emit()
    roteador._janela.ativada.emit()

    assert isinstance(roteador._janela, LoginWindow)


# ------------------------------------------------- .env da estação (P5)


def test_env_do_executavel_define_o_endereco(app, monkeypatch, tmp_path):
    """Instalador de estação grava o .env ao lado do exe (D6/P5)."""
    from printgest import main as mod

    monkeypatch.delenv("PRINTGEST_API_URL", raising=False)
    monkeypatch.delenv("PRINTGEST_MODO_ESTACAO", raising=False)
    ini = tmp_path / ".env"
    ini.write_text(
        "# Instalação de estação\n"
        "PRINTGEST_API_URL=192.168.0.10:8765\n"
        "PRINTGEST_MODO_ESTACAO=sim\n",
        encoding="utf-8",
    )

    mod._carregar_env_do_executavel(ini)

    assert os.environ["PRINTGEST_API_URL"] == "192.168.0.10:8765"
    assert os.environ["PRINTGEST_MODO_ESTACAO"] == "sim"


def test_env_do_executavel_nao_sobrescreve_variavel_real(app, monkeypatch, tmp_path):
    from printgest import main as mod

    monkeypatch.setenv("PRINTGEST_API_URL", "http://real:8765")
    ini = tmp_path / ".env"
    ini.write_text("PRINTGEST_API_URL=http://arquivo:8765\n", encoding="utf-8")

    mod._carregar_env_do_executavel(ini)

    assert os.environ["PRINTGEST_API_URL"] == "http://real:8765"


def test_env_do_executavel_tolerante(app, tmp_path):
    """Arquivo ausente, linhas inválidas e comentários não derrubam a app."""
    from printgest import main as mod

    mod._carregar_env_do_executavel(tmp_path / "inexistente.env")  # não explode
    ini = tmp_path / ".env"
    ini.write_text("sem igual\n=bloco\n# comentario=ignorado\n", encoding="utf-8")
    mod._carregar_env_do_executavel(ini)
    assert "sem igual" not in os.environ
    assert "comentario" not in os.environ


def test_janela_da_estacao_sobrevive_a_funcao_que_a_criou(app):
    """Regressão do GC: a ConexaoWindow precisa viver após `_iniciar_modo_estacao`.

    Referências locais (e `app.setProperty`, que não segura o wrapper Python)
    deixavam o objeto ser coletado — a janela C++ era destruída, o Qt via
    "última janela fechada" e o `exec()` saía com a tela piscando em branco.
    """
    from printgest import main as mod
    from shiboken6 import Shiboken

    mod._ESTACAO.clear()
    mod._iniciar_modo_estacao(app)

    janela = mod._ESTACAO["janela"]
    assert janela is not None
    assert janela.isVisibleTo(janela) or janela.isVisible()
    assert Shiboken.isValid(janela)  # objeto C++ vivo, não coletado


# ------------------------------------------- restauração: 423 é revogação


def test_falha_restauracao_423_nao_e_erro_de_transporte(app, monkeypatch):
    """Bloqueio (423) em /auth/me encerra a sessão local — não é daemon caído."""
    from printgest.main import _Roteador

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    roteador = _Roteador(api)
    vistos: list = []
    monkeypatch.setattr(
        roteador,
        "_sessao_invalida",
        lambda msg, status=None: vistos.append(("invalida", msg, status)),
    )
    monkeypatch.setattr(
        roteador, "_sem_daemon", lambda msg: vistos.append(("daemon", msg))
    )

    api.ultimo_status = None
    roteador._falha_restauracao("daemon fora")
    assert vistos[-1][0] == "daemon"

    api.ultimo_status = 401
    roteador._falha_restauracao("Sessão inválida.")
    assert vistos[-1] == ("invalida", "Sessão inválida.", 401)

    api.ultimo_status = 423
    roteador._falha_restauracao("Usuário temporariamente bloqueado.")
    assert vistos[-1] == ("invalida", "Usuário temporariamente bloqueado.", 423)


def test_sem_daemon_retry_com_token_revalida_sessao(app, monkeypatch):
    """Retry do modal revalida /me (não pula direto para a licença)."""
    from printgest import main as mod
    from printgest.main import _Roteador
    from PySide6.QtWidgets import QMessageBox as _CaixaReal

    class _CaixaFalsa:
        Icon = _CaixaReal.Icon
        ButtonRole = _CaixaReal.ButtonRole

        def __init__(self, *a, **k):
            pass

        def setIcon(self, *a, **k):
            pass

        def setWindowTitle(self, *a, **k):
            pass

        def setText(self, *a, **k):
            pass

        def setInformativeText(self, *a, **k):
            pass

        def addButton(self, *a, **k):
            pass

        def exec(self):
            return 0  # "Tentar Novamente"

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    roteador = _Roteador(api)
    roteador._token = "tok"
    chamadas: list = []
    monkeypatch.setattr(mod, "QMessageBox", _CaixaFalsa)
    monkeypatch.setattr(
        mod, "rodar", lambda fn, on_ok, on_erro: chamadas.append((fn, on_ok, on_erro))
    )

    roteador._sem_daemon("banco indisponível")

    assert chamadas and chamadas[0][0] == api.validar_sessao
    assert chamadas[0][1] == roteador._sessao_validada


def test_preparar_daemon_estacao_nao_sonda_nem_sobe_local(app, monkeypatch):
    """Estação (Kurosaki): _preparar_daemon retorna sem sondar loopback."""
    from printgest import main as mod

    def _proibido(*_a, **_k):
        raise AssertionError("estação não deve sondar/subir daemon local")

    monkeypatch.setattr(mod, "modo_estacao", lambda: True)
    monkeypatch.setattr(mod.daemon, "saude", _proibido)
    monkeypatch.setattr(mod.daemon, "garantir", _proibido)
    mod._preparar_daemon(app)
