"""Tela 1.3 — Conectar ao Servidor (modo Estação).

Estação é a instalação que usa o Local API Service de OUTRA máquina (a
servidora da gráfica, que guarda o banco e a licença). O instalador da estação
define `PRINTGEST_API_URL` apontando para o servidor; esta tela permite
ajustar/testar o endereço antes do login.

O gate de serial não existe aqui (D6): a licença pertence ao servidor, que já
responde pelo modo de leitura quando algo não está em ordem.

Mesma linguagem da tela de ativação: coluna única de 560 px, botões com
rótulo >= 40 px, erro junto do campo, Esc com confirmação, F10 conecta.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtGui import QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from printgest.core.api import Api, base_url_padrao
from printgest.core.tarefas import rodar
from printgest.core.tls_cliente import (
    eh_erro_protocolo_tls,
    eh_erro_tls,
    mensagem_erro_protocolo,
)
from printgest.core.tls_cliente import (
    esquema as esquema_tls,
)
from printgest.ui.widgets import (
    EtiquetaQuebra,
    aplicar_estilo,
    cor_tema,
    estado_erro,
    estado_primario,
    estado_secundario,
    estado_sucesso,
    marca_printgest,
)

_CHAVE_ENDERECO = "servidor/endereco"
# F04: o endereço gravado pelo instalador no `.env` vale até o usuário escolher
# explicitamente outro na tela. Sem este marcador, um QSettings antigo vencia o
# .env para sempre e a troca de IP do servidor passava despercebida.
_CHAVE_ENDERECO_MANUAL = "servidor/endereco_escolhido_pelo_usuario"


def normalizar_endereco(texto: str) -> str:
    """`192.168.0.10:8765/` → `https://192.168.0.10:8765` com TLS (D-LAN-02)."""
    endereco = (texto or "").strip()
    if not endereco:
        return ""
    if "://" not in endereco:
        endereco = f"{esquema_tls()}://{endereco}"
    return endereco.rstrip("/")


class ConexaoWindow(QMainWindow):
    """Endereço do servidor + teste, antes do login (modo Estação)."""

    conectado = Signal(str)  # endereço normalizado
    saida = Signal()

    def __init__(
        self,
        ajustes: QSettings | None = None,
    ) -> None:
        super().__init__()
        self._ajustes = ajustes or QSettings("PrintGest", "PrintGest ERP")
        self._validando = False
        self._tentativa = 0
        self._erro_tls = False
        self._erro_protocolo = False
        self.setWindowTitle("PrintGest ERP — Conectar ao servidor")
        self.setMinimumSize(960, 640)

        base = QWidget()
        externa = QVBoxLayout(base)
        externa.setContentsMargins(48, 40, 48, 24)
        externa.addStretch(3)

        bloco = QWidget()
        bloco.setMaximumWidth(560)
        coluna = QVBoxLayout(bloco)
        coluna.setContentsMargins(0, 0, 0, 0)
        coluna.setSpacing(8)

        coluna.addWidget(marca_printgest(), 0, Qt.AlignmentFlag.AlignHCenter)
        coluna.addSpacing(8)
        titulo = QLabel("Conectar ao servidor")
        titulo.setObjectName("tituloAtivacao")
        coluna.addWidget(titulo)
        subtitulo = EtiquetaQuebra("Informe o endereço do servidor da sua gráfica.")
        subtitulo.setObjectName("subtitulo")
        subtitulo.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        coluna.addWidget(subtitulo)
        coluna.addWidget(self._cartao())
        coluna.addLayout(self._rodape())
        coluna.addSpacing(4)
        nota = EtiquetaQuebra(
            "O sistema e o banco de dados ficam no servidor da gráfica."
        )
        nota.setObjectName("ajudaCampo")
        nota.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        coluna.addWidget(nota)
        externa.addWidget(bloco, 0, Qt.AlignmentFlag.AlignHCenter)
        externa.addStretch(4)

        self.setCentralWidget(base)

        QShortcut(QKeySequence(Qt.Key.Key_F10), self, self._conectar)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self._solicitar_saida)
        self._campo.setFocus()
        self._testar()

    # ------------------------------------------------------------- cartão

    def _cartao(self) -> QWidget:
        card = QWidget()
        card.setObjectName("card")
        corpo = QVBoxLayout(card)
        corpo.setContentsMargins(24, 24, 24, 24)
        corpo.setSpacing(4)

        rotulo = QLabel("Endereço do servidor")
        rotulo.setObjectName("rotuloCampo")
        corpo.addWidget(rotulo)
        self._campo = self._campo_endereco()
        self._campo.returnPressed.connect(self._conectar)
        self._erro_campo = self._rotulo_erro()
        corpo.addWidget(self._campo)
        corpo.addWidget(self._erro_campo)
        corpo.addSpacing(24)

        ajuda = EtiquetaQuebra(
            "Este computador é uma estação de trabalho. Use o endereço da "
            "máquina servidora da gráfica (ex.: 192.168.0.10:8765)."
        )
        ajuda.setObjectName("ajudaCampo")
        ajuda.setAccessibleName("Ajuda: endereço do servidor da gráfica")
        corpo.addWidget(ajuda)

        self._erro = EtiquetaQuebra("")
        self._erro.setObjectName("erroCampo")
        corpo.addWidget(self._erro)

        corpo.addStretch(1)
        acoes = QHBoxLayout()
        acoes.setSpacing(8)
        self._botao_sair = self._botao("Sair (Esc)", plano="flat")
        self._botao_sair.clicked.connect(self._solicitar_saida)
        acoes.addWidget(self._botao_sair)
        acoes.addStretch(1)
        self._botao_testar = self._botao("Testar conexão", plano="secondary")
        self._botao_testar.clicked.connect(self._testar)
        acoes.addWidget(self._botao_testar)
        self._botao_conectar = self._botao("Conectar (F10)", plano="primary")
        self._botao_conectar.clicked.connect(self._conectar)
        acoes.addWidget(self._botao_conectar)
        corpo.addLayout(acoes)
        return card

    def _campo_endereco(self) -> QLineEdit:
        ed = QLineEdit()
        ed.setPlaceholderText("192.168.0.10:8765")
        ed.setProperty("formAtivacao", "true")
        ed.setMinimumHeight(40)
        ed.setAccessibleName("Endereço do servidor")
        paleta = ed.palette()
        paleta.setColor(
            QPalette.ColorRole.PlaceholderText, cor_tema("texto_muted", "#6E6E73")
        )
        ed.setPalette(paleta)

        escolhido_pelo_usuario = bool(
            self._ajustes.value(_CHAVE_ENDERECO_MANUAL, False, type=bool)
        )
        if escolhido_pelo_usuario:
            # Escolha explícita na tela: prevalece até o usuário mudar de novo.
            inicial = str(self._ajustes.value(_CHAVE_ENDERECO, ""))
        elif os.environ.get("PRINTGEST_API_URL", "").strip():
            # Configuração do instalador (F04): o .env atual vence o QSettings
            # legado, que pode estar apontando para um IP antigo do servidor.
            inicial = base_url_padrao()
        else:
            inicial = str(self._ajustes.value(_CHAVE_ENDERECO, ""))
        # Sem endereço configurado, deixa o campo vazio: preencher 127.0.0.1
        # aqui levaria a estação a tentar conectar a si mesma.
        ed.setText(inicial)
        return ed

    @staticmethod
    def _rotulo_erro() -> QLabel:
        lbl = EtiquetaQuebra("")
        lbl.setObjectName("erroCampo")
        lbl.hide()
        return lbl

    @staticmethod
    def _botao(texto: str, plano: str = "") -> QPushButton:
        b = QPushButton(texto)
        b.setMinimumHeight(40)
        b.setAccessibleName(texto)
        if plano == "primary":
            estado_primario(b)
        elif plano == "secondary":
            estado_secundario(b)
        else:
            b.setObjectName("botaoFlat")
        return b

    def _rodape(self) -> QHBoxLayout:
        rodape = QHBoxLayout()
        rodape.setContentsMargins(4, 12, 4, 0)
        rodape.setSpacing(10)
        self._status = QLabel("Servidor: testando…")
        self._status.setObjectName("statusServidor")
        rodape.addWidget(self._status)
        rodape.addStretch(1)
        return rodape

    # ------------------------------------------------------------ validação

    def _provar(self, endereco: str) -> bool:
        """`GET /health` contra o endereço; cliente efêmero sempre fechado."""
        api = Api(base_url=endereco)
        try:
            conectado = api.testar_comunicacao()
            self._erro_tls = getattr(api, "ultimo_erro_tls", False)
            self._erro_protocolo = getattr(api, "ultimo_erro_protocolo", False)
            return conectado
        finally:
            api.fechar()

    def _validar(self) -> bool:
        endereco = normalizar_endereco(self._campo.text())
        if not endereco:
            self._erro_campo.setText("Informe o endereço do servidor.")
            self._erro_campo.show()
            self._campo.setFocus()
            return False
        host = (urlparse(endereco).hostname or "").lower()
        if host in {"127.0.0.1", "localhost", "::1", "[::1]"}:
            self._erro_campo.setText(
                "127.0.0.1 aponta para ESTA estação, não para o servidor. "
                "Informe o IP da máquina servidora na rede (ex.: 192.168.0.10:8765)."
            )
            self._erro_campo.show()
            self._campo.setFocus()
            return False
        if host == "0.0.0.0":
            self._erro_campo.setText(
                "0.0.0.0 é o endereço de bind do servidor, não o IP para "
                "conectar. Informe o IPv4 da máquina servidora na rede "
                "(ex.: 192.168.0.10:8765)."
            )
            self._erro_campo.show()
            self._campo.setFocus()
            return False
        if ":" in host:
            # Padrão da homologação: IPv4 (o certificado TLS só tem SAN de
            # hostname + IPv4). Literal IPv6 não resolve neste cliente.
            self._erro_campo.setText(
                "Use o IPv4 da máquina servidora na rede (ex.: "
                "192.168.0.10:8765) ou o hostname dela — IPv6 não é suportado."
            )
            self._erro_campo.show()
            self._campo.setFocus()
            return False
        self._erro_campo.hide()
        self._erro_campo.setText("")
        return True

    def _testar(self) -> None:
        if not self._validar():
            return
        self._botao_testar.setEnabled(False)
        self._status.setText("Servidor: testando…")
        aplicar_estilo(self._status)

        def ok(resultado) -> None:
            self._botao_testar.setEnabled(True)
            if resultado:
                self._status.setText("Servidor: conectado")
                estado_sucesso(self._status)
            else:
                self._status.setText("Servidor: sem resposta")
                estado_erro(self._status)
            aplicar_estilo(self._status)

        def erro(_) -> None:
            self._botao_testar.setEnabled(True)
            self._status.setText("Servidor: sem resposta")
            estado_erro(self._status)
            aplicar_estilo(self._status)

        endereco = normalizar_endereco(self._campo.text())
        rodar(lambda: self._provar(endereco), ok, erro)

    # ------------------------------------------------------------ conectar

    def _conectar(self) -> None:
        if self._validando:
            return
        if not self._validar():
            return
        endereco = normalizar_endereco(self._campo.text())
        self._validando = True
        self._tentativa += 1
        tentativa = self._tentativa
        self._erro.setText("")
        self._botao_conectar.setEnabled(False)
        self._botao_conectar.setText("Conectando…")
        self._status.setText("Servidor: testando…")

        def ok(resultado) -> None:
            if tentativa != self._tentativa:
                return
            self._validando = False
            self._botao_conectar.setEnabled(True)
            self._botao_conectar.setText("Conectar (F10)")
            if not resultado:
                self._status.setText("Servidor: sem resposta")
                estado_erro(self._status)
                aplicar_estilo(self._status)
                self._erro.setText(
                    mensagem_erro_protocolo(estacao=True)
                    if self._erro_protocolo
                    else "Certificado do servidor não pôde ser validado. Confira o "
                    "certificado instalado e o PIN da estação."
                    if self._erro_tls
                    else "Não foi possível conectar — confira o endereço e se o "
                    "servidor está ligado."
                )
                return
            self._ajustes.setValue(_CHAVE_ENDERECO, endereco)
            self._ajustes.setValue(_CHAVE_ENDERECO_MANUAL, True)
            self._ajustes.sync()
            self.close()  # o roteador assume a partir daqui
            self.conectado.emit(endereco)

        def erro(msg: str) -> None:
            if tentativa != self._tentativa:
                return
            self._validando = False
            self._botao_conectar.setEnabled(True)
            self._botao_conectar.setText("Conectar (F10)")
            self._status.setText("Servidor: sem resposta")
            estado_erro(self._status)
            aplicar_estilo(self._status)
            self._erro.setText(
                mensagem_erro_protocolo(estacao=True)
                if eh_erro_protocolo_tls(msg)
                else "Certificado do servidor não pôde ser validado. Confira o "
                "certificado instalado e o PIN da estação."
                if eh_erro_tls(msg)
                else msg
            )

        rodar(lambda: self._provar(endereco), ok, erro)

    # ---------------------------------------------------------------- saída

    def _solicitar_saida(self) -> None:
        if self._validando:
            return
        resposta = QMessageBox.question(
            self,
            "Sair do PrintGest",
            "Sair do PrintGest sem conectar ao servidor?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if resposta == QMessageBox.StandardButton.Yes:
            self.saida.emit()
