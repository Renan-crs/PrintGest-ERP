"""Campos de formulário de cadastro (mockups 2.x) + grade de duas colunas.

Cada campo conhece seu rótulo em minúsculas-título (padrão do design system),
expõe `valor()`/`definir()` e pode ser marcado obrigatório com * (validação
simples usada antes do POST).
"""

from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import QDate, QObject, Qt, QTime, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from printgest.ui.widgets import aplicar_estilo

MASCARA_CPF = "000.000.000-00;_"
MASCARA_CNPJ = "00.000.000/0000-00;_"
MASCARA_CEP = "00000-000;_"
MASCARA_UF = "AA"


class CampoForm:
    """Base — subclasses definem o widget e a conversão de valor."""

    # Campos que ocupam a largura toda do formulário (ex.: grade de itens).
    largo = False

    def __init__(self, rotulo: str | None = None) -> None:
        self._rotulo: QLabel | None = None
        self._obrigatorio = False
        self._visivel = True
        if rotulo:
            self._rotulo = QLabel(rotulo.upper())
            self._rotulo.setObjectName("labelForm")

    @property
    def rotulo_widget(self) -> QWidget | None:
        return self._rotulo

    @property
    def widget(self) -> QWidget:
        raise NotImplementedError

    def valor(self) -> object:
        raise NotImplementedError

    def definir(self, valor: object) -> None:
        raise NotImplementedError

    def habilitar(self, ligado: bool) -> None:
        self.widget.setEnabled(ligado)

    def larga(self) -> CampoForm:
        """Marca o campo para ocupar a linha inteira (2 colunas) da grade."""
        self.largo = True
        return self

    def visivel(self, ligado: bool) -> None:
        """Mostra/oculta o campo inteiro (rótulo acima + controle)."""
        self._visivel = ligado
        alvo = getattr(self, "_celula", None) or self.widget
        alvo.setVisible(ligado)

    def obrigatorio(self, ligado: bool = True) -> CampoForm:
        self._obrigatorio = ligado
        if self._rotulo is not None and ligado:
            self._rotulo.setText(f"{self._rotulo.text()} *")
        return self

    def valido(self) -> bool:
        if not self._obrigatorio:
            return True
        valor = self.valor()
        return (
            isinstance(valor, str)
            and valor.strip() != ""
            or valor is not None
            and valor != ""
        )


class CampoTexto(CampoForm):
    def __init__(
        self,
        rotulo: str,
        valor="",
        mono: bool = False,
        maximo=200,
        mascara="",
        caixa_alta: bool = False,
        apenas_digitos: bool = False,
        cnpj: bool = False,
        readonly: bool = False,
    ) -> None:
        super().__init__(rotulo)
        self._edicao = QLineEdit(valor)
        self._edicao.setMaxLength(maximo)
        if readonly:
            self._edicao.setReadOnly(True)
        self._caixa_alta = caixa_alta or cnpj
        self._cnpj = cnpj
        # CNPJ usa a mesma folga de maxLength, mas aceita A-Z (alfanumérico).
        self._apenas_digitos = apenas_digitos or cnpj
        self._maximo_digitos = maximo
        self._reformatando = False
        if mascara:
            self._edicao.setInputMask(mascara)
        if self._apenas_digitos and not mascara:
            # O maxLength conta TODOS os caracteres: colar "12.345.678/0001-99"
            # (18) truncaria antes de extrair os 14 dígitos. Libera folga para a
            # pontuação e limita os dígitos no `valor()`.
            self._edicao.setMaxLength(maximo * 2)
            self._edicao.textChanged.connect(self._manter_digitos)
        if caixa_alta:
            self._edicao.textChanged.connect(self._para_maiusculas)
        if mono:
            self._edicao.setProperty("mono", "true")
        aplicar_estilo(self._edicao)

    @property
    def widget(self) -> QLineEdit:
        return self._edicao

    def _para_maiusculas(self, texto: str) -> None:
        """Normaliza para maiúsculas (UF, siglas) sem roubar o cursor (P5)."""
        if texto == texto.upper():
            return
        posicao = self._edicao.cursorPosition()
        self._edicao.blockSignals(True)
        self._edicao.setText(texto.upper())
        self._edicao.blockSignals(False)
        self._edicao.setCursorPosition(posicao)

    def _manter_digitos(self, texto: str) -> None:
        """Descarta pontuação ao digitar/colar (CNPJ, CEP sem máscara)."""
        if self._reformatando:
            return
        if self._cnpj:
            filtrado = "".join(
                c for c in texto.upper() if ("0" <= c <= "9" or "A" <= c <= "Z")
            )
        else:
            filtrado = "".join(c for c in texto if c.isdigit())
        if filtrado == texto:
            return
        self._reformatando = True
        posicao = self._edicao.cursorPosition()
        self._edicao.setText(filtrado)
        self._edicao.setCursorPosition(min(posicao, len(filtrado)))
        self._reformatando = False

    def valor(self) -> str:
        texto = self._edicao.text().strip()
        if self._edicao.inputMask() and self._mask_vazia():
            return ""
        if self._edicao.inputMask():
            texto = texto.replace("_", "")
        if self._cnpj:
            return "".join(
                c
                for c in texto.upper()
                if ("0" <= c <= "9" or "A" <= c <= "Z")
            )[: self._maximo_digitos]
        if self._apenas_digitos:
            return "".join(c for c in texto if c.isdigit())[: self._maximo_digitos]
        return texto

    def _mask_vazia(self) -> bool:
        """True quando não há dado digitado — só restaram os separadores da máscara."""
        base = self._edicao.inputMask().split(";")[0]
        if not base:
            return not self._edicao.text().strip()
        esqueleto = []
        entre_barras = False
        for ch in base:
            if entre_barras:
                esqueleto.append(ch)
                entre_barras = False
            elif ch == "\\":
                entre_barras = True
            elif ch not in "AaNnXx90Dd#":
                esqueleto.append(ch)
        return self._edicao.text() == "".join(esqueleto)

    def definir(self, valor) -> None:
        self._edicao.setText("" if valor is None else str(valor))

    def definir_mascara(self, mascara: str) -> None:
        self._edicao.setInputMask(mascara)


def formatar_telefone(valor) -> str:
    """Formata fixo/celular brasileiro: 10 dígitos → '(00) 0000-0000'; 11 → '(00) 00000-0000'.

    Aceita qualquer entrada (com ou sem DDD, pontuação variada) e descarta o
    excesso. Texto sem dígitos vira '' para o payload enviar `null`.
    """
    digitos = "".join(c for c in str(valor or "") if c.isdigit())[:11]
    if not digitos:
        return ""
    if len(digitos) <= 2:
        return f"({digitos}"
    ddd, resto = digitos[:2], digitos[2:]
    if len(resto) <= 4:
        return f"({ddd}) {resto}"
    if len(resto) <= 8:
        return f"({ddd}) {resto[:4]}-{resto[4:]}"
    return f"({ddd}) {resto[:5]}-{resto[5:]}"


class CampoTelefone(CampoForm):
    """Telefone/celular com máscara adaptativa (fixo 10 ou celular 11 dígitos).

    O comprimento varia entre fixo e celular, então um `setInputMask` fixo
    recusaria um dos formatos — aqui a formatação é aplicada a cada digitação,
    preservando a posição do cursor.
    """

    def __init__(self, rotulo: str, valor="", maximo: int = 20) -> None:
        super().__init__(rotulo)
        self._maximo = maximo
        self._reformatando = False
        self._edicao = QLineEdit()
        self._edicao.setMaxLength(16)
        self._edicao.setProperty("mono", "true")
        self._edicao.setPlaceholderText("(00) 00000-0000")
        aplicar_estilo(self._edicao)
        self._edicao.textChanged.connect(self._reformatar)
        self.definir(valor)

    @property
    def widget(self) -> QLineEdit:
        return self._edicao

    def _reformatar(self, texto: str) -> None:
        if self._reformatando:
            return
        formatado = formatar_telefone(texto)
        if formatado == texto:
            return
        posicao_antiga = self._edicao.cursorPosition()
        digitos_antes = sum(1 for c in texto[:posicao_antiga] if c.isdigit())
        self._reformatando = True
        self._edicao.setText(formatado)
        # Reposiciona o cursor após o mesmo número de dígitos digitados.
        if digitos_antes <= 0:
            nova_posicao = 0
        else:
            contador = 0
            nova_posicao = len(formatado)
            for i, ch in enumerate(formatado):
                if ch.isdigit():
                    contador += 1
                    if contador == digitos_antes:
                        nova_posicao = i + 1
                        break
        self._edicao.setCursorPosition(nova_posicao)
        self._reformatando = False

    def valor(self) -> str:
        return formatar_telefone(self._edicao.text())

    def definir(self, valor) -> None:
        self._reformatando = True
        self._edicao.setText(formatar_telefone("" if valor is None else str(valor)))
        self._reformatando = False


class CampoArea(CampoForm):
    def __init__(self, rotulo: str, valor="", linhas: int = 3) -> None:
        super().__init__(rotulo)
        self._area = QPlainTextEdit(valor)
        self._area.setProperty("formCampo", "true")
        self._area.setMinimumHeight(20 + linhas * 16)
        self._area.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    @property
    def widget(self) -> QPlainTextEdit:
        return self._area

    def valor(self) -> str:
        return self._area.toPlainText().strip()

    def definir(self, valor) -> None:
        self._area.setPlainText("" if valor is None else str(valor))


class CampoData(CampoForm):
    def __init__(self, rotulo: str, aceita_sem_data: bool = True) -> None:
        super().__init__(rotulo)
        self._sem = QCheckBox("Sem data")
        self._data = QDateEdit()
        self._data.setMinimumWidth(110)  # evita "Hoje/Amanhã/+3" espremidos
        self._data.setCalendarPopup(True)
        self._data.setDisplayFormat("dd/MM/yyyy")
        self._data.setMinimumDate(QDate(1900, 1, 1))
        self._data.setMaximumDate(QDate(2100, 12, 31))
        # No mínimo da faixa o QDateEdit exibe `specialValueText` — usamos um
        # espaço para o campo "sem data" ficar realmente vazio (nunca 01/01/1900).
        self._data.setSpecialValueText(" ")
        self._aceita_sem_data = aceita_sem_data
        caixa = QWidget()
        col = QVBoxLayout(caixa)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        linha = QHBoxLayout()
        linha.setContentsMargins(0, 0, 0, 0)
        linha.setSpacing(8)
        linha.addWidget(self._data, 1)
        if aceita_sem_data:
            linha.addWidget(self._sem)
            self._sem.toggled.connect(self._sem_data_mudou)
        col.addLayout(linha)
        # P1#9 (OS): atalhos rápidos de previsão.
        atalhos = QHBoxLayout()
        atalhos.setContentsMargins(0, 0, 0, 0)
        atalhos.setSpacing(8)
        for texto, dias in (("Hoje", 0), ("Amanhã", 1), ("+3 dias", 3)):
            btn = QPushButton(texto)
            btn.setObjectName("acaoLinha")
            btn.clicked.connect(lambda _=False, d=dias: self._definir_relativo(d))
            atalhos.addWidget(btn)
        atalhos.addStretch(1)
        col.addLayout(atalhos)
        self._caixa = caixa
        # Padrão dos cadastros: data opcional e vazia (sem data gravada).
        self._sem.setChecked(aceita_sem_data)
        self._sem_data_mudou(aceita_sem_data)

    def _definir_relativo(self, dias: int) -> None:
        alvo = QDate.currentDate().addDays(dias)
        self.definir(alvo.toString("yyyy-MM-dd"))

    @property
    def widget(self) -> QWidget:
        return self._caixa

    def _sem_data_mudou(self, ligado: bool) -> None:
        self._data.setDisabled(ligado)
        if ligado:
            self._data.setDate(self._data.minimumDate())
        elif self._data.date() == self._data.minimumDate():
            self._data.setDate(QDate.currentDate())

    def valor(self) -> date | None:
        if self._aceita_sem_data and self._sem.isChecked():
            return None
        d = self._data.date()
        return date(d.year(), d.month(), d.day())

    def definir(self, valor) -> None:
        if valor is None or valor == "":
            if self._aceita_sem_data:
                self._sem.setChecked(True)
            else:
                self._data.setDate(QDate.currentDate())
            return
        d = QDate.fromString(str(valor)[:10], "yyyy-MM-dd")
        if d.isValid():
            self._data.setDate(d)
            if self._aceita_sem_data:
                self._sem.setChecked(False)

    def habilitar(self, ligado: bool) -> None:
        self._caixa.setEnabled(ligado)


class CampoDataHora(CampoForm):
    """Data + hora em dois controles lado a lado (início/fim de um agendamento)."""

    def __init__(self, rotulo: str, obrigatorio: bool = True) -> None:
        super().__init__(rotulo)
        self._obrigatorio_fixo = obrigatorio
        self._data = QDateEdit()
        self._data.setCalendarPopup(True)
        self._data.setDisplayFormat("dd/MM/yyyy")
        # Largura mínima: com o painel estreito o ano era truncado ("13/11/20").
        self._data.setMinimumWidth(110)
        self._data.setDate(QDate.currentDate())
        self._hora = QTimeEdit()
        self._hora.setDisplayFormat("HH:mm")
        self._hora.setTime(QTime(9, 0))
        caixa = QWidget()
        linha = QHBoxLayout(caixa)
        linha.setContentsMargins(0, 0, 0, 0)
        linha.setSpacing(8)
        linha.addWidget(self._data, 1)
        linha.addWidget(self._hora, 1)
        self._caixa = caixa

    @property
    def widget(self) -> QWidget:
        return self._caixa

    def valor(self) -> datetime | None:
        d = self._data.date()
        if not d.isValid():
            return None
        t = self._hora.time()
        return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute())

    def definir(self, valor) -> None:
        if valor is None or valor == "":
            self._data.setDate(QDate.currentDate())
            self._hora.setTime(QTime(9, 0))
            return
        from datetime import date

        if isinstance(valor, datetime):
            dt = valor
        elif isinstance(valor, date):
            dt = datetime(valor.year, valor.month, valor.day, 9, 0)
        else:
            texto = str(valor).replace("Z", "+00:00")
            try:
                dt = datetime.fromisoformat(texto)
            except ValueError:
                # aceita "YYYY-MM-DD"
                d = date.fromisoformat(texto[:10])
                dt = datetime(d.year, d.month, d.day, 9, 0)
            if dt.tzinfo is not None:
                dt = dt.astimezone().replace(tzinfo=None)
        self._data.setDate(QDate(dt.year, dt.month, dt.day))
        self._hora.setTime(QTime(dt.hour, dt.minute))

    def habilitar(self, ligado: bool) -> None:
        self._caixa.setEnabled(ligado)


class CampoCombo(CampoForm):
    def __init__(
        self, rotulo: str, opcoes: list[tuple[str, str]], padrao: str | None = None
    ) -> None:
        super().__init__(rotulo)
        self._combo = QComboBox()
        for valor, rotulo_op in opcoes:
            self._combo.addItem(rotulo_op, valor)
        if padrao is not None:
            indice = self._combo.findData(padrao)
            if indice >= 0:
                self._combo.setCurrentIndex(indice)
        # Largura mínima consistente com CampoValor para layout de grade 2-colunas
        self._combo.setMinimumWidth(80)

    @property
    def widget(self) -> QComboBox:
        return self._combo

    def valor(self) -> str:
        return self._combo.currentData()

    def definir(self, valor) -> None:
        indice = self._combo.findData(valor)
        self._combo.setCurrentIndex(indice)  # -1 = sem seleção (valor None)

    def alterar_opcoes(
        self, opcoes: list[tuple[str, str]], padrao: str | None = None
    ) -> None:
        self._combo.blockSignals(True)
        atual = self.valor()
        self._combo.clear()
        for valor, rotulo_op in opcoes:
            self._combo.addItem(rotulo_op, valor)
        alvo = padrao or atual
        indice = self._combo.findData(alvo)
        if indice >= 0:
            self._combo.setCurrentIndex(indice)
        self._combo.blockSignals(False)


class _SinaisCliente(QObject):
    """Portador do sinal de correspondência (CampoForm não é QObject)."""

    correspondencia_mudou = Signal(bool)


class CampoClienteAutocomplete(CampoForm):
    """Combo de cliente com busca remota (debounce) e autopreenchimento.

    Estado inicial: texto livre. A partir de 2 caracteres, busca
    `GET /v1/clientes?q=...` em background com debounce de 250 ms e descarta
    respostas de buscas antigas (`_geracao`). Ao selecionar um cliente, guarda
    o `id` e expõe telefone/e-mail via `cliente_selecionado`. Sem
    correspondência, `sem_correspondencia` é emitido para a tela sugerir
    "salvar como novo cliente".

    Usa apenas QCompleter nativo do Qt — navegação por setas/Enter/Tab já é
    garantida (PRD v3.3 §7). Estados visuais (carregando/sem resultado) usam
    os tokens do design system, não apenas cor.
    """

    MIN_CARACTERES = 2
    PAUSA_MS = 250

    def __init__(self, rotulo: str, api, obrigatorio: bool = False) -> None:
        super().__init__(rotulo)
        self._api = api
        self._obrigatorio = obrigatorio
        self._sinais = _SinaisCliente()
        self._combo = QComboBox()
        self._combo.setEditable(True)
        self._combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._combo.setPlaceholderText("Digite 2+ letras para buscar clientes")
        # O QComboBox editável já oferece dropdown navegável por setas/Enter
        # sobre o próprio modelo (PRD v3.3 §7). Sem QCompleter externo —
        # evita realimentação entre currentIndexChanged e alterar_opcoes.
        self._combo.currentIndexChanged.connect(self._selecionou)

        self._dica = QLabel("")
        aplicar_estilo(self._dica)

        from PySide6.QtWidgets import QHBoxLayout

        class _CaixaCliente(QWidget):
            """Caixa que delega métodos do combo para código/testes legados."""

            def __init__(self, combo: QComboBox) -> None:
                super().__init__()
                self._combo = combo

            def count(self) -> int:
                return self._combo.count()

            def itemData(self, i: int):
                return self._combo.itemData(i)

            def findData(self, v):
                return self._combo.findData(v)

            def setCurrentIndex(self, i: int) -> None:
                self._combo.setCurrentIndex(i)

            def currentIndex(self) -> int:
                return self._combo.currentIndex()

            def currentText(self) -> str:
                return self._combo.currentText()

            def setEditText(self, t: str) -> None:
                self._combo.setEditText(t)

            def addItem(self, rotulo: str, v) -> None:
                self._combo.addItem(rotulo, v)

            def setEditable(self, *args) -> None:
                return None

            def setInsertPolicy(self, *args) -> None:
                return None

            def setPlaceholderText(self, *args) -> None:
                return None

            def completer(self):
                return self._combo.completer()

        caixa = _CaixaCliente(self._combo)
        linha = QHBoxLayout(caixa)
        linha.setContentsMargins(0, 0, 0, 0)
        linha.setSpacing(6)
        linha.addWidget(self._combo, 1)
        linha.addWidget(self._dica)
        self._caixa = caixa

        self._clientes: dict[int, dict] = {}
        self._selecionado: dict | None = None
        self._geracao = 0
        self._timer = QTimer(self._caixa)
        self._timer.setSingleShot(True)
        self._timer.setInterval(self.PAUSA_MS)
        self._timer.timeout.connect(self._buscar)
        self._combo.editTextChanged.connect(self._agendar)
        self.estado_mensagem = ""
        self.sem_correspondencia = False

    @property
    def widget(self) -> QWidget:
        return self._caixa

    @property
    def combo(self) -> QComboBox:
        """Acesso direto ao combo (para conectar sinais na tela)."""
        return self._combo

    @property
    def correspondencia_mudou(self):
        """Emite True quando o texto não casa com cliente cadastrado."""
        return self._sinais.correspondencia_mudou

    def _sem_correspondencia(self, valor: bool) -> None:
        self.sem_correspondencia = valor
        self._sinais.correspondencia_mudou.emit(valor)

    # Delegados usados por testes/código legado que tratavam `widget` como combo.
    def count(self) -> int:
        return self._combo.count()

    def itemData(self, indice: int):
        return self._combo.itemData(indice)

    def findData(self, valor):
        return self._combo.findData(valor)

    def addItem(self, rotulo: str, valor) -> None:
        self._combo.addItem(rotulo, valor)

    def setCurrentIndex(self, indice: int) -> None:
        self._combo.setCurrentIndex(indice)

    def currentIndex(self) -> int:
        return self._combo.currentIndex()

    def setEditText(self, texto: str) -> None:
        self._combo.setEditText(texto)

    def currentText(self) -> str:
        return self._combo.currentText()

    def valor(self) -> int | None:
        return self._combo.currentData()

    def definir(self, valor) -> None:
        idx = self._combo.findData(valor)
        self._combo.setCurrentIndex(idx)
        self._sem_correspondencia(False)

    @property
    def texto(self) -> str:
        return self._combo.currentText().strip()

    @property
    def cliente_selecionado(self) -> dict | None:
        return self._selecionado

    def alterar_opcoes(
        self, opcoes: list[tuple[int, str]], clientes: dict | None = None
    ) -> None:
        self._atualizando_opcoes = True
        self._combo.blockSignals(True)
        atual = self.valor()
        self._combo.clear()
        self._clientes = clientes or {}
        for valor, rotulo in opcoes:
            self._combo.addItem(rotulo, valor)
        idx = self._combo.findData(atual)
        if idx >= 0:
            self._combo.setCurrentIndex(idx)
        self._combo.blockSignals(False)
        self._atualizando_opcoes = False

    def _agendar(self, _texto: str = "") -> None:
        self._selecionado = None
        self._sem_correspondencia(False)
        if len(self.texto) < self.MIN_CARACTERES:
            self._timer.stop()
            self._dica.setText("")
            return
        self._estado("Buscando…", "muted")
        self._timer.start()

    def _estado(self, mensagem: str, papel: str = "muted") -> None:
        from printgest.ui.widgets import estado_atencao, estado_muted

        self.estado_mensagem = mensagem
        prefixo = "⚠" if papel == "atencao" else "•"
        self._dica.setText(f"{prefixo} {mensagem}" if mensagem else "")
        (estado_atencao if papel == "atencao" else estado_muted)(self._dica)

    def _buscar(self) -> None:
        from printgest.core import tarefas

        termo = self.texto
        if len(termo) < self.MIN_CARACTERES:
            return
        self._geracao += 1
        geracao = self._geracao

        def ok(saida: dict) -> None:
            if geracao != self._geracao:
                return
            itens = saida.get("data", []) if isinstance(saida, dict) else []
            self._clientes = {r["id"]: r for r in itens if r.get("id") is not None}
            self.alterar_opcoes(
                [(r["id"], r.get("nome_razao", "")) for r in itens],
                self._clientes,
            )
            if itens:
                self._estado(f"{len(itens)} encontrado(s)", "muted")
                nome = str(itens[0].get("nome_razao", "") or "")
                # `alterar_opcoes` limpa o combo (e com ele o texto digitado).
                # Só faz autoseleção quando o termo é prefixo do primeiro
                # resultado — caso contrário o texto é um cliente AVULSO que
                # casou parcialmente e deve ser preservado (edição de O.S./OS).
                if nome.casefold().startswith(termo.casefold()):
                    self._combo.blockSignals(True)
                    self._combo.setCurrentIndex(0)
                    self._combo.blockSignals(False)
                    self._selecionado = self._clientes.get(self.valor())
                    self._combo.setEditText(nome)
                    self._sem_correspondencia(False)
                else:
                    self._selecionado = None
                    self._combo.setEditText(termo)
                    self._sem_correspondencia(True)
            else:
                self._estado(
                    f"“{termo}”: nenhum cliente encontrado — "
                    "marque “Salvar como novo cliente”.",
                    "atencao",
                )
                self._sem_correspondencia(True)

        def erro(_msg: str, _status: int | None = None) -> None:
            if geracao != self._geracao:
                return
            self._estado("Busca indisponível — digite o nome", "atencao")

        tarefas.rodar(lambda: self._api.listar("clientes", q=termo, limit=20), ok, erro)

    def _selecionou(self) -> None:
        if getattr(self, "_atualizando_opcoes", False):
            return
        cid = self.valor()
        self._selecionado = self._clientes.get(cid) if cid is not None else None
        if self._selecionado is not None:
            self._estado("Cliente encontrado", "muted")
            self._sem_correspondencia(False)

    def habilitar(self, ligado: bool) -> None:
        super().habilitar(ligado)
        self._combo.setEditable(ligado)


class CampoCheck(CampoForm):
    def __init__(self, rotulo: str) -> None:
        # O próprio checkbox já exibe o rótulo; sem QLabel de campo (evita texto 2×).
        super().__init__(None)
        self._check = QCheckBox(rotulo)

    @property
    def widget(self) -> QCheckBox:
        return self._check

    def valor(self) -> bool:
        return self._check.isChecked()

    def definir(self, valor) -> None:
        self._check.setChecked(bool(valor))


class CampoArquivo(CampoForm):
    """Caminho de arquivo (ex.: foto) com botão para escolher no disco."""

    def __init__(
        self, rotulo: str, filtro: str = "Imagens (*.png *.jpg *.jpeg *.webp)"
    ) -> None:
        super().__init__(rotulo)
        self._filtro = filtro
        self._edicao = QLineEdit()
        self._edicao.setReadOnly(True)
        self._edicao.setPlaceholderText("Nenhum arquivo selecionado")
        botao = QPushButton("Escolher…")
        botao.setObjectName("acaoLinha")
        botao.clicked.connect(self._escolher)
        caixa = QWidget()
        linha = QHBoxLayout(caixa)
        linha.setContentsMargins(0, 0, 0, 0)
        linha.setSpacing(6)
        linha.addWidget(self._edicao, 1)
        linha.addWidget(botao)
        self._caixa = caixa

    @property
    def widget(self) -> QWidget:
        return self._caixa

    def _escolher(self) -> None:
        caminho, _ = QFileDialog.getOpenFileName(
            self._caixa, "Selecionar arquivo", "", self._filtro
        )
        if caminho:
            self._edicao.setText(caminho)

    def valor(self) -> str:
        return self._edicao.text().strip()

    def definir(self, valor) -> None:
        self._edicao.setText("" if valor is None else str(valor))

    def habilitar(self, ligado: bool) -> None:
        self._caixa.setEnabled(ligado)


def grade_campos() -> QGridLayout:
    """Grade de 2 colunas iguais; cada célula recebe rótulo acima do controle."""
    grade = QGridLayout()
    grade.setContentsMargins(0, 0, 0, 4)  # folga por seção, não só no fim
    grade.setHorizontalSpacing(16)
    grade.setVerticalSpacing(10)
    grade.setColumnStretch(0, 1)
    grade.setColumnStretch(1, 1)
    return grade


def em_volta(campo: CampoForm) -> QWidget:
    """Empilha rótulo acima do controle (padrão do formulário, evita G1)."""
    caixa = QWidget()
    coluna = QVBoxLayout(caixa)
    coluna.setContentsMargins(0, 0, 0, 0)
    coluna.setSpacing(4)
    if campo.rotulo_widget is not None:
        campo.rotulo_widget.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        coluna.addWidget(campo.rotulo_widget)
    coluna.addWidget(campo.widget)
    # Sem QSizePolicy.Fixed nem stretch aqui: em tela de 768 px o grid comprimia
    # a célula abaixo do sizeHint e rótulo/campo ficavam sobrepostos/cortados.
    campo._celula = caixa
    return caixa


def dispor_campos(grade: QGridLayout, campos: list) -> None:
    """Dispõe os campos em 2 colunas; campos marcados com `larga()` ocupam a linha.

    Campos ocultos (ex.: Tipo de Serviço) NÃO ocupam coluna: sem isso o par
    quebra e sobra um controle órfão alinhado à esquerda/direita. Um campo
    ímpar ocupa a linha inteira em vez de ficar sozinho na coluna 0.
    """
    visiveis = [c for c in campos if getattr(c, "_visivel", True)]
    linha = 0
    pendente: list = []
    for campo in visiveis:
        if getattr(campo, "largo", False):
            if pendente:
                grade.addWidget(em_volta(pendente.pop()), linha, 0, 1, 2)
                linha += 1
            grade.addWidget(em_volta(campo), linha, 0, 1, 2)
            linha += 1
            continue
        pendente.append(campo)
        if len(pendente) == 2:
            grade.addWidget(em_volta(pendente[0]), linha, 0)
            grade.addWidget(em_volta(pendente[1]), linha, 1)
            pendente = []
            linha += 1
    if pendente:
        grade.addWidget(em_volta(pendente[0]), linha, 0, 1, 2)


def formatar_moeda(valor) -> str:
    """'84.70' → 'R$ 84,70'; None/vazio → ''."""
    if valor is None or valor == "":
        return ""
    from decimal import Decimal, InvalidOperation

    texto = str(valor).strip()
    if not texto:
        return ""
    try:
        dec = Decimal(texto)
    except (InvalidOperation, ValueError):
        return texto
    inteiro, _, decimais = f"{abs(dec):.2f}".partition(".")
    inteiro = f"{int(inteiro):,}".replace(",", ".")
    sinal = "-" if dec < 0 else ""
    return f"{sinal}R$ {inteiro},{decimais}"


def formatar_percentual(valor) -> str:
    """'50.00' → '50'; '33.50' → '33,5'; None/vazio → ''."""
    if valor is None or valor == "":
        return ""
    from decimal import Decimal, InvalidOperation

    try:
        dec = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        return str(valor)
    texto = f"{dec:.2f}".rstrip("0").rstrip(".")
    return (texto or "0").replace(".", ",")


class CampoValor(CampoForm):
    """Valor numerário: prefixo (padrão 'R$') + linha de texto livre, Decimal em `valor()`.

    Aceita "1.234,56", "1234,56", "84,70", "38" — retorna Decimal; vazio vira None.
    """

    def __init__(self, rotulo: str, valor="", prefixo: str = "R$") -> None:
        super().__init__(rotulo)
        self._prefixo = prefixo

        class _EdicaoValor(QLineEdit):
            def focusInEvent(self, event):
                super().focusInEvent(event)
                from PySide6.QtCore import QTimer

                QTimer.singleShot(0, self.selectAll)

        self._edicao = _EdicaoValor(valor)
        self._edicao.setMinimumWidth(80)
        self._edicao.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        caixa = QWidget()
        linha = QHBoxLayout(caixa)
        linha.setContentsMargins(0, 0, 0, 0)
        linha.setSpacing(6)
        if prefixo:
            rot = QLabel(prefixo)
            rot.setObjectName("labelForm")
            rot.setMinimumWidth(28)
            rot.setAlignment(
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
            )
            linha.addWidget(rot)
        linha.addWidget(self._edicao, 1)
        self._caixa = caixa

    @property
    def widget(self) -> QWidget:
        return self._caixa

    def _para_decimal(self, texto: str):
        return para_decimal(texto, self._prefixo)

    def valor(self):
        from decimal import Decimal

        dec = self._para_decimal(self._edicao.text())
        return None if dec is None else Decimal(dec)

    def definir(self, valor) -> None:
        if valor is None or valor == "":
            self._edicao.clear()
            return
        t = str(valor).strip()
        if "," in t or "." not in t:
            self._edicao.setText(t)
            return
        inteiros, _, dec = t.partition(".")
        self._edicao.setText(f"{inteiros},{dec[:2]}" if dec else inteiros)

    @property
    def edicao(self) -> QLineEdit:
        return self._edicao


def adicionar_linha(grade: QGridLayout, linha: int, *campos: CampoForm):
    """Posiciona até 2 campos por linha (rótulo acima de cada controle)."""
    for coluna, campo in enumerate(campos[:2]):
        grade.addWidget(em_volta(campo), linha, coluna)


def adicionar_linha_larga(grade: QGridLayout, linha: int, campo: CampoForm):
    """Campo que ocupa as 2 colunas do formulário (ex.: grade de itens)."""
    grade.addWidget(em_volta(campo), linha, 0, 1, 2)


def data_iso(valor):
    """`date` → 'AAAA-MM-DD' (JSON-safe); None vira None."""
    if valor is None or valor == "":
        return None
    if hasattr(valor, "isoformat"):
        return valor.isoformat()
    texto = str(valor)[:10]
    return texto if texto else None


def limpo(valor):
    """Campo em branco/whitespace vira None; demais valores passam intactos.

    Usado nos `_payload` dos cadastros — o backend prefere `null` a string vazia.
    """
    if isinstance(valor, str) and valor.strip() == "":
        return None
    return valor


def numero(campo, padrao="0") -> str:
    """Valor de campo numérico como string; `None` vira `padrao`."""
    valor = campo.valor()
    return str(valor) if valor is not None else padrao


def primeiro_valor(dado: dict, *chaves: str) -> str:
    """Primeiro valor não vazio entre `chaves` (ex.: celular → telefone → e-mail)."""
    for chave in chaves:
        valor = dado.get(chave)
        if valor:
            return str(valor)
    return ""


def para_decimal(texto, prefixo="R$"):
    """Texto monetário ('1.234,56', '84,70', '38') → `Decimal`; vazio/inválido → `None`.

    Trata o padrão brasileiro: milhar com ponto e decimal com vírgula — usada
    pelos campos de valor e pela grade de itens (evita '1.500,00' virar 0).
    """
    from decimal import Decimal, InvalidOperation

    texto = str(texto).replace("\u00a0", " ").replace(prefixo, "").strip()
    if not texto:
        return None
    compacto = texto.replace(" ", "")
    if not compacto:
        return None
    if "," in compacto and "." in compacto:
        compacto = compacto.replace(".", "")
    compacto = compacto.replace(",", ".")
    try:
        return Decimal(compacto)
    except (InvalidOperation, ValueError):
        return None


def formatar_data_iso(valor) -> str:
    """'2026-09-25' (ou ISO truncado) → '25/09/2026'; vazio/inválido → ''."""
    if not valor:
        return ""
    partes = str(valor)[:10].split("-")
    if len(partes) != 3:
        return ""
    ano, mes, dia = partes
    return f"{dia}/{mes}/{ano}"


def formatar_data_hora(valor) -> str:
    """ISO 'AAAA-MM-DDTHH:MM:SS' (ou só data) → 'DD/MM/AAAA HH:MM'; vazio → ''."""
    if not valor:
        return ""
    texto = str(valor)[:19].replace("T", " ")
    partes = texto.split(" ")
    data = formatar_data_iso(partes[0])
    if not data:
        return ""
    return f"{data} {partes[1][:5]}" if len(partes) == 2 else data


def rotulo_secao(texto: str) -> QLabel:
    lbl = QLabel(texto.upper())
    lbl.setObjectName("secaoForm")
    return lbl
