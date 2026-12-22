"""Anel de luz e balão flutuante do tutorial (F0).

Duas peças, de naturezas diferentes:

- `TourSpotlight` — **filho** da janela principal. Desenha um anel em volta do
  widget alvo. `WA_TransparentForMouseEvents` faz o clique **atravessar** até o
  botão real: o usuário clica no botão de verdade, não numa cópia.
- `TourBalloon` — janela **top-level** (`Qt.Tool`), para poder flutuar acima
  de diálogos modais. Recebe mouse (botões) mas não rouba o foco
  (`WA_ShowWithoutActivating`), para o app continuar respondendo ao teclado.

A seta do balão é desenhada no balão (não no anel): assim ela acompanha o
card mesmo quando ele é reposicionado.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPolygon
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from printgest.ui.theme import CORES
from printgest.ui.widgets import estado_primario, estado_secundario


def _cor(token_tema: str, chave_legada: str) -> QColor:
    """Cor do tema vigente (manager) com fallback para o tema único legado."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    gerenciador = app.property("themeManager") if app is not None else None
    if gerenciador is not None:
        return gerenciador.color(token_tema)
    return QColor(CORES[chave_legada])


#: Largura do cartão do balão (o conteúdo quebra em ~288 px úteis).
LARGURA_BALAO = 320
#: Distância entre o alvo e a **ponta da seta** (não o cartão).
GAP = 14
#: Faixa reservada para a seta.
TAMANHO_SETA = 10
#: Raio do cartão e do anel.
RAIO = 12
#: Quantas camadas de halo o anel desenha.
ESPESSURA_HALO = 7
#: Margem do anel em relação ao widget alvo.
MARGEM_ALVO = 4
#: Margem em volta do cartão — é onde a sombra é pintada.
MARGEM_SOMBRA = 14
#: Raio da sombra difusa (camadas concêntricas).
SOMBRA_RAIO = 8
#: Deslocamento vertical da sombra (luz vindo de cima).
SOMBRA_OFFSET = 3

LADOS = ("acima", "abaixo", "direita", "esquerda")


def tela_do_alvo(alvo: QRect) -> QRect:
    """Área útil da tela que contém o alvo (multi-monitor)."""
    centro = alvo.center()
    tela = QGuiApplication.screenAt(centro)
    if tela is None:
        tela = QGuiApplication.primaryScreen()
    return tela.availableGeometry() if tela is not None else QRect(0, 0, 1920, 1080)


class TourSpotlight(QWidget):
    """Anel de luz em volta do widget alvo.

    É filho da janela principal (e não top-level) de propósito: assim as
    coordenadas do alvo e do anel estão no mesmo referencial, sem a ambiguidade
    da moldura da janela do sistema.
    """

    def __init__(self, pai: QWidget) -> None:
        super().__init__(pai)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setObjectName("tourSpotlight")
        self._rect = QRect()
        self.hide()

    # ------------------------------------------------------------------ API
    def definir_rect(self, rect: QRect) -> None:
        """Posiciona o anel (coordenadas do pai)."""
        if rect == self._rect:
            return
        self._rect = QRect(rect)
        self.update()

    def rect_alvo(self) -> QRect:
        return QRect(self._rect)

    def esconder(self) -> None:
        self._rect = QRect()
        self.hide()

    # ------------------------------------------------------------- pintura
    def paintEvent(self, evento) -> None:
        if self._rect.isEmpty():
            return
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        alvo = QRect(self._rect).adjusted(
            -MARGEM_ALVO, -MARGEM_ALVO, MARGEM_ALVO, MARGEM_ALVO
        )
        pintor.setBrush(Qt.BrushStyle.NoBrush)
        # Halo: camadas concêntricas com opacidade decrescente — o alvo "acende"
        # sem escurecer o resto da tela (o app continua legível).
        cor = _cor("primary", "primary")
        for camada in range(ESPESSURA_HALO, 0, -1):
            tom = QColor(cor)
            tom.setAlpha(int(78 * (1 - camada / (ESPESSURA_HALO + 1))))
            pintor.setPen(QPen(tom, 2))
            pintor.drawRoundedRect(
                alvo.adjusted(-camada, -camada, camada, camada),
                RAIO + camada,
                RAIO + camada,
            )
        # Anel principal.
        pintor.setPen(QPen(QColor(cor), 2))
        pintor.drawRoundedRect(alvo, RAIO, RAIO)


class TourBalloon(QWidget):
    """Balão flutuante: título, texto, progresso e botões."""

    anterior = Signal()
    proximo = Signal()
    pular = Signal()

    def __init__(self, pai: QWidget | None = None) -> None:
        super().__init__(pai)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName("tourBalao")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._lado = "abaixo"
        self._centro_alvo_x = 0
        self._centro_alvo_y = 0
        self.hide()

        externo = QVBoxLayout(self)
        externo.setContentsMargins(0, 0, 0, 0)
        externo.setSpacing(0)

        self._cartao = QWidget(self)
        self._cartao.setObjectName("tourBalaoCartao")
        cartao = QVBoxLayout(self._cartao)
        cartao.setContentsMargins(16, 14, 16, 12)
        cartao.setSpacing(8)

        self._titulo = QLabel("")
        self._titulo.setObjectName("tourBalaoTitulo")
        self._titulo.setWordWrap(True)
        cartao.addWidget(self._titulo)

        self._texto = QLabel("")
        self._texto.setObjectName("tourBalaoTexto")
        self._texto.setWordWrap(True)
        self._texto.setTextFormat(Qt.TextFormat.RichText)
        cartao.addWidget(self._texto)

        rodape = QHBoxLayout()
        rodape.setSpacing(8)
        self._progresso = QLabel("")
        self._progresso.setObjectName("tourBalaoProgresso")
        rodape.addWidget(self._progresso)
        rodape.addStretch(1)

        self._btn_anterior = QPushButton("Anterior")
        estado_secundario(self._btn_anterior)
        self._btn_anterior.clicked.connect(self.anterior)
        rodape.addWidget(self._btn_anterior)

        self._btn_proximo = QPushButton("Próximo")
        estado_primario(self._btn_proximo)
        self._btn_proximo.clicked.connect(self.proximo)
        rodape.addWidget(self._btn_proximo)

        self._btn_pular = QPushButton("Pular")
        estado_secundario(self._btn_pular)
        self._btn_pular.clicked.connect(self.pular)
        rodape.addWidget(self._btn_pular)

        cartao.addLayout(rodape)
        externo.addWidget(self._cartao)
        self._cartao.setFixedWidth(LARGURA_BALAO)

    # ------------------------------------------------------------------ API
    def definir_conteudo(
        self, titulo: str, texto: str, indice: int, total: int
    ) -> None:
        """Preenche o balão e ajusta os botões ao estado do passo."""
        self._titulo.setText(titulo)
        self._texto.setText(texto)
        self._progresso.setText(f"{indice + 1} de {total}")
        self._btn_anterior.setEnabled(indice > 0)
        self._btn_proximo.setText("Concluir" if indice >= total - 1 else "Próximo")

    @staticmethod
    def escolher_lado(
        alvo: QRect,
        tela: QRect,
        preferencia: str = "auto",
        tamanho: QRect | None = None,
    ) -> str:
        """Lado onde o balão cabe melhor.

        `preferencia` fixa o lado quando o passo manda ("auto" = escolher).
        """
        if preferencia in LADOS:
            return preferencia
        dim = tamanho or QRect(0, 0, LARGURA_BALAO, 160)
        if alvo.bottom() + GAP + dim.height() <= tela.bottom():
            return "abaixo"
        if alvo.top() - GAP - dim.height() >= tela.top():
            return "acima"
        if alvo.right() + GAP + dim.width() <= tela.right():
            return "direita"
        return "esquerda"

    def posicionar(self, alvo: QRect, tela: QRect, lado: str) -> None:
        """Coloca o balão ao lado do alvo, dentro da área da tela.

        A **ponta da seta** fica a `GAP` do alvo; o cartão é o que fica
        afastado (a margem da sombra empurra o cartão para dentro).
        """
        self._lado = lado if lado in LADOS else "abaixo"
        self._centro_alvo_x = alvo.center().x()
        self._centro_alvo_y = alvo.center().y()
        self._ajustar_margens()
        # `adjustSize` é o nome do Qt (o resto do arquivo é em português).
        self.adjustSize()
        largura, altura = self.width(), self.height()
        m = MARGEM_SOMBRA

        if self._lado == "abaixo":
            # Seta aponta para cima: a ponta fica em `y = m` do balão.
            x = self._centro_alvo_x - largura // 2
            y = alvo.bottom() + GAP - m
        elif self._lado == "acima":
            # Seta aponta para baixo: a ponta fica na base do balão.
            x = self._centro_alvo_x - largura // 2
            y = alvo.top() - GAP - altura + m
        elif self._lado == "direita":
            # Seta aponta para a esquerda: a ponta fica em `x = m` do balão.
            x = alvo.right() + GAP - m
            y = self._centro_alvo_y - altura // 2
        else:
            # Seta aponta para a direita: a ponta fica na base do balão.
            x = alvo.left() - GAP - largura + m
            y = self._centro_alvo_y - altura // 2

        # Nunca sai da tela: o balão é a única coisa que o usuário precisa ler.
        x = max(tela.left(), min(x, tela.right() - largura))
        y = max(tela.top(), min(y, tela.bottom() - altura))
        self.move(x, y)
        self.update()

    def _ajustar_margens(self) -> None:
        """Reserva a faixa da seta no lado que aponta para o alvo.

        Em volta do cartão sobra `MARGEM_SOMBRA` (para a sombra) e, no lado da
        seta, `TAMANHO_SETA` a mais — a seta é desenhada nessa faixa.
        """
        layout = self.layout()
        if layout is None:
            return
        m = MARGEM_SOMBRA
        s = TAMANHO_SETA
        if self._lado == "abaixo":
            layout.setContentsMargins(m, m + s, m, m)
        elif self._lado == "acima":
            layout.setContentsMargins(m, m, m, m + s)
        elif self._lado == "direita":
            layout.setContentsMargins(m + s, m, m, m)
        else:
            layout.setContentsMargins(m, m, m + s, m)

    def esconder(self) -> None:
        self.hide()

    # ------------------------------------------------------------- pintura
    def paintEvent(self, evento) -> None:
        cartao = self._cartao.geometry()
        if cartao.isEmpty():
            return
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        preenchimento = _cor("surface", "surface")
        contorno = _cor("borda_forte", "borda-forte")

        # 1) Sombra difusa do cartão — sem ela o balão branco "gruda" no
        #    fundo branco da janela e some. Camadas concêntricas, deslocadas
        #    para baixo (luz vinda de cima).
        sombra = QColor(0, 0, 0)
        pintor.setPen(Qt.PenStyle.NoPen)
        for camada in range(SOMBRA_RAIO, 0, -1):
            sombra.setAlpha(int(20 * (1 - camada / (SOMBRA_RAIO + 1))))
            pintor.setBrush(sombra)
            pintor.drawRoundedRect(
                cartao.adjusted(
                    -camada,
                    SOMBRA_OFFSET - camada,
                    camada,
                    SOMBRA_OFFSET + camada,
                ),
                RAIO + camada,
                RAIO + camada,
            )

        # 2) Seta — mesma cor do cartão, mas com o contorno mais firme: é ela
        #    que amarra o balão ao botão real. A ponta fica a `GAP` do alvo.
        pintor.setPen(QPen(contorno, 1))
        pintor.setBrush(preenchimento)
        m = MARGEM_SOMBRA

        if self._lado == "abaixo":
            x = self._centro_alvo_x - self.x()
            x = max(cartao.left() + 16, min(x, cartao.right() - 16))
            pontos = QPolygon(
                [
                    QPoint(x, m),
                    QPoint(x - 7, cartao.top()),
                    QPoint(x + 7, cartao.top()),
                ]
            )
        elif self._lado == "acima":
            x = self._centro_alvo_x - self.x()
            x = max(cartao.left() + 16, min(x, cartao.right() - 16))
            pontos = QPolygon(
                [
                    QPoint(x, self.height() - m),
                    QPoint(x - 7, cartao.bottom()),
                    QPoint(x + 7, cartao.bottom()),
                ]
            )
        elif self._lado == "direita":
            y = self._centro_alvo_y - self.y()
            y = max(cartao.top() + 16, min(y, cartao.bottom() - 16))
            pontos = QPolygon(
                [
                    QPoint(m, y),
                    QPoint(cartao.left(), y - 7),
                    QPoint(cartao.left(), y + 7),
                ]
            )
        else:
            y = self._centro_alvo_y - self.y()
            y = max(cartao.top() + 16, min(y, cartao.bottom() - 16))
            pontos = QPolygon(
                [
                    QPoint(self.width() - m, y),
                    QPoint(cartao.right(), y - 7),
                    QPoint(cartao.right(), y + 7),
                ]
            )
        pintor.drawPolygon(pontos)

    # ------------------------------------------------------------- helpers
    def ponta_da_seta(self) -> QPoint:
        """Ponta da seta em coordenadas globais (diagnóstico/teste).

        É o ponto que "aponta" para o botão real — precisa ficar sobre o
        alvo, senão o balão parece apontar para o vazio.
        """
        m = MARGEM_SOMBRA
        if self._lado == "abaixo":
            local = QPoint(self._centro_alvo_x - self.x(), m)
        elif self._lado == "acima":
            local = QPoint(self._centro_alvo_x - self.x(), self.height() - m)
        elif self._lado == "direita":
            local = QPoint(m, self._centro_alvo_y - self.y())
        else:
            local = QPoint(self.width() - m, self._centro_alvo_y - self.y())
        return self.mapToGlobal(local)

    def botao_proximo(self) -> QPushButton:
        return self._btn_proximo

    def botao_anterior(self) -> QPushButton:
        return self._btn_anterior

    def botao_pular(self) -> QPushButton:
        return self._btn_pular

    def tamanho_utilizado(self) -> QRect:
        """Retângulo do cartão em coordenadas globais (diagnóstico/teste)."""
        return QRect(self._cartao.mapToGlobal(QPoint(0, 0)), self._cartao.size())


__all__ = [
    "ESPESSURA_HALO",
    "GAP",
    "LADOS",
    "LARGURA_BALAO",
    "MARGEM_ALVO",
    "MARGEM_SOMBRA",
    "RAIO",
    "SOMBRA_OFFSET",
    "SOMBRA_RAIO",
    "TAMANHO_SETA",
    "TourBalloon",
    "TourSpotlight",
    "tela_do_alvo",
]
