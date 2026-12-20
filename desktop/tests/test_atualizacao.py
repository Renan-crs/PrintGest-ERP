"""Fase 1 — aviso de nova versão sem instalação automática."""

from __future__ import annotations

import os

import httpx
import pytest
from printgest.core import atualizacao
from printgest.ui.tela_principal import TelaPrincipal
from printgest.ui.widgets_atualizacao import NotificacaoAtualizacao
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

SHA = "a" * 64
MANIFESTO = {
    "versao": "0.5.35",
    "arquivo": "PrintGest-Setup-0.5.35.exe",
    "sha256": SHA,
    "data": "2026-11-25",
    "url": "https://github.com/Renan-crs/PrintGest-ERP/releases/download/v0.5.35/PrintGest-Setup-0.5.35.exe",
    "release_url": "https://github.com/Renan-crs/PrintGest-ERP/releases/tag/v0.5.35",
    "notas": ["Aviso de nova versão"],
}


def _cliente(payload=None, *, status=200, corpo=None) -> httpx.Client:
    def handler(_request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status)
        if corpo is not None:
            return httpx.Response(200, text=corpo)
        return httpx.Response(200, json=MANIFESTO if payload is None else payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "atual,disponivel,esperado",
    [
        ("0.5.34", "0.5.35", True),
        ("0.5.34", "0.6.0", True),
        ("1.0.0", "0.99.99", False),
        ("0.5.35", "0.5.35", False),
        ("0.5.36", "0.5.35", False),
        ("v0.5.34", "v0.5.35", True),
        ("0.5.34", "versao-invalida", False),
    ],
)
def test_comparador_de_versao(atual, disponivel, esperado):
    assert atualizacao.versao_e_maior(atual, disponivel) is esperado


def test_manifesto_valido_gera_dados_do_banner():
    with _cliente() as cliente:
        dados = atualizacao.verificar("0.5.34", cliente)
    assert dados["versao_nova"] == "0.5.35"
    assert dados["download_url"] == MANIFESTO["url"]
    assert dados["release_url"] == MANIFESTO["release_url"]
    assert dados["sha256"] == SHA
    assert dados["revisoes"] == ["Aviso de nova versão"]


def test_precedencia_semver_da_especificacao():
    """Cadeia do exemplo oficial (semver.org §11): pré-release < final."""
    cadeia = [
        "1.0.0-alpha",
        "1.0.0-alpha.1",
        "1.0.0-alpha.beta",
        "1.0.0-beta",
        "1.0.0-beta.2",
        "1.0.0-beta.11",
        "1.0.0-rc.1",
        "1.0.0",
    ]
    for menor, maior in zip(cadeia, cadeia[1:], strict=False):
        assert atualizacao.versao_e_maior(menor, maior) is True, (menor, maior)
        assert atualizacao.versao_e_maior(maior, menor) is False, (maior, menor)
        assert atualizacao.versao_e_maior(menor, menor) is False, menor
    # Build metadata é ignorado na precedência (§10).
    assert atualizacao.versao_e_maior("1.0.0+001", "1.0.0+002") is False
    assert atualizacao.versao_e_maior("1.0.0-rc.1", "1.0.0+build.7") is True


def test_manifesto_por_papel_usa_url_e_instalador_do_papel():
    caminhos: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        caminhos.append(request.url.path)
        eh_estacao = "estacao" in request.url.path
        dados = dict(MANIFESTO)
        dados["arquivo"] = (
            "PrintGest-Estacao-Setup-0.5.35.exe"
            if eh_estacao
            else "PrintGest-Servidor-Setup-0.5.35.exe"
        )
        dados["url"] = (
            "https://github.com/Renan-crs/PrintGest-ERP/releases/download/"
            f"v0.5.35/{dados['arquivo']}"
        )
        return httpx.Response(200, json=dados)

    with httpx.Client(transport=httpx.MockTransport(handler)) as cliente:
        estacao = atualizacao.verificar("0.5.34", cliente, estacao=True)
        servidor = atualizacao.verificar("0.5.34", cliente, estacao=False)
    assert caminhos[0].endswith("/latest-estacao.json")
    assert caminhos[1].endswith("/latest-servidor.json")
    assert "Estacao" in estacao["arquivo"]
    assert "Servidor" in servidor["arquivo"]


def test_manifesto_de_outro_papel_e_rejeitado():
    dados = dict(MANIFESTO)
    dados["arquivo"] = "PrintGest-Estacao-Setup-0.5.35.exe"
    with _cliente(dados) as cliente:
        # Servidor nunca baixa o instalador de estação.
        assert atualizacao.verificar("0.5.34", cliente, estacao=False) is None


def test_versao_igual_ou_mais_nova_nao_avisa():
    for atual in ("0.5.35", "0.5.36"):
        with _cliente() as cliente:
            assert atualizacao.verificar(atual, cliente) is None


def test_pre_release_instalado_e_notificado_da_release_final():
    """Regra: release latest notifica pré-release E latest instalados.

    Um 0.5.35-beta instalado tem a MESMA tupla numérica que a 0.5.35 final:
    sem o caso de promoção a release final nunca avisaria quem testou o beta.
    """
    # Só formas SemVer válidas (§9): o núcleo é comparado com a release final.
    for atual in ("0.5.35-beta", "v0.5.35-rc.1", "0.5.35-beta.2"):
        with _cliente() as cliente:
            dados = atualizacao.verificar(atual, cliente)
        assert dados is not None and dados["versao_nova"] == "0.5.35", atual
    # Instalação final igual não avisa; beta publicado não notifica ninguém.
    with _cliente() as cliente:
        assert atualizacao.verificar("0.5.35", cliente) is None
    beta = dict(MANIFESTO, tipo="beta")
    with _cliente(beta) as cliente:
        assert atualizacao.verificar("0.5.34", cliente) is None
    with _cliente(beta) as cliente:
        assert atualizacao.verificar("0.5.35-beta", cliente) is None


@pytest.mark.parametrize("status", [404, 500])
def test_erro_http_nao_levanta_e_nao_avisa(status):
    with _cliente(status=status) as cliente:
        assert atualizacao.verificar("0.5.34", cliente) is None


def test_json_invalido_nao_levanta_e_nao_avisa():
    with _cliente(corpo="{json quebrado") as cliente:
        assert atualizacao.verificar("0.5.34", cliente) is None


def test_manifesto_com_url_fora_do_github_e_rejeitado():
    dados = dict(MANIFESTO)
    dados["url"] = "https://site-estranho.example/download.exe"
    with _cliente(dados) as cliente:
        assert atualizacao.verificar("0.5.34", cliente) is None


def test_manifesto_sem_sha256_e_rejeitado():
    dados = dict(MANIFESTO)
    dados["sha256"] = "curto"
    with _cliente(dados) as cliente:
        assert atualizacao.verificar("0.5.34", cliente) is None


def test_banner_emite_url_do_release(app, monkeypatch):
    vistos: list[str] = []
    banner = NotificacaoAtualizacao(
        {
            "versao_nova": "0.5.35",
            "data": "2026-11-25",
            "revisoes": ["Melhoria"],
            "download_url": MANIFESTO["url"],
        }
    )
    banner.atualizar_solicitado.connect(vistos.append)
    banner._btn_atualizar.click()
    assert vistos == [MANIFESTO["url"]]

    monkeypatch.setattr(
        "printgest.ui.tela_principal.QDesktopServices.openUrl",
        lambda url: vistos.append(str(url.toString())),
    )
    TelaPrincipal._abrir_release(MANIFESTO["url"])
    assert MANIFESTO["url"] in vistos


def test_banner_tem_nomes_acessiveis_e_tooltips(app):
    banner = NotificacaoAtualizacao(
        {
            "versao_nova": "0.5.37",
            "data": "2026-11-25",
            "revisoes": ["Melhoria"],
            "download_url": MANIFESTO["url"],
        }
    )
    assert banner.accessibleName() == "Aviso de atualização"
    assert banner._btn_fechar.toolTip() == "Fechar aviso de atualização"
    assert banner._btn_fechar.accessibleName() == "Fechar aviso de atualização"
    for botao, nome in (
        (banner._btn_instalar, "Instalar atualização"),
        (banner._btn_atualizar, "Ver atualização"),
    ):
        assert botao.accessibleName() == nome
        assert botao.toolTip()
    notas = next(
        lab
        for lab in banner.findChildren(QLabel)
        if lab.accessibleName() == "Principais melhorias"
    )
    assert notas.focusPolicy() == Qt.FocusPolicy.NoFocus
    # Data ISO do manifesto exibida no formato brasileiro (0.6.39).
    assert any(
        "25/11/2026" in lab.text() for lab in banner.findChildren(QLabel)
    )


def test_tema_tem_foco_visivel_para_botoes(app):
    estilo = QApplication.instance().styleSheet()
    assert "QPushButton:focus," in estilo
    assert "QToolButton:focus," in estilo


def test_menu_de_atualizacao_tem_atalho_e_statustip(app):
    tela = TelaPrincipal(api=object(), usuario={"id": 1, "nome": "Ana", "login": "ana"})
    acoes = [
        acao
        for acao in tela._menu_usuario.menu().actions()
        if "atualização" in acao.text().lower()
    ]
    assert len(acoes) == 1
    assert not acoes[0].shortcut().isEmpty()
    assert acoes[0].statusTip()


def test_api_delega_para_o_manifesto(monkeypatch):
    from printgest.core.api import Api

    chamadas: list[str] = []
    esperado = {"versao_nova": "0.5.35", "download_url": MANIFESTO["url"]}
    monkeypatch.setattr(
        "printgest.core.atualizacao.verificar",
        lambda versao, estacao=False: chamadas.append((versao, estacao)) or esperado,
    )
    api = Api(base_url="http://daemon.test")
    resultado = api.verificar_atualizacao("0.5.34")
    assert chamadas == [("0.5.34", False)]  # sem API_URL no ambiente: servidor
    assert resultado == esperado


def test_mostrar_atualizacao_sem_dados_nao_cria_banner(app):
    tela = TelaPrincipal(api=object(), usuario={"id": 1, "nome": "Ana", "login": "ana"})
    tela._mostrar_atualizacao(None)
    assert tela._banner_atualizacao is None
    assert not tela._central_notificacoes.tem("atualizacao")


def test_mostrar_atualizacao_reabre_banner_fechado(app):
    tela = TelaPrincipal(api=object(), usuario={"id": 1, "nome": "Ana", "login": "ana"})
    dados = {
        "versao_nova": "0.5.36",
        "data": "2026-11-25",
        "revisoes": [],
        "download_url": MANIFESTO["url"],
    }
    tela._mostrar_atualizacao(dados)
    banner = tela._banner_atualizacao
    banner.esconder()
    assert not banner.esta_visivel()

    tela._mostrar_atualizacao(dados)
    assert tela._banner_atualizacao is banner
    assert banner.esta_visivel()
    # A notificação vive na central única — sem banner solto no layout.
    # A central também guarda os banners de modo leitura e tolerância.
    assert tela._central_notificacoes.obter("atualizacao") is banner


def test_atualizacao_tem_acoes_de_instalar_e_ver(app, monkeypatch):
    tela = TelaPrincipal(api=object(), usuario={"id": 1, "nome": "Ana", "login": "ana"})
    tela._mostrar_atualizacao(
        {
            "versao_nova": "0.5.52",
            "data": "2026-11-28",
            "revisoes": ["Refinamento do estoque"],
            "download_url": MANIFESTO["url"],
            "release_url": MANIFESTO["release_url"],
        }
    )
    banner = tela._central_notificacoes.obter("atualizacao")
    acoes = [a.rotulo for a in banner.notificacao.acoes]
    # "Mais informações" saiu: tinha a mesma ação de "Ver atualização" (0.6.40).
    assert acoes == ["Instalar atualização", "Ver atualização"]
    # "Ver atualização" abre a PÁGINA da release, nunca o .exe direto.
    abrir = next(a for a in banner.notificacao.acoes if a.rotulo == "Ver atualização")
    vistos: list[str] = []
    monkeypatch.setattr(
        "printgest.ui.tela_principal.TelaPrincipal._abrir_release",
        staticmethod(lambda url: vistos.append(url)),
    )
    abrir.callback()
    assert vistos == ["https://github.com/Renan-crs/PrintGest-ERP/releases/tag/v0.5.35"]
    assert banner.notificacao.severidade == "atencao"
    assert "Refinamento do estoque" in banner.notificacao.mensagem


def test_novo_cliente_nao_abre_sslkeylogfile_do_ambiente(monkeypatch):
    """`SSLKEYLOGFILE` inválido não pode quebrar a criação do client."""
    caminho = "\\\\?\\Volume{ba5fbc33-b5dd-4468-b9fb-349269ef43b8}\\virtual_file.log"
    monkeypatch.setenv("SSLKEYLOGFILE", caminho)
    cliente = atualizacao.novo_cliente()
    try:
        assert os.environ["SSLKEYLOGFILE"] == caminho  # restaurado após a criação
    finally:
        cliente.close()


def test_carregar_manifesto_absorve_permissionerror(monkeypatch):
    """Falha ao criar o client vira `None`, nunca exceção na tarefa."""
    def quebra():
        raise PermissionError(13, "Permission denied", "virtual_file.log")

    monkeypatch.setattr(atualizacao, "novo_cliente", quebra)
    assert atualizacao.carregar_manifesto() is None


# --------------------------------------------------------- notificacao beta


def test_beta_nao_notifica():
    """Beta/alpha nunca devem gerar notificacao - apenas para testes controlados."""
    for tipo in ("beta", "alpha", "BETA", "ALPHA"):
        dados = dict(MANIFESTO, tipo=tipo.lower())
        with _cliente(dados) as cliente:
            assert atualizacao.verificar("0.5.34", cliente) is None, f"tipo={tipo}"


def test_release_notifica_normamente():
    """Release com tipo='release' ou sem tipo notifica normalmente."""
    for dado in ({"tipo": "release"}, {}):
        dados = dict(MANIFESTO, **dado)
        with _cliente(dados) as cliente:
            resultado = atualizacao.verificar("0.5.34", cliente)
            assert resultado is not None
            assert resultado["versao_nova"] == "0.5.35"
            assert resultado.get("tipo") == "release"


def test_beta_menor_que_atual_tambem_nao_notifica():
    """Mesmo que beta seja maior, não notifica."""
    dados = dict(MANIFESTO, versao="0.6.0", tipo="beta")
    with _cliente(dados) as cliente:
        assert atualizacao.verificar("0.5.34", cliente) is None
