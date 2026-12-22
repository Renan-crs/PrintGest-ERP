"""Módulo Configuração (PRD §1.8 / telas_e_fluxos §1.8, §2.6) — exclusivo do admin.

Quatro sub-abas:
  - **Dados da Empresa** (`PaginaEmpresa`)  — ficha única da `empresa`.
  - **Personalização** (`PaginaPersonalizacao`) — logotipo/fundo/impressoras.
  - **Reajuste de Preços** (`PaginaReajuste`) — prévia + confirmação por senha.
  - **Usuários e Níveis** (`PaginaUsuarios`) — CRUD de `/v1/usuarios`.

Padrões herdados dos Cadastros/Financeiro/Fiscal: grade densa, formulário em
painel, rodapé fixo, estados vazios e atalhos sem conflito (F10 salva, Esc
reverte; no Reajuste, F8 simula e F9 aplica). Escrita bloqueada em modo leitura.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from printgest.core import catalogos, tarefas
from printgest.core import cnpj as cnpj_util
from printgest.core.api import Api
from printgest.core.rbac import pode_abrir
from printgest.ui.formulario import (
    CampoArquivo,
    CampoCheck,
    CampoCombo,
    CampoTelefone,
    CampoTexto,
    CampoValor,
    dispor_campos,
    formatar_data_hora,
    formatar_moeda,
    formatar_percentual,
    grade_campos,
    limpo,
    rotulo_secao,
)
from printgest.ui.modulos.integracoes import PaginaIntegracoes
from printgest.ui.modulos.pagina_crud import PaginaCrud
from printgest.ui.modulos.plataforma import (
    PaginaBackup,
    PaginaConsolidacao,
    PaginaDiagnostico,
    PaginaEstacoes,
)
from printgest.ui.tabela import TabelaDensa
from printgest.ui.tema.selector import ThemeSelector
from printgest.ui.widgets import ElideLabel, badge, botao_com_atalho

_NIVEIS = [
    ("admin", "Administrador"),
    ("gerente", "Gerente"),
    ("operador", "Operador"),
    ("caixa", "Caixa"),
]
_NIVEL_ROTULO = dict(_NIVEIS)


# =============================================================== ficha única


class PaginaFicha(QWidget):
    """Ficha de registro único (sem lista): seções roláveis + rodapé fixo.

    Base de Dados da Empresa e Personalização. O rodapé fica **fora** da área
    rolável (como no `PaginaCrud`), com Reverter (Esc) e Salvar (F10).
    """

    ROTULO_PAGINA = "Ficha"
    ROTULO_SALVAR = "Salvar Alterações"

    def __init__(self, api: Api, modo_leitura: bool = False) -> None:
        super().__init__()
        self._api = api
        self._modo_leitura = modo_leitura
        self._secoes_lista = self._secoes()

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(20, 16, 20, 16)
        raiz.setSpacing(10)
        raiz.addWidget(self._barra_titulo())

        if self._modo_leitura:
            aviso = QLabel("Modo leitura: consulta habilitada, escrita bloqueada.")
            aviso.setObjectName("bannerLeitura")
            raiz.addWidget(aviso)

        self._painel_form = QScrollArea()
        self._painel_form.setWidgetResizable(True)
        self._painel_form.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        raiz.addWidget(self._painel_form, 1)

        conteudo = QWidget()
        col = QVBoxLayout(conteudo)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)
        for titulo_secao, campos in self._secoes_lista:
            if titulo_secao:
                col.addWidget(rotulo_secao(titulo_secao))
            grade = grade_campos()
            dispor_campos(grade, campos)
            col.addLayout(grade)
        col.addStretch(1)
        self._painel_form.setWidget(conteudo)

        rodape = QWidget()
        rodape.setObjectName("rodape")
        rl = QHBoxLayout(rodape)
        rl.setContentsMargins(0, 0, 0, 0)
        self._status = QLabel("")
        self._status.setObjectName("subtitulo")
        rl.addWidget(self._status, 1)
        reverter, self._btn_reverter = botao_com_atalho("Reverter", "Esc")
        salvar, self._btn_salvar = botao_com_atalho(
            self.ROTULO_SALVAR, "F10", "primary"
        )
        rl.addWidget(reverter)
        rl.addWidget(salvar)
        raiz.addWidget(rodape)

        self._btn_reverter.clicked.connect(self._reverter)
        self._btn_salvar.clicked.connect(self._salvar)
        QShortcut(QKeySequence("F10"), self, self._salvar)
        QShortcut(QKeySequence("Esc"), self, self._reverter)

        self._aplicar_modo_leitura()
        self._carregar()

    # ------------------------------------------------------------ construção

    def _barra_titulo(self) -> QWidget:
        caixa = QWidget()
        linha = QHBoxLayout(caixa)
        linha.setContentsMargins(0, 0, 0, 0)
        linha.setSpacing(12)
        titulo = ElideLabel(self.ROTULO_PAGINA)
        titulo.setObjectName("titulo")
        linha.addWidget(titulo, 1)
        for extra in self._badges_barra():
            linha.addWidget(extra)
        return caixa

    def _badges_barra(self) -> list:
        return []

    def _campos(self) -> list:
        return [campo for _titulo, campos in self._secoes_lista for campo in campos]

    def _aplicar_modo_leitura(self) -> None:
        for campo in self._campos():
            campo.habilitar(not self._modo_leitura)
        self._btn_salvar.setEnabled(not self._modo_leitura)
        self._btn_reverter.setEnabled(True)  # recarregar continua sendo leitura

    # -------------------------------------------------------------- carregar

    def _carregar(self) -> None:
        self._status.setText("Carregando…")
        tarefas.rodar(self._buscar, on_ok=self._recebido, on_erro=self._erro_carga)

    def _recebido(self, dado: dict) -> None:
        self._preencher(dado or {})
        self._status.setText("")

    def _erro_carga(self, msg: str) -> None:
        self._status.setText("")
        QMessageBox.warning(self, "Configuração", msg)

    def _reverter(self) -> None:
        self._carregar()

    # ---------------------------------------------------------------- salvar

    def _salvar(self) -> None:
        if self._modo_leitura:
            return
        problema = self._validar()
        if problema:
            msg, campo = problema
            QMessageBox.warning(self, "Validação", msg)
            campo.widget.setFocus()
            return
        self._btn_salvar.setEnabled(False)  # trava contra duplo envio (F10 + clique)
        self._status.setText("Salvando…")
        tarefas.rodar(
            self._executar_salvar, on_ok=self._salvo, on_erro=self._erro_salvar
        )

    def _salvo(self, dado: dict) -> None:
        self._preencher(dado or {})
        self._btn_salvar.setEnabled(not self._modo_leitura)
        self._status.setText("Alterações salvas.")

    def _erro_salvar(self, msg: str, status: int | None = None) -> None:
        self._btn_salvar.setEnabled(not self._modo_leitura)
        self._status.setText("")
        QMessageBox.critical(self, "Não foi possível salvar", msg)

    # ----------------------------------------------------------------- hooks

    def _secoes(self):
        raise NotImplementedError

    def _buscar(self) -> dict:
        return self._api.empresa()

    def _executar_salvar(self) -> dict:
        return self._api.atualizar_empresa(self._payload())

    def _preencher(self, dado: dict) -> None:
        raise NotImplementedError

    def _payload(self) -> dict:
        raise NotImplementedError

    def _validar(self):
        return None


# ============================================================ dados da empresa


class PaginaEmpresa(PaginaFicha):
    ROTULO_PAGINA = "Dados da Empresa"

    def _secoes(self):
        self._razao = CampoTexto("Razão social", maximo=200).obrigatorio()
        self._fantasia = CampoTexto("Nome fantasia", maximo=120)
        # CHAR(14) no banco: aceita CNPJ colado com máscara e preserva letras
        # do alfanumérico. O tipo de estabelecimento vem do servidor e é
        # INDEPENDENTE do papel da instalação (tela Filiais).
        self._cnpj = CampoTexto("CNPJ", maximo=14, cnpj=True)
        self._tipo_estabelecimento = CampoTexto(
            "Tipo de estabelecimento (Receita)", readonly=True
        )
        self._fonte_tipo_estabelecimento = CampoTexto(
            "Fonte da classificação", readonly=True
        )
        self._ie = CampoTexto("Inscrição estadual", maximo=20)
        self._im = CampoTexto("Inscrição municipal", maximo=20)
        self._regime = CampoTexto("Regime tributário", maximo=60)
        self._cnae = CampoTexto("CNAE fiscal", maximo=10)
        self._ambiente = CampoCombo(
            "Ambiente fiscal", [("h", "Homologação"), ("p", "Produção")]
        )
        self._logradouro = CampoTexto("Logradouro", maximo=160)
        self._numero = CampoTexto("Número", maximo=12)
        self._complemento = CampoTexto("Complemento", maximo=80)
        self._bairro = CampoTexto("Bairro", maximo=80)
        self._cidade = CampoTexto("Cidade", maximo=80)
        self._uf = CampoTexto("UF", maximo=2, caixa_alta=True)
        self._cep = CampoTexto("CEP", maximo=8, apenas_digitos=True)
        self._telefone = CampoTelefone("Telefone")
        self._email = CampoTexto("E-mail", maximo=120)
        self._site = CampoTexto("Site", maximo=160)
        return [
            (
                "Identificação",
                [
                    self._razao,
                    self._fantasia,
                    self._cnpj,
                    self._tipo_estabelecimento,
                    self._fonte_tipo_estabelecimento,
                    self._ie,
                    self._im,
                    self._regime,
                    self._cnae,
                    self._ambiente,
                ],
            ),
            (
                "Endereço",
                [
                    self._logradouro,
                    self._numero,
                    self._complemento,
                    self._bairro,
                    self._cidade,
                    self._uf,
                    self._cep,
                ],
            ),
            ("Contato", [self._telefone, self._email, self._site]),
        ]

    def _preencher(self, dado: dict) -> None:
        self._razao.definir(dado.get("razao_social"))
        self._fantasia.definir(dado.get("nome_fantasia"))
        self._cnpj.definir(dado.get("cnpj"))
        self._tipo_estabelecimento.definir(dado.get("tipo_estabelecimento") or "—")
        self._fonte_tipo_estabelecimento.definir(
            dado.get("fonte_tipo_estabelecimento") or "—"
        )
        self._ie.definir(dado.get("inscricao_estadual"))
        self._im.definir(dado.get("inscricao_municipal"))
        self._regime.definir(dado.get("regime_tributario"))
        self._cnae.definir(dado.get("cnae_fiscal"))
        self._ambiente.definir(dado.get("ambiente_fiscal") or "h")
        self._logradouro.definir(dado.get("logradouro"))
        self._numero.definir(dado.get("numero"))
        self._complemento.definir(dado.get("complemento"))
        self._bairro.definir(dado.get("bairro"))
        self._cidade.definir(dado.get("cidade"))
        self._uf.definir(dado.get("uf"))
        self._cep.definir(dado.get("cep"))
        self._telefone.definir(dado.get("telefone"))
        self._email.definir(dado.get("email"))
        self._site.definir(dado.get("website"))

    def _validar(self):
        if not self._razao.valido():
            return ("Informe a razão social.", self._razao)
        cnpj = self._cnpj.valor()
        if cnpj and not cnpj_util.formato_valido(cnpj):
            return ("O CNPJ deve ter 14 caracteres (0-9/A-Z).", self._cnpj)
        return None

    def _payload(self) -> dict:
        return {
            "razao_social": self._razao.valor(),
            "nome_fantasia": limpo(self._fantasia.valor()),
            "cnpj": limpo(self._cnpj.valor()),
            "inscricao_estadual": limpo(self._ie.valor()),
            "inscricao_municipal": limpo(self._im.valor()),
            "regime_tributario": limpo(self._regime.valor()),
            "cnae_fiscal": limpo(self._cnae.valor()),
            "ambiente_fiscal": self._ambiente.valor() or "h",
            "logradouro": limpo(self._logradouro.valor()),
            "numero": limpo(self._numero.valor()),
            "complemento": limpo(self._complemento.valor()),
            "bairro": limpo(self._bairro.valor()),
            "cidade": limpo(self._cidade.valor()),
            "uf": limpo(self._uf.valor()),
            "cep": limpo(self._cep.valor()),
            "telefone": limpo(self._telefone.valor()),
            "email": limpo(self._email.valor()),
            "website": limpo(self._site.valor()),
        }


# =============================================================== personalização


class PaginaPersonalizacao(PaginaFicha):
    ROTULO_PAGINA = "Personalização"

    def __init__(self, api: Api, modo_leitura: bool = False) -> None:
        super().__init__(api, modo_leitura)
        self._inserir_secoes_locais()

    def _inserir_secoes_locais(self) -> None:
        """Seções de preferência LOCAL (QSettings por usuário do Windows).

        Tema Claro/Escuro/Automático (U1) e inicialização com o Windows
        (0.6.39) não passam pela ficha/salvar do servidor. Sem manager de
        tema vivo (testes, uso fora do main) a seção de aparência não
        aparece, mas a de inicialização sempre.
        """
        from printgest.core import inicializacao

        conteudo = self._painel_form.widget()
        if conteudo is None or conteudo.layout() is None:
            return
        posicao = 0
        instancia = QApplication.instance()
        gerenciador = (
            instancia.property("themeManager") if instancia is not None else None
        )
        if gerenciador is not None:
            caixa = QWidget()
            coluna = QVBoxLayout(caixa)
            coluna.setContentsMargins(0, 0, 0, 0)
            coluna.setSpacing(6)
            coluna.addWidget(rotulo_secao("Aparência"))
            linha = QHBoxLayout()
            linha.addWidget(QLabel("Tema"))
            self._seletor_tema = ThemeSelector(gerenciador)
            linha.addWidget(self._seletor_tema, 1)
            coluna.addLayout(linha)
            dica = QLabel(
                "Automático segue o tema do Windows, inclusive com o app aberto. "
                "A escolha vale nesta estação para este usuário do Windows."
            )
            dica.setWordWrap(True)
            coluna.addWidget(dica)
            conteudo.layout().insertWidget(posicao, caixa)
            posicao += 1

        caixa_init = QWidget()
        coluna_init = QVBoxLayout(caixa_init)
        coluna_init.setContentsMargins(0, 0, 0, 0)
        coluna_init.setSpacing(6)
        coluna_init.addWidget(rotulo_secao("Inicialização"))
        self._inicio_windows = QCheckBox("Iniciar o PrintGest junto com o Windows")
        # Padrão LIGADO (instalador cria a entrada); a escolha aqui manda.
        self._inicio_windows.setChecked(inicializacao.esta_habilitada())
        self._inicio_windows.toggled.connect(inicializacao.definir)
        coluna_init.addWidget(self._inicio_windows)
        dica_init = QLabel(
            "Ligado por padrão. Desmarcado, o PrintGest não abre sozinho no "
            "próximo boot do Windows (vale para este usuário do Windows)."
        )
        dica_init.setWordWrap(True)
        coluna_init.addWidget(dica_init)
        conteudo.layout().insertWidget(posicao, caixa_init)

    def _secoes(self):
        self._logotipo = CampoArquivo("Logotipo")
        self._fundo = CampoArquivo("Fundo de tela")
        self._matricial = CampoTexto("Impressora matricial", maximo=160)
        self._cupom = CampoTexto("Impressora de cupom", maximo=160)
        return [
            ("Marca", [self._logotipo, self._fundo]),
            ("Impressão", [self._matricial, self._cupom]),
        ]

    def _preencher(self, dado: dict) -> None:
        self._logotipo.definir(dado.get("logotipo_path"))
        self._fundo.definir(dado.get("fundo_tela_path"))
        self._matricial.definir(dado.get("impressora_matricial"))
        self._cupom.definir(dado.get("impressora_cupom"))

    def _payload(self) -> dict:
        # Atualização parcial: toca só as chaves de personalização.
        return {
            "logotipo_path": limpo(self._logotipo.valor()),
            "fundo_tela_path": limpo(self._fundo.valor()),
            "impressora_matricial": limpo(self._matricial.valor()),
            "impressora_cupom": limpo(self._cupom.valor()),
        }


# =========================================================== reajuste em bloco


class PaginaReajuste(QWidget):
    """Reajuste de Preços em Bloco (§2.6): prévia obrigatória + senha ao aplicar."""

    def __init__(self, api: Api, modo_leitura: bool = False) -> None:
        super().__init__()
        self._api = api
        self._modo_leitura = modo_leitura
        self._previa: dict | None = None
        self._categorias: list[tuple[int, str]] = []

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(20, 16, 20, 16)
        raiz.setSpacing(10)
        raiz.addWidget(self._barra_titulo())

        if self._modo_leitura:
            aviso = QLabel(
                "Modo leitura: a simulação e a aplicação do reajuste estão bloqueadas."
            )
            aviso.setObjectName("bannerLeitura")
            raiz.addWidget(aviso)

        raiz.addWidget(self._painel_parametros())

        self._resumo = QLabel("Clique em Simular para ver a prévia do reajuste.")
        self._resumo.setObjectName("subtitulo")
        self._resumo.setWordWrap(True)
        raiz.addWidget(self._resumo)

        self._tabela = TabelaDensa(
            ["codigo", "nome", "preco_antes", "preco_depois", "variacao"],
            ["Código", "Produto", "Antes", "Depois", "Variação"],
            [2, 6, 2, 2, 2],
        )
        self._tabela.formata = self._formatar_previa
        self._tabela.estado_vazio(
            "Nenhuma prévia gerada. Ajuste os critérios e clique em Simular (F8)."
        )
        # Sem stretch=1: a prévia não comprime o card de parâmetros em 768 px.
        self._tabela.setMinimumHeight(180)
        self._tabela.setMaximumHeight(280)
        raiz.addWidget(self._tabela, 0)

        raiz.addWidget(self._painel_historico())
        raiz.addStretch(1)

        QShortcut(QKeySequence("F8"), self, self._simular)
        QShortcut(QKeySequence("F9"), self, self._aplicar)

        self._criterio.definir("todos")
        self._tipo.definir("percentual")
        self._aplicar_modo_leitura()
        self._tipo_mudou()
        self._criterio_mudou()
        self._carregar_categorias()
        self._carregar_historico()

    # ------------------------------------------------------------ construção

    def _barra_titulo(self) -> QWidget:
        caixa = QWidget()
        linha = QHBoxLayout(caixa)
        linha.setContentsMargins(0, 0, 0, 0)
        linha.setSpacing(12)
        titulo = ElideLabel("Reajuste de Preços em Bloco")
        titulo.setObjectName("titulo")
        linha.addWidget(titulo, 1)
        selo = badge("AUDITADO", "primary")
        selo.setToolTip(
            "A aplicação exige senha de administrador e registra cada reajuste "
            "na trilha de auditoria."
        )
        selo.setAccessibleName("Reajuste auditado")
        linha.addWidget(selo)
        return caixa

    def _painel_parametros(self) -> QWidget:
        card = QWidget()
        card.setObjectName("card")
        col = QVBoxLayout(card)
        col.setContentsMargins(16, 14, 16, 14)
        col.setSpacing(10)
        col.addWidget(rotulo_secao("Parâmetros do reajuste"))

        self._criterio = CampoCombo(
            "Critério",
            [("todos", "Todos os produtos"), ("categoria", "Por categoria")],
        )
        self._categoria = CampoCombo("Categoria", [])
        self._tipo = CampoCombo(
            "Tipo",
            [("percentual", "Percentual (%)"), ("valor_fixo", "Valor fixo (R$)")],
        )
        self._valor = CampoValor("Valor", prefixo="")
        self._valor.edicao.setPlaceholderText("Ex.: 10 (para 10%)")
        self._criterio.widget.currentIndexChanged.connect(self._criterio_mudou)
        self._tipo.widget.currentIndexChanged.connect(self._tipo_mudou)

        # Grade de 2 colunas iguais com rótulo acima do controle — evita sobreposição
        # e mantém alinhamento consistente em qualquer largura de tela.
        grade = grade_campos()
        dispor_campos(grade, [self._criterio, self._categoria, self._tipo, self._valor])
        col.addLayout(grade)

        self._resumo_criterios = QLabel("")
        self._resumo_criterios.setObjectName("subtitulo")
        self._resumo_criterios.setWordWrap(True)
        col.addWidget(self._resumo_criterios)

        botoes = QHBoxLayout()
        botoes.setContentsMargins(0, 0, 0, 0)
        botoes.addStretch(1)
        simular, self._btn_simular = botao_com_atalho("Simular", "F8")
        aplicar, self._btn_aplicar = botao_com_atalho(
            "Aplicar reajuste", "F9", "primary"
        )
        self._btn_simular.clicked.connect(self._simular)
        self._btn_aplicar.clicked.connect(self._aplicar)
        botoes.addWidget(simular)
        botoes.addWidget(aplicar)
        col.addLayout(botoes)
        return card

    def _painel_historico(self) -> QWidget:
        card = QWidget()
        card.setObjectName("card")
        col = QVBoxLayout(card)
        col.setContentsMargins(16, 12, 16, 12)
        col.setSpacing(6)
        col.addWidget(rotulo_secao("Últimos reajustes (trilha de auditoria)"))
        self._historico = TabelaDensa(
            [
                "executado_em",
                "usuario_nome",
                "criterio",
                "tipo_reajuste",
                "valor_reajuste",
                "itens_afetados",
            ],
            ["Data", "Usuário", "Critério", "Tipo", "Valor", "Itens"],
            [3, 3, 3, 2, 2, 1],
        )
        self._historico.formata = self._formatar_historico
        self._historico.estado_vazio("Carregando…")
        self._historico.setMinimumHeight(120)
        col.addWidget(self._historico)
        return card

    def _formatar_historico(self, dado: dict, chave: str) -> str:
        if chave == "executado_em":
            return formatar_data_hora(dado.get(chave))
        if chave == "valor_reajuste":
            if dado.get("tipo_reajuste") == "percentual":
                return f"{formatar_percentual(dado.get(chave))}%"
            return formatar_moeda(dado.get(chave))
        if chave == "tipo_reajuste":
            return "Percentual" if dado.get(chave) == "percentual" else "Valor fixo"
        valor = dado.get(chave)
        return "" if valor is None else str(valor)

    # ---------------------------------------------------------------- estado

    def _aplicar_modo_leitura(self) -> None:
        self._btn_simular.setEnabled(not self._modo_leitura)
        self._btn_aplicar.setEnabled(False)
        self._valor.habilitar(not self._modo_leitura)
        self._criterio.habilitar(not self._modo_leitura)
        self._tipo.habilitar(not self._modo_leitura)
        self._categoria.habilitar(
            not self._modo_leitura and self._criterio.valor() == "categoria"
        )

    def _atualizar_resumo_criterios(self) -> None:
        criterio = (
            "Todos os produtos"
            if self._criterio.valor() == "todos"
            else f"Por categoria: {self._categoria.widget.currentText()}"
        )
        tipo = (
            "Percentual (%)"
            if self._tipo.valor() == "percentual"
            else "Valor fixo (R$)"
        )
        self._resumo_criterios.setText(f"Critérios: {criterio} · {tipo}")

    def _criterio_mudou(self) -> None:
        self._categoria.habilitar(
            not self._modo_leitura and self._criterio.valor() == "categoria"
        )
        self._atualizar_resumo_criterios()

    def _tipo_mudou(self) -> None:
        if self._tipo.valor() == "percentual":
            self._valor.edicao.setPlaceholderText("Ex.: 10 (para 10%)")
        else:
            self._valor.edicao.setPlaceholderText("Ex.: 5,00 (por produto)")
        self._atualizar_resumo_criterios()

    # ------------------------------------------------------------ categorias

    def _carregar_categorias(self) -> None:
        catalogos.carregar(
            "categorias",
            lambda: self._api.listar("categorias", limit=1000),
            on_ok=self._categorias_recebidas,
        )

    def _categorias_recebidas(self, saida: dict) -> None:
        dados = saida.get("data", [])
        self._categorias = [(r["id"], r["nome"]) for r in dados]
        self._categoria.alterar_opcoes(
            [(None, "Selecione a categoria"), *self._categorias]
        )
        self._atualizar_resumo_criterios()

    # --------------------------------------------------------------- payload

    def _payload(self) -> dict:
        valor = self._valor.valor()
        return {
            "criterio": self._criterio.valor(),
            "categoria_id": (
                self._categoria.valor()
                if self._criterio.valor() == "categoria"
                else None
            ),
            "tipo_reajuste": self._tipo.valor(),
            "valor": str(valor) if valor is not None else "0",
        }

    def _validar(self) -> bool:
        valor = self._valor.valor()
        if valor is None or valor <= 0:
            QMessageBox.warning(
                self, "Reajuste", "Informe um valor de reajuste maior que zero."
            )
            self._valor.edicao.setFocus()
            return False
        if self._criterio.valor() == "categoria" and self._categoria.valor() is None:
            QMessageBox.warning(self, "Reajuste", "Selecione a categoria do reajuste.")
            self._categoria.widget.setFocus()
            return False
        return True

    # --------------------------------------------------------------- simular

    def _simular(self) -> None:
        if self._modo_leitura or not self._validar():
            return
        self._btn_simular.setEnabled(False)
        self._btn_aplicar.setEnabled(False)
        self._resumo.setText("Simulando…")
        tarefas.rodar(
            lambda: self._api.simular_reajuste(self._payload()),
            on_ok=self._previa_recebida,
            on_erro=self._erro,
        )

    def _previa_recebida(self, dados: dict) -> None:
        self._previa = dados
        self._tabela.preencher(dados.get("itens", []))
        afetados = dados.get("afetados", 0)
        bloqueados = dados.get("bloqueados", 0)
        self._resumo.setText(
            f"Prévia: {afetados} produto(s) elegível(is) · "
            f"{bloqueados} bloqueado(s) para reajuste (protegidos)."
        )
        self._btn_simular.setEnabled(not self._modo_leitura)
        self._btn_aplicar.setEnabled(afetados > 0 and not self._modo_leitura)

    # --------------------------------------------------------------- aplicar

    def _aplicar(self) -> None:
        if self._modo_leitura or self._previa is None or not self._previa.get("itens"):
            QMessageBox.warning(
                self, "Reajuste", "Gere a simulação (F8) antes de aplicar o reajuste."
            )
            return
        senha, ok = QInputDialog.getText(
            self,
            "Confirmar reajuste",
            "Senha do administrador:",
            QLineEdit.EchoMode.Password,
        )
        if not ok or not senha:
            return
        self._btn_aplicar.setEnabled(False)
        self._resumo.setText("Aplicando…")
        payload = {**self._payload(), "senha": senha}
        tarefas.rodar(
            lambda: self._api.aplicar_reajuste(payload),
            on_ok=self._aplicado,
            on_erro=self._erro,
        )

    def _aplicado(self, dados: dict) -> None:
        afetados = dados.get("afetados", 0)
        self._resumo.setText(f"Reajuste aplicado em {afetados} produto(s).")
        self._previa = None
        self._tabela.limpar()
        self._tabela.estado_vazio(
            "Reajuste aplicado. Gere uma nova prévia para reajustar novamente."
        )
        self._btn_simular.setEnabled(not self._modo_leitura)
        self._btn_aplicar.setEnabled(False)
        self._carregar_historico()
        QMessageBox.information(
            self,
            "Reajuste aplicado",
            f"{afetados} produto(s) reajustado(s) com sucesso.",
        )

    def _erro(self, msg: str) -> None:
        self._resumo.setText("")
        self._btn_simular.setEnabled(not self._modo_leitura)
        self._btn_aplicar.setEnabled(
            bool(self._previa and self._previa.get("itens")) and not self._modo_leitura
        )
        QMessageBox.critical(self, "Reajuste", msg)

    # -------------------------------------------------------------- histórico

    def _carregar_historico(self) -> None:
        tarefas.rodar(
            lambda: self._api.reajuste_historico(limit=5),
            on_ok=self._historico_recebido,
            on_erro=lambda _msg: self._historico.estado_vazio(
                "Não foi possível carregar o histórico."
            ),
        )

    def _historico_recebido(self, saida: dict) -> None:
        linhas = saida.get("data", [])
        if not linhas:
            self._historico.estado_vazio("Nenhum reajuste registrado ainda.")
            return
        self._historico.preencher(linhas)

    # -------------------------------------------------------------- formatação

    def _formatar_previa(self, dado: dict, chave: str) -> str:
        if chave in ("preco_antes", "preco_depois"):
            return formatar_moeda(dado.get(chave))
        if chave == "variacao":
            return self._variacao(dado.get("preco_antes"), dado.get("preco_depois"))
        valor = dado.get(chave, "")
        return "" if valor is None else str(valor)

    @staticmethod
    def _variacao(antes, depois) -> str:
        try:
            antes_dec = Decimal(str(antes))
            depois_dec = Decimal(str(depois))
        except (InvalidOperation, TypeError, ValueError):
            return ""
        if antes_dec == 0:
            return "—"
        pct = (depois_dec - antes_dec) / antes_dec * 100
        sinal = "+" if pct > 0 else ""
        return f"{sinal}{pct:.1f}%".replace(".", ",")


# ============================================================== usuários níveis


class PaginaUsuarios(PaginaCrud):
    """Gestão de usuários e níveis de acesso (`/v1/usuarios`, exclusivo admin)."""

    ENTIDADE = "usuarios"
    ROTULO_PAGINA = "Usuários e Níveis de Acesso"
    ROTULO_NOVO = "Novo Usuário"
    GRUPO_LISTA = "USUÁRIOS"
    LUGAR_BUSCA = "Buscar por nome, login ou e-mail..."
    CAMPO_NOME = "nome"
    CHAVES = [
        "id",
        "nome",
        "login",
        "nivel_acesso",
        "email",
        "ativo",
        "funcionario_id",
        "primeiro_acesso",
        "bloqueado_em",
    ]
    COLUNAS = [
        "Nº",
        "Nome",
        "Login",
        "Nível",
        "E-mail",
        "Ativo",
        "Funcionário",
        "1º acesso",
        "Bloqueado",
    ]
    PESOS = [1, 4, 3, 2, 4, 1, 2, 2, 2]
    CHAVE_FILTRO = "nivel_acesso"
    FILTROS = [
        ("", "Todos"),
        ("admin", "Administrador"),
        ("gerente", "Gerente"),
        ("operador", "Operador"),
        ("caixa", "Caixa"),
    ]
    FILTRO_LOCAL = True  # /v1/usuarios não filtra por nível no servidor

    def _secoes(self):
        self._nome = CampoTexto("Nome", maximo=120).obrigatorio()
        self._login = CampoTexto("Login", maximo=60)
        self._email = CampoTexto("E-mail", maximo=120)
        self._nivel = CampoCombo("Nível de acesso", _NIVEIS)
        self._ativo = CampoCheck("Ativo")
        self._senha = CampoTexto("Senha", maximo=128)
        return [
            ("Identificação", [self._nome, self._email]),
            ("Acesso", [self._login, self._nivel, self._ativo, self._senha]),
        ]

    def _preencher_campos(self, dado: dict) -> None:
        self._nome.definir(dado.get("nome"))
        self._login.definir(dado.get("login"))
        self._login.habilitar(False)  # login é imutável depois de criado
        self._email.definir(dado.get("email"))
        self._nivel.definir(dado.get("nivel_acesso"))
        self._ativo.definir(dado.get("ativo"))
        self._senha.definir("")
        self._senha.widget.setPlaceholderText(
            "Deixe em branco para manter a senha atual"
        )
        if hasattr(self, "_btn_desbloquear"):
            self._btn_desbloquear.setEnabled(
                not self._modo_leitura
                and self._bloqueado_ate(dado.get("bloqueado_em")) is not None
            )
        if hasattr(self, "_btn_gerar_codigo"):
            # Cobre também o código EXPIRADO: a API rotaciona sempre que a
            # conta está em primeiro acesso (antes só o "sem código", legado).
            em_primeiro_acesso = bool(dado.get("primeiro_acesso")) or bool(
                dado.get("sem_codigo_primeiro_acesso")
            )
            self._btn_gerar_codigo.setEnabled(
                not self._modo_leitura and em_primeiro_acesso
            )

    def _padroes_do_form(self) -> None:
        self._nivel.definir("operador")
        self._ativo.definir(True)
        if hasattr(self, "_btn_desbloquear"):
            self._btn_desbloquear.setEnabled(False)
            self._btn_desbloquear.setVisible(False)
        if hasattr(self, "_btn_gerar_codigo"):
            self._btn_gerar_codigo.setEnabled(False)
            self._btn_gerar_codigo.setVisible(False)
        self._login.habilitar(not self._modo_leitura)
        self._senha.widget.setPlaceholderText("Mínimo de 8 caracteres")

    def _validar(self):
        if not self._nome.valido():
            return ("Informe o nome do usuário.", self._nome)
        senha = self._senha.valor()
        if self._editando_id is None:
            if not self._login.valor():
                return ("Informe o login de acesso.", self._login)
            if len(senha) < 8:
                return ("A senha precisa ter ao menos 8 caracteres.", self._senha)
        elif senha and len(senha) < 8:
            return ("A senha precisa ter ao menos 8 caracteres.", self._senha)
        return None

    def _payload(self) -> dict:
        dados = {
            "nome": self._nome.valor(),
            "email": limpo(self._email.valor()),
            "nivel_acesso": self._nivel.valor(),
            "ativo": self._ativo.valor(),
        }
        senha = self._senha.valor()
        if self._editando_id is None:
            dados["login"] = self._login.valor()
            dados["senha"] = senha
        elif senha:
            dados["senha"] = senha
        return dados

    @staticmethod
    def _bloqueado_ate(valor: object) -> datetime | None:
        """Instante do bloqueio se ainda estiver vigente; senão `None`."""
        if not valor:
            return None
        try:
            momento = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        except ValueError:
            return None
        if momento.tzinfo is None:
            momento = momento.replace(tzinfo=UTC)
        agora = datetime.now(UTC)
        return momento if momento > agora else None

    def _acao_extra(self):
        botao = QPushButton("Desbloquear")
        botao.setMinimumHeight(40)
        botao.setAccessibleName("Desbloquear usuário")
        botao.setToolTip("Limpa o bloqueio por excesso de tentativas de login")
        botao.clicked.connect(self._desbloquear)
        self._btn_desbloquear = botao
        botao_codigo = QPushButton("Gerar código 1º acesso")
        botao_codigo.setMinimumHeight(40)
        botao_codigo.setMinimumWidth(200)
        botao_codigo.setAccessibleName("Gerar código de primeiro acesso")
        botao_codigo.setToolTip(
            "Emite (ou renova) o código de posse de 7 dias para conta em "
            "primeiro acesso e exibe uma única vez para entregar ao usuário"
        )
        botao_codigo.clicked.connect(self._gerar_codigo)
        self._btn_gerar_codigo = botao_codigo
        return [botao, botao_codigo]

    def _gerar_codigo(self) -> None:
        if self._modo_leitura or self._editando_id is None:
            return
        item_id = self._editando_id

        def ok(saida) -> None:
            codigo = (saida or {}).get("codigo", "")
            QMessageBox.information(
                self,
                "Código de primeiro acesso",
                f"Código (entregue ao usuário, válido por 7 dias): {codigo}",
            )
            self.recarregar(self._busca.texto(), self._offset)

        def erro(msg: str) -> None:
            QMessageBox.warning(self, "Usuários", msg)

        tarefas.rodar(
            lambda: self._api.acao(
                "usuarios", item_id, "gerar-codigo-primeiro-acesso", {}
            ),
            ok,
            erro,
            dono=self,
        )

    def _desbloquear(self) -> None:
        if self._modo_leitura or self._editando_id is None:
            return
        item_id = self._editando_id

        def ok(_saida) -> None:
            QMessageBox.information(self, "Usuários", "Usuário desbloqueado.")
            self.recarregar(self._busca.texto(), self._offset)

        def erro(msg: str) -> None:
            QMessageBox.warning(self, "Usuários", msg)

        tarefas.rodar(
            lambda: self._api.acao("usuarios", item_id, "desbloquear", {}),
            ok,
            erro,
            dono=self,
        )

    def _formatar_texto(self, dado: dict, chave: str) -> str:
        if chave == "nivel_acesso":
            return _NIVEL_ROTULO.get(dado.get(chave), str(dado.get(chave) or ""))
        if chave == "ativo":
            return "Sim" if dado.get(chave) else "Não"
        if chave == "funcionario_id":
            valor = dado.get(chave)
            return f"#{valor:05d}" if isinstance(valor, int) else "Não"
        if chave == "primeiro_acesso":
            if not dado.get(chave):
                return "—"
            return (
                "Pendente (sem código — legado)"
                if dado.get("sem_codigo_primeiro_acesso")
                else "Pendente"
            )
        if chave == "bloqueado_em":
            ate = self._bloqueado_ate(dado.get(chave))
            return ate.strftime("%d/%m %H:%M") if ate is not None else "—"
        return super()._formatar_texto(dado, chave)


# ==================================================================== host


class PaginaIbsCbs(QWidget):
    """Alíquotas IBS/CBS informadas pelo contador (LC 214/2025).

    Nenhum valor é sugerido pelo sistema: a gráfica só registra o que o
    contador informou para o CNAE, com vigência. O envio ao gateway fiscal é
    desligado por padrão (`PRINTGEST_FISCAL_ENVIAR_IBS_CBS`).
    """

    ROTULO_PAGINA = "IBS/CBS — Reforma Tributária"

    def __init__(self, api: Api, modo_leitura: bool = False) -> None:
        super().__init__()
        self._api = api
        self._modo_leitura = modo_leitura
        col = QVBoxLayout(self)
        col.setContentsMargins(20, 16, 20, 16)
        col.setSpacing(10)

        aviso = QLabel(
            "A partir de 01/01/2027 o IBSCBS (IVA Dual) substitui ICMS/ISS e "
            "PIS/COFINS. Informe aqui as alíquotas que o contador apurou para o "
            "CNAE da gráfica. O sistema não calcula nem sugere alíquota."
        )
        aviso.setObjectName("bannerLeitura")
        aviso.setWordWrap(True)
        col.addWidget(aviso)

        grade = QGridLayout()
        grade.setHorizontalSpacing(12)
        grade.setVerticalSpacing(8)
        self._cnae = CampoTexto("CNAE", maximo=10).obrigatorio()
        self._fonte = CampoCombo(
            "Fonte",
            [
                ("contador", "Informada pelo contador"),
                ("receita", "Conferida na calculadora da Receita"),
            ],
        )
        self._cbs = CampoTexto("CBS % (União)", maximo=8)
        self._ibs_uf = CampoTexto("IBS % (UF)", maximo=8)
        self._ibs_mun = CampoTexto("IBS % (Município)", maximo=8)
        self._inicio = CampoTexto("Vigência início (AAAA-MM-DD)", maximo=10)
        self._inicio.definir("2027-01-01")
        self._fim = CampoTexto("Vigência fim (opcional)", maximo=10)
        self._obs = CampoTexto("Observações", maximo=500)
        for campo, posicao in (
            (self._cnae, (0, 0)),
            (self._fonte, (0, 1)),
            (self._cbs, (1, 0)),
            (self._ibs_uf, (1, 1)),
            (self._ibs_mun, (2, 0)),
            (self._inicio, (2, 1)),
            (self._fim, (3, 0)),
            (self._obs, (3, 1)),
        ):
            grade.addWidget(campo.widget, *posicao)
        col.addLayout(grade)

        self._btn_salvar = QPushButton("Salvar alíquota (F10)")
        self._btn_salvar.setEnabled(not modo_leitura)
        self._btn_salvar.clicked.connect(self._salvar)
        col.addWidget(self._btn_salvar)
        QShortcut(QKeySequence("F10"), self, self._salvar)

        self._tabela = TabelaDensa(
            [
                "id",
                "cnae",
                "cbs_pct",
                "ibs_uf_pct",
                "ibs_municipio_pct",
                "vigencia_inicio",
                "vigencia_fim",
                "fonte",
            ],
            ["Nº", "CNAE", "CBS %", "IBS UF %", "IBS Mun %", "Início", "Fim", "Fonte"],
            [1, 3, 2, 2, 2, 3, 3, 3],
        )
        col.addWidget(self._tabela, 1)
        self.recarregar()

    def _payload(self) -> dict:
        corpo = {
            "cnae": limpo(self._cnae.valor()),
            "fonte": self._fonte.valor(),
            "vigencia_inicio": limpo(self._inicio.valor()),
            "vigencia_fim": limpo(self._fim.valor()) or None,
            "observacoes": limpo(self._obs.valor()) or None,
        }
        for chave, campo in (
            ("cbs_pct", self._cbs),
            ("ibs_uf_pct", self._ibs_uf),
            ("ibs_municipio_pct", self._ibs_mun),
        ):
            texto = (campo.valor() or "").strip().replace(",", ".")
            if texto:
                try:
                    corpo[chave] = str(Decimal(texto))
                except InvalidOperation:
                    QMessageBox.warning(self, "IBS/CBS", f"{chave} inválida.")
                    return {}
        return corpo

    def recarregar(self) -> None:
        def ok(saida: dict) -> None:
            self._tabela.preencher(saida.get("data", []))

        tarefas.rodar(
            self._api.ibs_cbs_aliquotas,
            on_ok=ok,
            on_erro=lambda msg: QMessageBox.warning(self, "IBS/CBS", msg),
        )

    def _salvar(self) -> None:
        if self._modo_leitura:
            return
        corpo = self._payload()
        if not corpo:
            return
        if not corpo["vigencia_inicio"]:
            QMessageBox.warning(self, "IBS/CBS", "Informe a vigência inicial.")
            return

        def ok(_saida: dict) -> None:
            QMessageBox.information(self, "IBS/CBS", "Alíquota registrada com sucesso.")
            self.recarregar()

        tarefas.rodar(
            lambda: self._api.criar_ibs_cbs_aliquota(corpo),
            on_ok=ok,
            on_erro=lambda msg: QMessageBox.warning(self, "IBS/CBS", msg),
        )


class PaginaConfiguracoes(QWidget):
    """Menu "Configurações": hospeda as sub-abas conforme o perfil do usuário."""

    def __init__(
        self, api: Api, modo_leitura: bool = False, nivel: str | None = None
    ) -> None:
        super().__init__()
        self._api = api
        self._modo_leitura = modo_leitura
        candidatas = [
            ("dados_empresa", "Dados da Empresa", PaginaEmpresa),
            ("ibs_cbs", "IBS/CBS", PaginaIbsCbs),
            ("personalizacao", "Personalização", PaginaPersonalizacao),
            ("reajuste_bloco", "Reajuste de Preços", PaginaReajuste),
            ("usuarios", "Usuários e Níveis", PaginaUsuarios),
            ("integracoes", "Integrações", PaginaIntegracoes),
            ("estacoes", "Estações", PaginaEstacoes),
            ("backup", "Backup", PaginaBackup),
            ("diagnostico", "Diagnóstico", PaginaDiagnostico),
            ("consolidacao", "Consolidação", PaginaConsolidacao),
        ]
        # RBAC não hierárquico: o item interno é visível só ao admin.
        self._abas = [
            (rotulo, classe)
            for item_id, rotulo, classe in candidatas
            if nivel is None or pode_abrir(nivel, item_id)
        ]
        self._atual: QWidget | None = None

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self._barra())
        self._corpo = QWidget()
        self._corpo_layout = QVBoxLayout(self._corpo)
        self._corpo_layout.setContentsMargins(0, 0, 0, 0)
        col.addWidget(self._corpo, 1)

        if self._abas:
            self._trocar(0)
        else:
            restrito = QLabel("Acesso restrito a administradores.")
            restrito.setObjectName("subtitulo")
            self._corpo_layout.addWidget(restrito)

    def _barra(self) -> QWidget:
        # 10 abas em 3 fileiras (4+4+2) deixavam a última linha órfã e muito
        # espaço vertical perdido. Duas linhas de 5 botões com largura igual
        # aproveitam a largura e mantêm rótulos completos em 1024 px.
        caixa = QWidget()
        col = QVBoxLayout(caixa)
        col.setContentsMargins(20, 12, 20, 0)
        col.setSpacing(6)
        titulo = ElideLabel("Configurações")
        titulo.setObjectName("titulo")
        col.addWidget(titulo)
        self._botoes = []
        for inicio in range(0, len(self._abas), 5):
            linha = QHBoxLayout()
            linha.setSpacing(8)
            for indice in range(inicio, min(inicio + 5, len(self._abas))):
                rotulo = self._abas[indice][0]
                botao = QPushButton(rotulo)
                botao.setObjectName("chaveRapida")
                botao.setCheckable(True)
                botao.setChecked(indice == 0)
                botao.setMinimumWidth(120)
                botao.setToolTip(rotulo)
                botao.clicked.connect(lambda _=False, i=indice: self._trocar(i))
                self._botoes.append(botao)
                linha.addWidget(botao, 1)  # largura igual entre as abas
            col.addLayout(linha)
        return caixa

    def _trocar(self, indice: int) -> None:
        _rotulo, classe = self._abas[indice]
        pagina = classe(self._api, modo_leitura=self._modo_leitura)
        if self._atual is not None:
            # Descarta respostas pendentes da aba antes de destruí-la: um
            # callback tardio tocava ElideLabel já deletado e virava popup.
            tarefas.cancelar(self._atual)
            # P3: esconde ANTES do deleteLater — sem isso a aba anterior
            # permanece desenhada sobre a nova por um ciclo do event loop.
            self._atual.setVisible(False)
            self._corpo_layout.removeWidget(self._atual)
            self._atual.deleteLater()
        self._corpo_layout.addWidget(pagina)
        self._atual = pagina
        for i, botao in enumerate(self._botoes):
            botao.setChecked(i == indice)
