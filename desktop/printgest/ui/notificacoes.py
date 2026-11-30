"""Sistema central de notificações não bloqueantes (banners).

Antes cada tela montava seu próprio aviso (atualização, estoque crítico, modo
leitura, tolerância). Aqui existe **um** componente reutilizável:

- `Notificacao`: descrição declarativa (chave, título, mensagem, severidade,
  ações). A chave garante deduplicação — republicar atualiza o banner em vez
  de empilhar avisos idênticos.
- `BannerNotificacao`: renderiza uma notificação com botões de ação e fechar.
- `CentralNotificacoes`: container que guarda os banners ativos e expõe
  `publicar` / `remover` / `limpar`. Pode haver várias instâncias (uma global
  na tela principal, outra local numa página) — o sistema é o mesmo.

Nada aqui bloqueia a UI: as ações são callbacks e o fechamento é explícito.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from printgest.ui.widgets import ElideLabel, estado_muted


class Severidade(StrEnum):
    INFO = "info"
    ATENCAO = "atencao"
    ERRO = "erro"
    SUCESSO = "sucesso"


@dataclass(frozen=True)
class AcaoNotificacao:
    """Botão de ação do banner. `primaria` usa o papel de destaque."""

    rotulo: str
    callback: Callable[[], None]
    primaria: bool = False
    dica: str = ""


@dataclass(frozen=True)
class Notificacao:
    chave: str
    titulo: str
    mensagem: str = ""
    severidade: Severidade = Severidade.INFO
    acoes: tuple[AcaoNotificacao, ...] = field(default_factory=tuple)


class BannerNotificacao(QWidget):
    """Um aviso. Expõe `esconder`/`mostrar` para republicação idempotente."""

    fechada = Signal(str)

    def __init__(self, notificacao: Notificacao, pai=None) -> None:
        super().__init__(pai)
        self.notificacao = notificacao
        self._visivel = True
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setObjectName("notificacao")
        self.setProperty("severidade", str(self.notificacao.severidade))
        self.setAccessibleName(self.notificacao.titulo)

        externo = QVBoxLayout(self)
        externo.setContentsMargins(0, 0, 0, 0)
        externo.setSpacing(0)
        cartao = QWidget()
        cartao.setObjectName("cartaoNotificacao")
        self._cartao = cartao
        coluna = QVBoxLayout(cartao)
        coluna.setContentsMargins(12, 10, 12, 10)
        coluna.setSpacing(6)

        cabecalho = QHBoxLayout()
        titulo = ElideLabel(self.notificacao.titulo)
        titulo.setObjectName("tituloNotificacao")
        titulo.setWordWrap(False)
        cabecalho.addWidget(titulo, 1)

        self._btn_fechar = QPushButton("×")
        self._btn_fechar.setObjectName("btnFecharNotificacao")
        self._btn_fechar.setToolTip("Fechar notificação")
        self._btn_fechar.setAccessibleName("Fechar notificação")
        self._btn_fechar.setFixedSize(22, 22)
        self._btn_fechar.clicked.connect(self._fechar)
        cabecalho.addWidget(self._btn_fechar)
        coluna.addLayout(cabecalho)

        if self.notificacao.mensagem:
            mensagem = QLabel(self.notificacao.mensagem)
            mensagem.setObjectName("mensagemNotificacao")
            mensagem.setWordWrap(True)
            if self.notificacao.severidade == Severidade.INFO:
                estado_muted(mensagem)
            coluna.addWidget(mensagem)

        if self.notificacao.acoes:
            linha = QHBoxLayout()
            linha.addStretch(1)
            self._botoes: list[QPushButton] = []
            for acao in self.notificacao.acoes:
                botao = QPushButton(acao.rotulo)
                botao.setObjectName("acaoNotificacao")
                if acao.primaria:
                    botao.setProperty("role", "primary")
                if acao.dica:
                    botao.setToolTip(acao.dica)
                botao.setAccessibleName(acao.rotulo)
                botao.clicked.connect(acao.callback)
                linha.addWidget(botao)
                self._botoes.append(botao)
            coluna.addLayout(linha)

        externo.addWidget(cartao)

    def _fechar(self) -> None:
        self.fechada.emit(self.notificacao.chave)

    def esconder(self) -> None:
        self._visivel = False
        self._btn_fechar.setEnabled(False)
        for botao in getattr(self, "_botoes", ()):
            botao.setEnabled(False)
        self._cartao.setVisible(False)

    def mostrar(self) -> None:
        self._visivel = True
        self._btn_fechar.setEnabled(True)
        for botao in getattr(self, "_botoes", ()):
            botao.setEnabled(True)
        self._cartao.setVisible(True)

    def esta_visivel(self) -> bool:
        return self._visivel


class CentralNotificacoes(QWidget):
    """Área única onde os avisos são publicados (mais recente no topo)."""

    alterada = Signal(int)
    # (título, mensagem, severidade) — usado pelo balão do sistema operacional.
    publicada = Signal(str, str, str)

    def __init__(self, pai=None) -> None:
        super().__init__(pai)
        self.setObjectName("centralNotificacoes")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._banners: dict[str, BannerNotificacao] = {}

    def publicar(self, notificacao: Notificacao) -> BannerNotificacao:
        """Publica ou atualiza o banner de uma mesma chave (sem duplicar)."""
        anterior = self._banners.get(notificacao.chave)
        if anterior is not None:
            self.remover(notificacao.chave)
        banner = BannerNotificacao(notificacao, self)
        banner.fechada.connect(self.remover)
        self._banners[notificacao.chave] = banner
        self._layout.insertWidget(0, banner)
        banner.show()
        self.alterada.emit(self.quantidade())
        self.publicada.emit(
            notificacao.titulo,
            notificacao.mensagem,
            str(notificacao.severidade),
        )
        return banner

    def publicar_widget(self, chave: str, widget: QWidget) -> QWidget:
        """Registra um banner já construído (modo leitura, tolerância…).

        Mantém a API desses banners intacta (`setVisible`, labels próprios)
        enquanto os coloca na **mesma** área dos avisos declarativos.
        """
        anterior = self._banners.pop(chave, None)
        if anterior is not None:
            self._layout.removeWidget(anterior)
            anterior.setParent(None)
        widget.setParent(self)
        self._banners[chave] = widget  # type: ignore[assignment]
        self._layout.insertWidget(0, widget)
        self.alterada.emit(self.quantidade())
        return widget

    def remover(self, chave: str) -> None:
        banner = self._banners.pop(chave, None)
        if banner is None:
            return
        self._layout.removeWidget(banner)
        banner.setParent(None)
        banner.deleteLater()
        self.alterada.emit(self.quantidade())

    def obter(self, chave: str) -> BannerNotificacao | None:
        return self._banners.get(chave)

    def tem(self, chave: str) -> bool:
        return chave in self._banners

    def quantidade(self) -> int:
        return len(self._banners)

    def limpar(self) -> None:
        for chave in list(self._banners):
            self.remover(chave)


__all__ = [
    "AcaoNotificacao",
    "BannerNotificacao",
    "CentralNotificacoes",
    "Notificacao",
    "Severidade",
]
