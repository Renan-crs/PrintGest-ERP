"""Product Tour (F0): âncoras, anel de luz, balão e máquina de passos.

Sem `pytest-qt` no projeto — o padrão é instanciar o widget, rodar o event
loop e inspecionar a árvore de widgets.
"""

from __future__ import annotations

import httpx
import pytest
from printgest.core.api import Api
from printgest.ui.tela_principal import TelaPrincipal
from printgest.ui.tour import Passo, TourController, localizar, marcar
from printgest.ui.tour.baloes import (
    MARGEM_SOMBRA,
    TourBalloon,
    TourSpotlight,
)
from printgest.ui.tour.controlador import TOUR_EXEMPLO
from PySide6.QtCore import QElapsedTimer, QPoint, QRect, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QVBoxLayout, QWidget


def _handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200, json={"data": [], "meta": {"total": 0, "limit": 50, "offset": 0}}
    )


def _principal(app, nivel: str = "admin") -> TelaPrincipal:
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar(
        {
            "token": "tok",
            "usuario": {
                "id": 1,
                "nome": "Ana",
                "login": "ana",
                "nivel_acesso": nivel,
            },
        }
    )
    principal = TelaPrincipal(api, usuario=api.usuario, base_url="127.0.0.1:8765")
    principal.resize(1280, 800)
    principal.show()
    return principal


def _processar(app, ms: int = 120) -> None:
    """Roda o event loop por `ms` milissegundos (o `pumpar` exige condição)."""
    timer = QElapsedTimer()
    timer.start()
    while timer.elapsed() < ms:
        app.processEvents()


# --------------------------------------------------------------------- âncoras


def test_marcar_usa_propriedade_dinamica(app):
    """A âncora é a propriedade dinâmica `tourId` — não o texto nem o QSS."""
    botao = QPushButton("Salvar")
    marcar(botao, "teste-1")
    assert botao.property("tourId") == "teste-1"
    # O `objectName` NÃO é tocado: o QSS casa por ele.
    assert botao.objectName() == ""


def test_localizar_encontra_widget_aninhado(app):
    raiz = QWidget()
    layout = QVBoxLayout(raiz)
    caixa = QWidget()
    layout.addWidget(caixa)
    interno = QVBoxLayout(caixa)
    alvo = QPushButton("Alvo")
    marcar(alvo, "procurado")
    interno.addWidget(alvo)
    raiz.show()

    assert localizar(raiz, "procurado") is alvo
    assert localizar(raiz, "inexistente") is None


def test_atalhos_do_inicio_tem_ancora(app):
    """Os botões reais de acesso rápido são âncoras do tutorial."""
    principal = _principal(app)
    botoes = principal._pagina_inicio.findChildren(QPushButton)
    ancoras = {str(b.property("tourId")) for b in botoes if b.property("tourId")}
    assert "atalho-pdv" in ancoras
    assert "atalho-os" in ancoras
    assert "atalho-cliente" in ancoras


def test_tour_de_exemplo_usa_ancoras_existentes(app):
    """Todo passo do tour aponta para uma âncora que existe de fato.

    É o teste de integridade do conteúdo: se um refactor renomear a âncora,
    o tutorial quebraria em produção — aqui o teste falha antes.
    """
    principal = _principal(app)
    for passo in TOUR_EXEMPLO:
        assert localizar(principal, passo.tour_id) is not None, passo.tour_id


# ------------------------------------------------------------------- spotlight


def test_spotlight_desenha_o_retangulo_do_alvo(app):
    pai = QWidget()
    spotlight = TourSpotlight(pai)
    spotlight.resize(400, 300)
    spotlight.definir_rect(QRect(10, 20, 100, 40))
    assert spotlight.rect_alvo() == QRect(10, 20, 100, 40)
    spotlight.definir_rect(QRect(0, 0, 0, 0))
    assert spotlight.rect_alvo().isEmpty()


def test_spotlight_deixa_o_clique_passar(app):
    """O anel é transparente para o mouse: o clique chega ao botão real."""
    pai = QWidget()
    spotlight = TourSpotlight(pai)
    assert spotlight.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


# ---------------------------------------------------------------------- balão


def test_balao_mostra_texto_e_progresso(app):
    balao = TourBalloon()
    balao.definir_conteudo("Título", "Texto do passo", 0, 3)
    assert "Título" in balao._titulo.text()
    assert "1 de 3" in balao._progresso.text()
    assert balao._btn_anterior.isEnabled() is False
    assert balao._btn_proximo.text() == "Próximo"

    balao.definir_conteudo("Título", "Texto do passo", 2, 3)
    assert "3 de 3" in balao._progresso.text()
    assert balao._btn_proximo.text() == "Concluir"


def test_balao_escolhe_o_lado_que_cabe(app):
    tela = QRect(0, 0, 1920, 1080)
    acima = QRect(800, 40, 120, 32)
    # Muita espaço embaixo → o balão vai abaixo.
    assert TourBalloon.escolher_lado(acima, tela, "auto") == "abaixo"
    # Alvo colado no rodapé → o balão vai acima.
    rodape = QRect(800, 1040, 120, 32)
    assert TourBalloon.escolher_lado(rodape, tela, "auto") == "acima"
    # Lado fixado pelo passo é respeitado.
    assert TourBalloon.escolher_lado(rodape, tela, "direita") == "direita"


def test_balao_fica_dentro_da_tela(app):
    balao = TourBalloon()
    balao.definir_conteudo("T", "Texto", 0, 1)
    balao.adjustSize()
    tela = QRect(0, 0, 1024, 768)
    alvo = QRect(1000, 740, 100, 30)  # cantinho inferior direito
    balao.posicionar(alvo, tela, "abaixo")
    assert balao.x() >= tela.left()
    assert balao.y() >= tela.top()
    assert balao.x() + balao.width() <= tela.right()
    assert balao.y() + balao.height() <= tela.bottom()


def test_balao_reserva_a_faixa_da_seta(app):
    balao = TourBalloon()
    balao.definir_conteudo("T", "Texto", 0, 1)
    for lado in ("acima", "abaixo", "direita", "esquerda"):
        balao.posicionar(QRect(100, 100, 80, 30), QRect(0, 0, 1920, 1080), lado)
        margens = balao.layout().contentsMargins()
        soma = margens.left() + margens.top() + margens.right() + margens.bottom()
        assert soma > 0, lado


@pytest.mark.parametrize(
    ("lado", "alvo"),
    [
        ("abaixo", QRect(700, 300, 120, 32)),
        ("acima", QRect(700, 600, 120, 32)),
        ("direita", QRect(300, 400, 120, 32)),
        ("esquerda", QRect(1200, 400, 120, 32)),
    ],
)
def test_ponta_da_seta_aponta_para_o_alvo(app, lado, alvo):
    """A ponta da seta fica sobre o centro do alvo — é ela que amarra o
    balão ao botão real. Se a seta apontar para o vazio, o balão engana.
    """
    balao = TourBalloon()
    balao.definir_conteudo("T", "Texto", 0, 1)
    balao.posicionar(alvo, QRect(0, 0, 1920, 1080), lado)

    ponta = balao.ponta_da_seta()
    # O eixo principal da seta aponta para o alvo...
    if lado == "abaixo":
        assert ponta.y() > alvo.bottom()
        assert abs(ponta.x() - alvo.center().x()) <= 1
    elif lado == "acima":
        assert ponta.y() < alvo.top()
        assert abs(ponta.x() - alvo.center().x()) <= 1
    elif lado == "direita":
        assert ponta.x() > alvo.right()
        assert abs(ponta.y() - alvo.center().y()) <= 1
    else:
        assert ponta.x() < alvo.left()
        assert abs(ponta.y() - alvo.center().y()) <= 1


def test_balao_tem_sombra_ao_redo_do_cartao(app):
    """Sem margem extra, a sombra do cartão seria cortada pela janela."""
    balao = TourBalloon()
    balao.definir_conteudo("T", "Texto", 0, 1)
    balao.posicionar(QRect(700, 300, 120, 32), QRect(0, 0, 1920, 1080), "abaixo")
    cartao = balao._cartao.geometry()
    assert cartao.left() >= MARGEM_SOMBRA
    assert cartao.top() >= MARGEM_SOMBRA
    assert balao.width() - cartao.right() > MARGEM_SOMBRA


# ----------------------------------------------------------------- controlador


def test_controlador_avanca_entre_os_passos(app):
    principal = _principal(app)
    tour = TourController(principal, TOUR_EXEMPLO, parent=principal)
    tour.iniciar()
    _processar(app)

    assert tour.ativo
    assert tour.indice == 0
    # O anel está sobre o botão real do primeiro passo.
    alvo = localizar(principal, TOUR_EXEMPLO[0].tour_id)
    assert alvo is not None
    esperado = QRect(alvo.mapTo(principal, QPoint(0, 0)), alvo.size())
    assert tour._spotlight.rect_alvo() == esperado

    tour.avancar()
    _processar(app)
    assert tour.indice == 1

    tour.voltar()
    _processar(app)
    assert tour.indice == 0


def test_controlador_conclui_no_ultimo_passo(app):
    principal = _principal(app)
    tour = TourController(principal, TOUR_EXEMPLO, parent=principal)
    concluidos: list[bool] = []
    tour.concluido.connect(lambda: concluidos.append(True))
    tour.iniciar()
    for _ in TOUR_EXEMPLO:
        tour.avancar()
        _processar(app)
    assert concluidos == [True]
    assert tour.ativo is False
    assert tour.indice == -1


def test_controlador_pular_esconde_o_balao(app):
    principal = _principal(app)
    tour = TourController(principal, TOUR_EXEMPLO, parent=principal)
    tour.iniciar()
    _processar(app)
    assert tour._balao.isVisible()
    tour.encerrar()
    _processar(app)
    assert tour.ativo is False
    assert not tour._balao.isVisible()
    assert not tour._spotlight.isVisible()


def test_esc_encerra_o_tutorial(app):
    principal = _principal(app)
    tour = TourController(principal, TOUR_EXEMPLO, parent=principal)
    tour.iniciar()
    _processar(app)
    evento = QKeyEvent(
        QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
    )
    # `sendEvent` passa pelo `notify` do Qt — é lá que os event filters são
    # consultados (chamar `widget.event()` direto pularia o filtro).
    QApplication.sendEvent(principal, evento)
    _processar(app)
    assert tour.ativo is False


def test_passos_sem_alvo_sao_pulados(app):
    """Âncora que não existe não trava o tutorial: o passo é pulado."""
    principal = _principal(app)
    passos = (
        Passo(tour_id="inexistente-1", titulo="Sem alvo", texto="..."),
        Passo(tour_id="atalho-pdv", titulo="PDV", texto="..."),
    )
    tour = TourController(principal, passos, parent=principal)
    tour.iniciar()
    # O tique do controlador roda sozinho; forçamos a espera máxima.
    for _ in range(int(4000 / 50) + 2):
        tour._tick()
    assert tour.indice == 1
    tour.encerrar()


def test_menu_tem_a_entrada_do_tutorial(app):
    principal = _principal(app)
    acoes = [
        acao.text() for menu in principal.findChildren(QMenu) for acao in menu.actions()
    ]
    assert "Tutorial do PrintGest" in acoes


def test_iniciar_tutorial_pela_tela_principal(app):
    principal = _principal(app)
    principal._iniciar_tutorial()
    _processar(app)
    assert principal._tutorial is not None
    assert principal._tutorial.ativo
    principal._tutorial.encerrar()
