"""Componentes reutilizáveis das telas 1.x (login, ativação, modo leitura)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

_ASSETS = Path(__file__).resolve().parent / "assets"

# Marca oficial (out/2026): símbolo "mira" em vetorial. O SVG em assets/ é a
# fonte; o mesmo traço abaixo é o fallback desenhado em código quando o plugin
# de SVG não está disponível.
_MARCA_TRACO = "#0F1B2D"  # navy do símbolo
_MARCA_PONTO = "#1166D6"  # azul do ponto central


def cor_tema(token: str, legado: str | QColor) -> QColor:
    """Cor de `token` no tema vigente (manager do app), com fallback legado.

    Fonte única para desenho manual (QPainter, ForegroundRole, paletas):
    usa a propriedade `themeManager` do QApplication quando presente e cai
    para o hexadecimal legado (tema claro único) fora dela (testes/dev).
    """
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    gerenciador = app.property("themeManager") if app is not None else None
    if gerenciador is not None:
        return gerenciador.color(token)
    return QColor(legado)


def icone_linha(tipo: str, tamanho: int = 20) -> QIcon:
    """Ícone de linha (grade 64) na cor do tema vigente — nunca emoji/hex fixo.

    Desenhado em código (sem asset) para acompanhar Claro/Escuro: ao trocar
    o tema, quem detém o botão deve recriar o ícone (ver TelaPrincipal).
    Tipo desconhecido cai num ponto central (nunca um glifo faltante).
    """
    pm = QPixmap(tamanho * 2, tamanho * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale((tamanho * 2) / 64.0, (tamanho * 2) / 64.0)
    caneta = QPen(cor_tema("texto_muted", "#6E6E73"), 3.6)
    caneta.setCapStyle(Qt.PenCapStyle.RoundCap)
    caneta.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(caneta)
    p.setBrush(Qt.BrushStyle.NoBrush)

    def linha(*pontos):
        caminho = QPainterPath()
        caminho.moveTo(*pontos[0])
        for ponto in pontos[1:]:
            caminho.lineTo(*ponto)
        p.drawPath(caminho)

    def circulo(cx, cy, r, preenchido=False):
        if preenchido:
            p.setBrush(caneta.color())
        p.drawEllipse(QRectF(cx - r, cy - r, 2 * r, 2 * r))
        if preenchido:
            p.setBrush(Qt.BrushStyle.NoBrush)

    if tipo == "sino":
        circulo(32, 13, 3.4)
        caminho = QPainterPath()
        caminho.moveTo(20, 44)
        caminho.lineTo(18, 40)
        caminho.cubicTo(19, 30, 20, 22, 32, 22)
        caminho.cubicTo(44, 22, 45, 30, 46, 40)
        caminho.lineTo(44, 44)
        p.drawPath(caminho)
        linha((14, 44), (50, 44))
        circulo(32, 51, 3.2, preenchido=True)
    elif tipo == "engrenagem":
        circulo(32, 32, 9)
        for graus in range(0, 360, 60):
            p.save()
            p.translate(32, 32)
            p.rotate(graus)
            p.drawRoundedRect(-3.4, -27, 6.8, 11, 2, 2)
            p.restore()
    elif tipo == "casa":
        linha((12, 32), (32, 14), (52, 32))
        linha((19, 27), (19, 50), (45, 50), (45, 27))
        linha((27, 50), (27, 38), (37, 38), (37, 50))
    elif tipo == "carrinho":
        linha((8, 14), (16, 14), (21, 38), (47, 38), (51, 20), (15, 20))
        circulo(24, 48, 3.4, preenchido=True)
        circulo(43, 48, 3.4, preenchido=True)
    elif tipo == "documento":
        p.drawRoundedRect(18, 10, 28, 44, 4, 4)
        linha((25, 23), (39, 23))
        linha((25, 32), (39, 32))
        linha((25, 41), (34, 41))
    elif tipo == "kanban":
        for x, h in ((12, 26), (27, 38), (42, 20)):
            p.drawRoundedRect(x, 12, 10, h, 3, 3)
    elif tipo == "calendario":
        p.drawRoundedRect(12, 16, 40, 36, 4, 4)
        linha((12, 25), (52, 25))
        linha((22, 10), (22, 20))
        linha((42, 10), (42, 20))
    elif tipo == "usuarios":
        circulo(32, 22, 7.5)
        caminho = QPainterPath()
        caminho.moveTo(17, 49)
        caminho.cubicTo(19, 38, 45, 38, 47, 49)
        p.drawPath(caminho)
    elif tipo == "caminhao":
        p.drawRect(10, 24, 26, 20)
        linha((36, 30), (47, 30), (53, 38), (53, 44), (36, 44))
        circulo(20, 48, 3.6, preenchido=True)
        circulo(44, 48, 3.6, preenchido=True)
    elif tipo == "caixa":
        linha((32, 12), (52, 22), (52, 42), (32, 52), (12, 42), (12, 22), (32, 12))
        linha((12, 22), (32, 32), (52, 22))
        linha((32, 32), (32, 52))
    elif tipo == "chave":
        circulo(39, 23, 8.5)
        linha((33, 29), (17, 45))
        linha((23, 39), (29, 33))
        linha((18, 44), (24, 38))
    elif tipo == "etiqueta":
        linha((13, 13), (34, 13), (52, 31), (30, 53), (13, 36), (13, 13))
        circulo(23, 23, 2.8, preenchido=True)
    elif tipo == "cracha":
        p.drawRoundedRect(18, 12, 28, 40, 4, 4)
        circulo(32, 27, 5.5)
        linha((24, 44), (40, 44))
    elif tipo == "dinheiro":
        p.drawRoundedRect(11, 20, 42, 24, 4, 4)
        circulo(32, 32, 7)
    elif tipo == "recibo":
        linha(
            (20, 10),
            (44, 10),
            (44, 50),
            (39, 45),
            (34, 50),
            (29, 45),
            (24, 50),
            (20, 45),
            (20, 10),
        )
        linha((26, 22), (38, 22))
        linha((26, 31), (38, 31))
    elif tipo == "grafico":
        linha((13, 10), (13, 52), (53, 52))
        for x, h in ((22, 16), (33, 26), (44, 12)):
            p.drawRect(x, 52 - h, 7, h)
    else:
        circulo(32, 32, 6, preenchido=True)
    p.end()
    return QIcon(pm)


def marca_printgest(tamanho: int = 44) -> QLabel:
    """Símbolo oficial do produto (SVG vetorial, fallback desenhada em código).

    Decorativa (A7): `accessibleName` vazio — leitores de tela ignoram.
    """
    caminho = _ASSETS / "printgest-simbolo.svg"
    pm = QIcon(str(caminho)).pixmap(tamanho, tamanho)
    if pm.isNull():  # plugin de SVG ausente: desenha a mira em código
        pm = QPixmap(tamanho, tamanho)
        escala = tamanho / 64.0
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.scale(escala, escala)
        caneta = QPen(cor_tema("texto", _MARCA_TRACO), 4)
        caneta.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(caneta)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(17, 17, 30, 30)  # círculo (centro 32,32 r15)
        for linha in (
            QRectF(30, 4, 4, 18),
            QRectF(30, 42, 4, 18),
            QRectF(4, 30, 18, 4),
            QRectF(42, 30, 18, 4),
        ):
            p.drawRoundedRect(linha, 2, 2)  # retículas com pontas arredondadas
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(cor_tema("primary", _MARCA_PONTO))
        p.drawEllipse(28, 28, 8, 8)  # ponto central
        p.end()
    lbl = QLabel()
    lbl.setPixmap(pm)
    lbl.setFixedSize(tamanho, tamanho)
    lbl.setAccessibleName("")
    return lbl


def icone_printgest() -> QIcon:
    """Ícone das janelas (taskbar/barra de título) por papel.

    Servidor: quadrado azul (`printgest-icone.svg`). Estação: tile escuro
    (`printgest-estacao-icone.svg`) — ÚNICO ponto visual da estação com o
    ícone próprio (desktop/taskbar); setup e telas mantêm a marca padrão.
    Import preguiçoso: `core.api` não pode entrar no import de módulo daqui.
    """
    from printgest.core.api import modo_estacao

    nome = "printgest-estacao-icone.svg" if modo_estacao() else "printgest-icone.svg"
    return QIcon(str(_ASSETS / nome))


def aplicar_estilo(widget: QWidget) -> None:
    """Recompila o QSS de `widget` após mudanças de propriedade dinâmica."""
    estilo = widget.style()
    estilo.unpolish(widget)
    estilo.polish(widget)


# =============================================================================
# Helpers para estados visuais (refatoração de repetição de setProperty)
# =============================================================================


def aplicar_estado(widget: QWidget, tipo: str) -> None:
    """Aplica propriedade de estado e recompila o estilo.

    Tipos comuns: 'success', 'error', 'atencao', 'muted', 'primary',
                  'secondary', 'danger', 'ghost', 'subtitulo', 'painelDia'

    Uso: aplicar_estado(self._lbl_estoque, 'atencao')
    """
    widget.setProperty("role", tipo)
    aplicar_estilo(widget)


def estado_sucesso(widget: QWidget) -> None:
    """Estado verde/sucesso."""
    aplicar_estado(widget, "success")


def estado_erro(widget: QWidget) -> None:
    """Estado vermelho/erro."""
    aplicar_estado(widget, "error")


def estado_atencao(widget: QWidget) -> None:
    """Estado amarelo/atencao."""
    aplicar_estado(widget, "atencao")


def estado_muted(widget: QWidget) -> None:
    """Estado cinza/desativado/talvez."""
    aplicar_estado(widget, "muted")


def estado_danger(widget: QWidget) -> None:
    """Estado perigo/danger."""
    aplicar_estado(widget, "danger")


def estado_ghost(widget: QWidget) -> None:
    """Estado ghost (botao secundario/transparente)."""
    aplicar_estado(widget, "ghost")


def estado_subtitulo(widget: QWidget) -> None:
    """Estado subtitle/label secundario."""
    aplicar_estado(widget, "subtitulo")


def estado_secundario(widget: QWidget) -> None:
    """Estado secundario (botao/eticheta não primaria)."""
    aplicar_estado(widget, "secondary")


def estado_primario(widget: QWidget) -> None:
    """Estado primario (botao/eticheta principal)."""
    aplicar_estado(widget, "primary")


def botao_com_atalho(
    texto: str, atalho: str = "", role: str = ""
) -> tuple[QWidget, QPushButton]:
    """Botão com hint de teclado ao lado (padrão dos mockups Fluent)."""
    caixa = QWidget()
    caixa.setObjectName("botaoKbd")
    layout = QHBoxLayout(caixa)
    layout.setContentsMargins(4, 4, 4, 4)
    layout.setSpacing(6)

    botao = QPushButton(texto)
    if role:
        botao.setProperty("role", role)

    if atalho:
        chave = QLabel(atalho)
        chave.setProperty("kbdHint", "true")
        chave.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chave.setFixedHeight(18)
        layout.addWidget(botao, 1)
        layout.addWidget(chave, 0, Qt.AlignmentFlag.AlignRight)
    else:
        layout.addWidget(botao)
    return caixa, botao


def badge(texto: str, estilo: str = "") -> QLabel:
    """Pílula de status estilo mockup (ex.: Tolerância Offline: 72 Horas)."""
    lbl = QLabel(texto)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setProperty("badge", "true")
    if estilo:
        lbl.setProperty("badgeStyle", estilo)
    return lbl


def formatar_datahora(valor: object) -> str:
    """ISO-8601 (com ou sem fuso) do daemon → `dd/mm/aaaa hh:mm` (vazia se nulo)."""
    if not valor:
        return ""
    try:
        momento = datetime.fromisoformat(str(valor))
    except ValueError:
        return str(valor)
    return momento.strftime("%d/%m/%Y %H:%M")


class EtiquetaQuebra(QLabel):
    """QLabel com quebra que nunca é comprimida abaixo do texto (A2).

    O `heightForWidth` do QLabel é ignorado por alguns arranjos de layout —
    o resultado é texto cortado na vertical. Aqui o `minimumHeight` vira o
    piso real da altura necessária, recalculado a cada redimensionamento.
    """

    def __init__(self, texto: str = "", parent: QWidget | None = None) -> None:
        super().__init__(texto, parent)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

    def resizeEvent(self, evento) -> None:
        super().resizeEvent(evento)
        largura = max(self.width(), 1)
        necessaria = self.heightForWidth(largura)
        if necessaria <= 0:
            necessaria = self.sizeHint().height()
        self.setMinimumHeight(max(necessaria, self.sizeHint().height()))


class ElideLabel(QLabel):
    """`QLabel` de uma linha que elide o texto quando não couber.

    O texto completo permanece acessível por `text()` e vira tooltip — o
    desenho (paintEvent) é que encurta visualmente. Assim nenhum rótulo do
    dashboard é cortado sem uma forma de ler o valor inteiro.
    """

    def __init__(self, texto: str = "", parent: QWidget | None = None) -> None:
        super().__init__(texto, parent)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self) -> QSize:
        # Não impõe a largura do texto: o rótulo pode encolher (elide) para
        # liberar espaço em telas estreitas, sem travar o layout.
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, evento) -> None:
        painter = QPainter(self)
        metrics = self.fontMetrics()
        elidido = metrics.elidedText(
            self.text(), Qt.TextElideMode.ElideRight, max(0, self.width())
        )
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.rect(), int(self.alignment()), elidido)

    def resizeEvent(self, evento) -> None:
        super().resizeEvent(evento)
        self._atualizar_tooltip()

    def _atualizar_tooltip(self) -> None:
        completo = self.text()
        cabe = self.fontMetrics().horizontalAdvance(completo) <= max(0, self.width())
        self.setToolTip("" if cabe else completo)


class ConteudoRolavel(QWidget):
    """Conteúdo de `QScrollArea` que nunca força o tamanho da janela.

    Sem isso, o conteúdo do Início (vários cards empilhados) tem `minimumSizeHint`
    alto e, em 1024x768 @125%, a janela crescia para ~925px físicos em vez de
    rolar internamente (P3/DPI).
    """

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0)


class PilhaResponsiva(QStackedWidget):
    """Pilha que não deixa páginas ocultas forçarem a largura da janela.

    O `QStackedLayout` calcula o `minimumSizeHint` como o MAIOR entre todas as
    páginas. Na prática, abrir o Histórico do PDV (grade larga) fazia a janela
    inteira saltar para ~2096px mesmo na visão "Nova venda". As páginas já têm
    seus próprios scroll areas; devolver `QSize(0, 0)` mantém a janela no
    tamanho escolhido pelo operador (P3 / 1024x768).
    """

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0)


class FlowLayout(QLayout):
    """Layout que dispõe os itens em linhas e reflui quando a largura muda.

    Usado no grid de KPIs do Início: em janelas estreitas os cartões descem de
    linha em vez de serem espremidos (evita truncamento).
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        margem: int = 0,
        espaco_h: int = 12,
        espaco_v: int = 12,
    ) -> None:
        super().__init__(parent)
        self._itens: list = []
        self._espaco_h = espaco_h
        self._espaco_v = espaco_v
        self.setContentsMargins(margem, margem, margem, margem)

    def addItem(self, item) -> None:
        self._itens.append(item)

    def count(self) -> int:
        return len(self._itens)

    def itemAt(self, indice: int):
        if 0 <= indice < len(self._itens):
            return self._itens[indice]
        return None

    def takeAt(self, indice: int):
        if 0 <= indice < len(self._itens):
            return self._itens.pop(indice)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, largura: int) -> int:
        return self._dispor(QRect(0, 0, largura, 0), aplicar=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._dispor(rect, aplicar=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        tamanho = QSize()
        for item in self._itens:
            tamanho = tamanho.expandedTo(item.minimumSize())
        margens = self.contentsMargins()
        tamanho += QSize(
            margens.left() + margens.right(), margens.top() + margens.bottom()
        )
        return tamanho

    def _dispor(self, rect: QRect, aplicar: bool) -> int:
        margens = self.contentsMargins()
        x = rect.x() + margens.left()
        y = rect.y() + margens.top()
        limite = rect.right() - margens.right()
        altura_linha = 0
        for item in self._itens:
            hint = item.sizeHint()
            if altura_linha and x + hint.width() > limite:
                x = rect.x() + margens.left()
                y += altura_linha + self._espaco_v
                altura_linha = 0
            if aplicar:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._espaco_h
            altura_linha = max(altura_linha, hint.height())
        return y + altura_linha + margens.bottom() - rect.y()


# =============================================================================
# Skeleton de carregamento
# =============================================================================
# Barras cinza-claras com brilho deslizante, pintadas sobre o contêiner (card
# ou viewport da tabela) enquanto os dados chegam do banco/daemon. O fundo é
# transparente: o skeleton não esconde a estrutura, ele a ANTICIPA. Com a
# preferência "reduzir animações" do Windows, as barras ficam estáticas.

_COR_BARRA = "#E9E9EE"
_COR_BRILHO = QColor(255, 255, 255, 160)


def animacoes_habilitadas() -> bool:
    """Mesma preferência do Windows respeitada pela tela de ativação (D7)."""
    try:
        import ctypes
        from ctypes import wintypes

        ligado = wintypes.BOOL()
        ok = ctypes.windll.user32.SystemParametersInfoW(
            0x1042,
            0,
            ctypes.byref(ligado),
            0,  # SPI_GETCLIENTAREAANIMATION
        )
        return bool(ok and ligado.value)
    except Exception:
        return True


class SkeletonBase(QWidget):
    """Blocos de carregamento com brilho animado, sobre um widget-pai.

    A geometria acompanha o pai (event filter de resize) e `mostrar()`/
    `ocultar()` controlam a exibição. Subclasses definem as barras em
    `_especificar()` como retângulos absolutos `(x, y, w, h)`.
    """

    def __init__(self, pai: QWidget) -> None:
        super().__init__(pai)
        self._pai = pai
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        pai.installEventFilter(self)
        self._fase = 0.0
        self._animacao = QVariantAnimation(self)
        self._animacao.setStartValue(0.0)
        self._animacao.setEndValue(1.0)
        self._animacao.setDuration(1400)
        self._animacao.setLoopCount(-1)
        self._animacao.valueChanged.connect(self._fase_mudou)
        if animacoes_habilitadas():
            self._animacao.start()

    # ------------------------------------------------------------- controle

    def eventFilter(self, obj, evento):
        if obj is self._pai and evento.type() == QEvent.Type.Resize:
            self.setGeometry(self._pai.rect())
        return False

    def mostrar(self) -> None:
        self.setGeometry(self._pai.rect())
        self.show()
        self.raise_()

    def ocultar(self) -> None:
        self.hide()

    # -------------------------------------------------------------- pintura

    def _especificar(self) -> list[tuple[float, float, float, float]]:
        """Retângulos das barras em pixels absolutos (x, y, w, h)."""
        raise NotImplementedError

    def _fase_mudou(self, valor) -> None:
        self._fase = float(valor)
        self.update()

    def paintEvent(self, evento) -> None:
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pintor.setPen(Qt.PenStyle.NoPen)
        barras = self._especificar()
        pintor.setBrush(cor_tema("surface_muted", _COR_BARRA))
        caminho = QPainterPath()
        for x, y, largura, altura in barras:
            rect = QRectF(x, y, max(largura, 4), altura)
            caminho.addRoundedRect(rect, 3, 3)
            pintor.drawRoundedRect(rect, 3, 3)
        # Brilho: faixa vertical que varre o widget, clipada às barras — o
        # movimento fica no material, sem lavar o contêiner atrás.
        if self._animacao.state() == QVariantAnimation.State.Running:
            base = max(self.width() - 1, 1)
            largura_brilho = max(base * 0.35, 60)
            posicao = self._fase * (base + largura_brilho) - largura_brilho
            gradiente = QLinearGradient(posicao, 0, posicao + largura_brilho, 0)
            gradiente.setColorAt(0.0, QColor(255, 255, 255, 0))
            gradiente.setColorAt(0.5, _COR_BRILHO)
            gradiente.setColorAt(1.0, QColor(255, 255, 255, 0))
            pintor.save()
            pintor.setClipPath(caminho)
            pintor.fillRect(self.rect(), gradiente)
            pintor.restore()


class SkeletonTabela(SkeletonBase):
    """Linhas de skeleton sobre uma tabela/lista (padrão das listagens)."""

    _ALTURA_LINHA = 30
    _ALTURA_BARRA = 14

    def __init__(self, pai: QWidget, linhas: int | None = None) -> None:
        self._linhas_fixas = linhas
        super().__init__(pai)

    def _especificar(self) -> list[tuple[float, float, float, float]]:
        total = self.height()
        if self._linhas_fixas is not None:
            quantidade = self._linhas_fixas
        else:
            quantidade = max(1, total // (self._ALTURA_LINHA + 2))
        barras: list[tuple[float, float, float, float]] = []
        for indice in range(quantidade):
            y = 4 + indice * (self._ALTURA_LINHA + 2)
            if y + self._ALTURA_BARRA > total:
                break
            largura = self.width()
            # Imita o desenho da listagem: nº pequeno, descrição longa,
            # duas colunas medianas — mesma leitura da tabela real.
            barras.extend(
                [
                    (largura * 0.03, y, largura * 0.06, self._ALTURA_BARRA),
                    (largura * 0.12, y, largura * 0.40, self._ALTURA_BARRA),
                    (largura * 0.55, y, largura * 0.14, self._ALTURA_BARRA),
                    (largura * 0.72, y, largura * 0.12, self._ALTURA_BARRA),
                ]
            )
        return barras


class SkeletonCartao(SkeletonBase):
    """Skeleton de card de dado (título, valor e subtexto) do dashboard."""

    def _especificar(self) -> list[tuple[float, float, float, float]]:
        margem_x, margem_y = 14, 12
        largura = max(self.width() - margem_x * 2, 40)
        topo = margem_y
        return [
            (margem_x, topo, largura * 0.40, 10),  # título
            (margem_x, topo + 18, largura * 0.70, 20),  # valor
            (margem_x, topo + 46, largura * 0.52, 10),  # subtexto
        ]
