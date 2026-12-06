"""Controlador do tutorial — a máquina de passos (F0).

O controlador é o único que sabe *quando* o balão se move. Ele:

1. resolve a âncora do passo (`tourId`) **a cada tique** — o alvo pode ter
   sido recriado (as sub-abas derrubam e reconstroem a página) e o tutorial
   precisa acompanhar, não travar;
2. mantém o anel de luz sobre o widget e o balão ao lado dele;
3. avança/retrocede/pula entre os passos.

O conteúdo do tour é uma lista de `Passo`. No F0 o conteúdo é *hardcoded*
(`TOUR_EXEMPLO`); a fase F1 troca essa lista por um JSON declarativo — o
motor não muda.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import QWidget

from printgest.ui.tour.ancoras import localizar
from printgest.ui.tour.baloes import TourBalloon, TourSpotlight, tela_do_alvo

#: De quanto em quanto tempo o alvo é re-resolvido e reposicionado (ms).
INTERVALO_MS = 50
#: Quanto tempo se espera o alvo aparecer antes de pular o passo (ms).
TEMPO_MAXIMO_SEM_ALVO_MS = 4000


@dataclass(frozen=True)
class Passo:
    """Um passo do tutorial.

    `tour_id` é a âncora (`tourId`) do widget destacado. `lado` fixa onde o
    balão fica ("acima", "abaixo", "direita", "esquerda"); "auto" escolhe o
    lado que couber na tela.
    """

    tour_id: str
    titulo: str
    texto: str
    lado: str = "auto"


class TourController(QObject):
    """Conduz o tutorial: resolve o alvo, posiciona o balão, troca os passos."""

    concluido = Signal()
    cancelado = Signal()

    def __init__(
        self,
        janela: QWidget,
        passos: Sequence[Passo],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent or janela)
        self._janela = janela
        self._passos = list(passos)
        self._indice = -1
        self._lado_atual: str | None = None
        self._sem_alvo_ms = 0
        self._ativo = False

        self._spotlight = TourSpotlight(janela)
        self._balao = TourBalloon(janela)
        self._balao.anterior.connect(self.voltar)
        self._balao.proximo.connect(self.avancar)
        self._balao.pular.connect(self.encerrar)

        self._timer = QTimer(self)
        self._timer.setInterval(INTERVALO_MS)
        self._timer.timeout.connect(self._tick)
        janela.installEventFilter(self)

    # ------------------------------------------------------------------ API
    @property
    def ativo(self) -> bool:
        return self._ativo

    @property
    def indice(self) -> int:
        """Índice do passo atual (-1 quando o tutorial não está rodando)."""
        return self._indice

    @property
    def total(self) -> int:
        return len(self._passos)

    def iniciar(self) -> None:
        """Começa (ou reinicia) o tutorial."""
        if not self._passos:
            return
        self._indice = 0
        self._ativo = True
        self._lado_atual = None
        self._aplicar_passo()
        self._timer.start()

    def avancar(self) -> None:
        """Próximo passo — ou conclui o tutorial no último."""
        if not self._ativo:
            return
        if self._indice >= len(self._passos) - 1:
            self._encerrar(concluido=True)
            return
        self._indice += 1
        self._lado_atual = None
        self._aplicar_passo()

    def voltar(self) -> None:
        """Passo anterior."""
        if not self._ativo or self._indice <= 0:
            return
        self._indice -= 1
        self._lado_atual = None
        self._aplicar_passo()

    def encerrar(self) -> None:
        """O usuário abandonou o tutorial (botão "Pular" ou Esc)."""
        self._encerrar(concluido=False)

    # ------------------------------------------------------------- interno
    def _aplicar_passo(self) -> None:
        passo = self._passos[self._indice]
        self._balao.definir_conteudo(
            passo.titulo, passo.texto, self._indice, len(self._passos)
        )
        self._sem_alvo_ms = 0
        self._balao.show()
        self._balao.raise_()

    def _tick(self) -> None:
        """Re-resolve o alvo e reposiciona anel + balão."""
        if not self._ativo or self._indice < 0:
            return
        passo = self._passos[self._indice]
        alvo = localizar(self._janela, passo.tour_id)
        if alvo is None:
            self._sem_alvo_ms += INTERVALO_MS
            if self._sem_alvo_ms >= TEMPO_MAXIMO_SEM_ALVO_MS:
                self._pular_passo()
            return
        self._sem_alvo_ms = 0

        # O anel é filho da janela: as coordenadas do alvo e do anel ficam no
        # mesmo referencial (sem a ambiguidade da moldura do sistema).
        rect_pai = QRect(alvo.mapTo(self._janela, QPoint(0, 0)), alvo.size())
        self._spotlight.setGeometry(self._janela.rect())
        self._spotlight.definir_rect(rect_pai)
        self._spotlight.show()
        self._spotlight.raise_()

        # O balão é top-level: usa coordenadas globais.
        rect_global = QRect(alvo.mapToGlobal(QPoint(0, 0)), alvo.size())
        tela = tela_do_alvo(rect_global)
        if self._lado_atual is None:
            self._lado_atual = self._balao.escolher_lado(
                rect_global, tela, passo.lado, self._balao.sizeHint()
            )
        self._balao.posicionar(rect_global, tela, self._lado_atual)
        self._balao.raise_()

    def _pular_passo(self) -> None:
        """O alvo não apareceu: pula o passo (sem travar o tutorial)."""
        if self._indice >= len(self._passos) - 1:
            self._encerrar(concluido=False)
            return
        self._indice += 1
        self._lado_atual = None
        self._aplicar_passo()

    def _encerrar(self, *, concluido: bool) -> None:
        self._timer.stop()
        self._ativo = False
        self._indice = -1
        self._lado_atual = None
        self._spotlight.esconder()
        self._balao.esconder()
        self._janela.removeEventFilter(self)
        if concluido:
            self.concluido.emit()
        else:
            self.cancelado.emit()

    # ------------------------------------------------------------- eventos
    def eventFilter(self, watched: QObject, evento: QEvent) -> bool:
        """Esc abandona o tutorial."""
        if (
            self._ativo
            and watched is self._janela
            and evento.type() == QEvent.Type.KeyPress
            # `Qt.Key` é um enum do Shiboken: normalizar para int evita a
            # comparação que nunca casa (o mesmo bug do `filial_id == NULL`).
            and int(evento.key()) == int(Qt.Key.Key_Escape)
        ):
            self.encerrar()
            return True
        return super().eventFilter(watched, evento)


#: Tour de demonstração do F0 — os botões reais de "Acesso rápido" do Início.
#: O conteúdo é hardcoded de propósito: a fase F1 troca por JSON declarativo.
TOUR_EXEMPLO: tuple[Passo, ...] = (
    Passo(
        tour_id="atalho-pdv",
        titulo="Venda de balcão",
        texto=(
            "<b>Nova venda (F5)</b> abre o PDV. É o caminho mais rápido para "
            "registrar uma venda com pagamento na hora."
        ),
        lado="abaixo",
    ),
    Passo(
        tour_id="atalho-os",
        titulo="Ordem de serviço",
        texto=(
            "<b>Nova O.S.</b> cria a ordem de serviço — o pedido que vira "
            "produção, arte e entrega."
        ),
        lado="abaixo",
    ),
    Passo(
        tour_id="atalho-cliente",
        titulo="Clientes",
        texto=(
            "<b>Novo cliente (F2)</b> cadastra a ficha do cliente. O balão "
            "destaca o botão real: pode clicar nele agora mesmo."
        ),
        lado="abaixo",
    ),
)
