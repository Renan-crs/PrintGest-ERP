"""Banner não bloqueante de atualização (Fase 1 — apenas aviso).

Antes este arquivo vivia em `ui/widgets/atualizacao.py`, mas o diretório
colidia com o módulo `ui/widgets.py` e era excluído do bundle. Aqui é um módulo
normal, importável tanto em dev quanto no executável.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from printgest.ui.widgets import estado_muted


def _data_legivel(valor: object) -> str:
    """`2026-12-20` (ISO do manifesto) → `20/12/2026`; outro formato fica igual."""
    texto = str(valor or "").strip()
    if len(texto) == 10 and texto[4] == "-" and texto[7] == "-":
        return f"{texto[8:10]}/{texto[5:7]}/{texto[0:4]}"
    return texto


class NotificacaoAtualizacao(QWidget):
    """Aviso no topo da tela principal; a ação abre a página da release."""

    atualizar_solicitado = Signal(str)
    instalacao_solicitada = Signal(dict)

    def __init__(self, informacoes: dict, pai=None) -> None:
        super().__init__(pai)
        self._inf = informacoes
        self._visivel = True
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setObjectName("bannerAtualizacao")
        self.setAccessibleName("Aviso de atualização")
        container = QWidget()
        container.setObjectName("containerAtualizacao")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(16, 12, 16, 8)
        layout.setSpacing(8)

        linha1 = QHBoxLayout()
        titulo = QLabel(
            f"Atualização disponível: PrintGest {self._inf.get('versao_nova', '')}"
        )
        titulo.setStyleSheet("font-weight: 600; font-size: 14px;")
        data_label = QLabel(f"• {_data_legivel(self._inf.get('data'))}")
        estado_muted(data_label)
        linha1.addWidget(titulo)
        linha1.addWidget(data_label)
        linha1.addStretch(1)

        self._btn_fechar = QPushButton("×")
        self._btn_fechar.setObjectName("btnFecharAtualizacao")
        self._btn_fechar.setToolTip("Fechar aviso de atualização")
        self._btn_fechar.setAccessibleName("Fechar aviso de atualização")
        self._btn_fechar.setFixedSize(24, 24)
        self._btn_fechar.clicked.connect(self.esconder)
        linha1.addWidget(self._btn_fechar)
        layout.addLayout(linha1)

        revisoes = list(self._inf.get("revisoes") or [])[:3]
        if revisoes:
            rotulo = QLabel("Principais melhorias:")
            rotulo.setStyleSheet("font-weight: 500; font-size: 13px;")
            layout.addWidget(rotulo)
            # QLabel (não QTextEdit): texto de aviso não deve parecer um campo
            # editável, e a altura fixa de 60px inflava o banner com 1 linha
            # (0.6.39). Selecionável para o suporte poder copiar.
            texto = QLabel("\n".join(f"• {r}" for r in revisoes))
            texto.setWordWrap(True)
            # Selecionável com o mouse, mas SEM foco (ordem: o flag de
            # interação redefine o focusPolicy, então NoFocus vem por último).
            texto.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            texto.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            texto.setAccessibleName("Principais melhorias")
            layout.addWidget(texto)

        linha_acao = QHBoxLayout()
        linha_acao.addStretch(1)
        self._btn_instalar = QPushButton("&Instalar atualização")
        self._btn_instalar.setObjectName("btnInstalarAtualizacao")
        self._btn_instalar.setToolTip("Baixar e instalar a nova versão (Alt+I)")
        self._btn_instalar.setAccessibleName("Instalar atualização")
        self._btn_instalar.clicked.connect(self._ao_instalar)
        linha_acao.addWidget(self._btn_instalar)

        self._btn_atualizar = QPushButton("&Ver atualização")
        self._btn_atualizar.setObjectName("btnAtualizar")
        self._btn_atualizar.setToolTip("Abrir a página da release (Alt+V)")
        self._btn_atualizar.setAccessibleName("Ver atualização")
        self._btn_atualizar.clicked.connect(self._ao_atualizar)
        # Sem "Mais informações": tinha a MESMA ação de "Ver atualização"
        # (abrir a release) — dois botões para o mesmo destino confundiam
        # a escolha (0.6.39).
        linha_acao.addWidget(self._btn_atualizar)
        linha_acao.addStretch(1)
        layout.addLayout(linha_acao)

        principal = QVBoxLayout(self)
        principal.setContentsMargins(0, 0, 0, 0)
        principal.addWidget(container)
        # Fundo/borda do banner vivem no base.qss (#bannerAtualizacao com
        # tokens de atenção) — stylesheet local com hex fixo nascia claro
        # também no tema escuro.

    def _ao_instalar(self) -> None:
        self.instalacao_solicitada.emit(dict(self._inf))

    def _ao_atualizar(self) -> None:
        url = str(self._inf.get("download_url") or "")
        if url:
            self.atualizar_solicitado.emit(url)

    def esconder(self) -> None:
        self._visivel = False
        self.hide()

    def mostrar(self) -> None:
        self._visivel = True
        self.show()

    def esta_visivel(self) -> bool:
        return self._visivel


def criar_banner_atualizacao(informacoes: dict) -> NotificacaoAtualizacao:
    return NotificacaoAtualizacao(informacoes)


class DialogoAtualizacao(QDialog):
    """Modal de "atualização disponível" (0.6.40).

    Aberto de forma não bloqueante (`open()`): a central de alertas continua
    com a mesma entrada, então fechar o modal não perde o aviso.
    """

    instalacao_solicitada = Signal(dict)
    atualizar_solicitado = Signal(str)

    def __init__(self, informacoes: dict, pai=None) -> None:
        super().__init__(pai)
        self._inf = informacoes
        self.setWindowTitle("Atualização disponível")
        self.setModal(True)
        self.setMinimumWidth(480)

        coluna = QVBoxLayout(self)
        coluna.setContentsMargins(20, 16, 20, 16)
        coluna.setSpacing(10)

        titulo = QLabel(
            f"PrintGest {self._inf.get('versao_nova', '')} está disponível"
        )
        titulo.setObjectName("titulo")
        titulo.setWordWrap(True)
        coluna.addWidget(titulo)

        revisoes = list(self._inf.get("revisoes") or [])[:3]
        if revisoes:
            rotulo = QLabel("Principais melhorias:")
            rotulo.setStyleSheet("font-weight: 500;")
            coluna.addWidget(rotulo)
            texto = QLabel("\n".join(f"• {r}" for r in revisoes))
            texto.setWordWrap(True)
            texto.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            texto.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            coluna.addWidget(texto)

        data = _data_legivel(self._inf.get("data"))
        if data:
            data_label = QLabel(f"Publicada em {data}")
            estado_muted(data_label)
            coluna.addWidget(data_label)

        linha = QHBoxLayout()
        linha.addStretch(1)
        depois = QPushButton("Depois")
        depois.clicked.connect(self.reject)
        ver = QPushButton("Ver release")
        ver.clicked.connect(self._ao_atualizar)
        instalar = QPushButton("Instalar atualização")
        instalar.setDefault(True)
        instalar.clicked.connect(self._ao_instalar)
        linha.addWidget(depois)
        linha.addWidget(ver)
        linha.addWidget(instalar)
        coluna.addLayout(linha)

    def _ao_instalar(self) -> None:
        self.instalacao_solicitada.emit(dict(self._inf))
        self.accept()

    def _ao_atualizar(self) -> None:
        url = str(self._inf.get("release_url") or self._inf.get("download_url") or "")
        if url:
            self.atualizar_solicitado.emit(url)
        self.accept()
