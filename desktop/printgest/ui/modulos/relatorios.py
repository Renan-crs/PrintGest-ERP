"""Módulo Relatórios (PRD v2.1 §1.7 / telas_e_fluxos §1.7) — relatórios operacionais.

Quatro relatórios sob o menu "Relatórios", reunidos num host com sub-abas:

- **Vendas por Período** — série do dashboard (`/v1/dashboard/resumo`).
- **Clientes que Mais Compram** — ranking (`/v1/relatorios/clientes`).
- **Serviços Mais Executados** — frequência/receita (`/v1/relatorios/servicos`).
- **Aniversariantes do Mês** — lista com contato/idade (`/v1/relatorios/aniversariantes`).

Todos somente leitura (consulta). RBAC: GERENTE+ (mesma regra do menu).
"""

from __future__ import annotations

import html
from datetime import date, timedelta
from decimal import Decimal

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from printgest.core import tarefas
from printgest.core.rbac import pode_abrir
from printgest.ui.formulario import formatar_data_iso, formatar_moeda
from printgest.ui.tabela import TabelaDensa
from printgest.ui.widgets import ElideLabel, cor_tema, estado_muted, estado_secundario

# =============================================================== host


class PaginaRelatorios(QWidget):
    """Menu "Relatórios": hospeda as sub-abas conforme o perfil do usuário."""

    def __init__(
        self,
        api,
        modo_leitura: bool = False,
        nivel: str | None = None,
        item_id: str | None = None,
    ) -> None:
        super().__init__()
        self._api = api
        self._modo_leitura = modo_leitura
        candidatas = [
            ("rel_vendas", "Vendas por Período", PaginaRelVendas),
            ("rel_clientes", "Clientes que Mais Compram", PaginaRelClientes),
            ("rel_servicos", "Serviços Mais Executados", PaginaRelServicos),
            ("rel_aniversariantes", "Aniversariantes", PaginaRelAniversariantes),
        ]
        # RBAC não hierárquico: item interno exige GERENTE+.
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
            # Link granular (ex.: rel_clientes) abre direto na aba correta.
            ids = ["rel_vendas", "rel_clientes", "rel_servicos", "rel_aniversariantes"]
            inicial = ids.index(item_id) if item_id in ids else 0
            self._trocar(min(inicial, len(self._abas) - 1))
        else:
            restrito = QLabel("Acesso restrito a gerentes e administradores.")
            restrito.setObjectName("subtitulo")
            self._corpo_layout.addWidget(restrito)

    def _barra(self) -> QWidget:
        caixa = QWidget()
        linha = QHBoxLayout(caixa)
        linha.setContentsMargins(20, 16, 20, 0)
        linha.setSpacing(8)
        titulo = ElideLabel("Relatórios")
        titulo.setObjectName("titulo")
        linha.addWidget(titulo)
        linha.addStretch(1)
        self._botoes = []
        for indice, (rotulo, _classe) in enumerate(self._abas):
            botao = QPushButton(rotulo)
            botao.setObjectName("chaveRapida")
            botao.setCheckable(True)
            botao.setChecked(indice == 0)
            botao.clicked.connect(lambda _=False, i=indice: self._trocar(i))
            self._botoes.append(botao)
            linha.addWidget(botao)
        return caixa

    def _trocar(self, indice: int) -> None:
        _rotulo, classe = self._abas[indice]
        pagina = classe(self._api, modo_leitura=True)
        if self._atual is not None:
            self._corpo_layout.removeWidget(self._atual)
            self._atual.deleteLater()
        self._corpo_layout.addWidget(pagina)
        self._atual = pagina
        for i, botao in enumerate(self._botoes):
            botao.setChecked(i == indice)


# =============================================================== relatórios


class _PaginaRelatorioBase(QWidget):
    """Base somente-leitura: título, seletor de período/mês, tabela e resumo."""

    ROTULO_PAGINA = "Relatório"
    CHAVES: list[str] = []
    COLUNAS: list[str] = []
    PESOS: list[int] | None = None
    OPCOES: list[tuple[str, object]] = []

    def __init__(self, api, modo_leitura: bool = True) -> None:
        super().__init__()
        self._api = api
        self._modo_leitura = modo_leitura

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        titulo = ElideLabel(self.ROTULO_PAGINA)
        titulo.setObjectName("titulo")
        layout.addWidget(titulo)

        controles = QHBoxLayout()
        self._seletor = QComboBox()
        for rotulo, valor in self.OPCOES:
            self._seletor.addItem(rotulo, valor)
        self._seletor.currentIndexChanged.connect(lambda _i: self.recarregar())
        controles.addWidget(self._seletor)
        atualizar = QPushButton("Atualizar")
        estado_secundario(atualizar)
        atualizar.clicked.connect(self.recarregar)
        controles.addWidget(atualizar)
        controles.addStretch(1)
        layout.addLayout(controles)

        self._lbl_resumo = QLabel("")
        self._lbl_resumo.setWordWrap(True)
        layout.addWidget(self._lbl_resumo)

        self._tabela = TabelaDensa(self.CHAVES, self.COLUNAS, self.PESOS)
        self._tabela.formata = self._formatar
        layout.addWidget(self._tabela, 1)

        self.recarregar()

    # -- hooks das subclasses
    def _buscar(self, valor_seletor):
        raise NotImplementedError

    def _linhas_de(self, saida) -> tuple[list[dict], str]:
        linhas = saida if isinstance(saida, list) else []
        return linhas, self._resumo_texto(linhas)

    def _resumo_texto(self, linhas: list[dict]) -> str:
        return f"{len(linhas)} registro(s)" if linhas else "Nenhum registro no período."

    def _formatar(self, dado: dict, chave) -> str:
        valor = dado.get(chave)
        if valor is None or valor == "":
            return "—"
        if chave in {"valor", "previsto", "valor_total", "receita"}:
            return formatar_moeda(str(valor))
        if chave in {"data", "ultima_compra", "data_nascimento"}:
            return formatar_data_iso(str(valor))
        if chave == "contato":
            return str(dado.get("celular") or dado.get("telefone") or "—")
        return str(valor)

    def recarregar(self) -> None:
        valor = self._seletor.currentData() if hasattr(self, "_seletor") else None
        if hasattr(self, "_tabela"):
            self._tabela.carregando(True)

        def ok(saida) -> None:
            linhas, resumo = self._linhas_de(saida)
            self._tabela.preencher(linhas)
            self._lbl_resumo.setText(resumo)

        tarefas.rodar(lambda: self._buscar(valor), ok, self._erro)

    def _erro(self, msg: str) -> None:
        if hasattr(self, "_tabela"):
            self._tabela.limpar()
        if hasattr(self, "_lbl_resumo"):
            self._lbl_resumo.setText(f"Erro ao carregar relatório: {msg}")


class _GraficoVendas(QWidget):
    """Barras do período (atual × anterior); clique abre o detalhe do dia."""

    dia_clicado = Signal(str)

    def __init__(self, pai=None) -> None:
        super().__init__(pai)
        self._serie: list[dict] = []
        self._anterior: list[dict] = []
        self._agrupamento = "dia"
        self._barras: list[tuple] = []
        self.setMinimumHeight(170)
        self.setAccessibleName("Gráfico de vendas do período")

    def definir(
        self, serie: list[dict], anterior: list[dict] | None, agrupamento: str
    ) -> None:
        self._serie = serie or []
        self._anterior = anterior or []
        self._agrupamento = agrupamento
        self.update()

    def paintEvent(self, _evento) -> None:
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        fundo = cor_tema("surface_muted", "#F5F5F7")
        pintor.fillRect(self.rect(), fundo)
        valores = [Decimal(str(p.get("valor") or 0)) for p in self._serie]
        valores_ant = [Decimal(str(p.get("valor") or 0)) for p in self._anterior]
        self._barras = []
        if not valores or max([*valores, *valores_ant, Decimal(0)]) <= 0:
            pintor.setPen(cor_tema("texto_muted", "#6E6E73"))
            pintor.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Sem vendas no período selecionado.",
            )
            return
        teto = max([*valores, *valores_ant, Decimal(0)])
        margem_inf = 24
        area = self.rect().adjusted(8, 14, -8, -margem_inf)
        n = len(valores)
        largura_slot = area.width() / max(n, 1)
        cor_atual = cor_tema("primary", "#0071E3")
        cor_ant = cor_tema("texto_muted", "#6E6E73")
        pintor.setPen(Qt.PenStyle.NoPen)
        for i, valor in enumerate(valores):
            x = area.left() + i * largura_slot
            largura_barra = max(4.0, largura_slot * 0.52)
            x_atual = x + (largura_slot - largura_barra) / 2
            if i < len(valores_ant) and valores_ant[i] > 0:
                h_ant = float(valores_ant[i] / teto) * area.height()
                pintor.setBrush(cor_ant)
                pintor.drawRoundedRect(
                    int(x_atual - largura_barra * 0.32),
                    int(area.bottom() - h_ant),
                    int(largura_barra * 0.64),
                    int(h_ant),
                    2,
                    2,
                )
            if valor > 0:
                h = float(valor / teto) * area.height()
                pintor.setBrush(cor_atual)
                rect = (
                    int(x_atual),
                    int(area.bottom() - h),
                    int(largura_barra),
                    max(int(h), 2),
                )
                pintor.drawRoundedRect(*rect, 2, 2)
                if self._agrupamento == "dia":
                    self._barras.append(
                        (rect, str(self._serie[i].get("periodo_inicio")))
                    )
            # Rótulos esparsos para não poluir períodos longos.
            passo = max(1, (n + 7) // 8)
            if i % passo == 0 or i == n - 1:
                pintor.setPen(cor_tema("texto_muted", "#6E6E73"))
                rotulo = str(self._serie[i].get("periodo_inicio") or "")[5:]
                pintor.drawText(
                    int(x),
                    self.rect().bottom() - 6,
                    int(largura_slot),
                    14,
                    Qt.AlignmentFlag.AlignHCenter,
                    rotulo,
                )
                pintor.setPen(Qt.PenStyle.NoPen)

    def mousePressEvent(self, evento) -> None:
        for (x, y, w, _h), dia in self._barras:
            if (
                x <= evento.pos().x() <= x + w
                and y <= evento.pos().y() <= self.rect().bottom()
            ):
                self.dia_clicado.emit(dia)
                return
        super().mousePressEvent(evento)


def _neutralizar(texto: str) -> str:
    """Neutraliza fórmula de planilha em célula de texto (CSV/Excel)."""
    return "'" + texto if texto[:1] in ("=", "+", "-", "@") else texto


class PaginaRelVendas(QWidget):
    """Vendas por Período (U2): intervalo, comparação, gráfico, detalhe e exportação.

    Receita = definição única do backend (balcão OK + OS firmadas). A
    exportação é geração local do arquivo — disponível também em modo
    leitura, pois não escreve no servidor.
    """

    def __init__(self, api, modo_leitura: bool = True) -> None:
        super().__init__()
        self._api = api
        self._modo_leitura = modo_leitura
        self._ultimo: dict | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        titulo = ElideLabel("Vendas por Período")
        titulo.setObjectName("titulo")
        layout.addWidget(titulo)

        controles = QHBoxLayout()
        self._preset = QComboBox()
        self._preset.addItem("Últimos 7 dias", 7)
        self._preset.addItem("Últimos 30 dias", 30)
        self._preset.addItem("Últimos 90 dias", 90)
        self._preset.addItem("Personalizado", 0)
        self._preset.currentIndexChanged.connect(self._preset_mudou)
        controles.addWidget(self._preset)
        self._de = QDateEdit()
        self._de.setCalendarPopup(True)
        self._de.setDisplayFormat("dd/MM/yyyy")
        self._ate = QDateEdit()
        self._ate.setCalendarPopup(True)
        self._ate.setDisplayFormat("dd/MM/yyyy")
        controles.addWidget(QLabel("De"))
        controles.addWidget(self._de)
        controles.addWidget(QLabel("Até"))
        controles.addWidget(self._ate)
        controles.addStretch(1)
        layout.addLayout(controles)

        acoes = QHBoxLayout()
        self._comparar = QCheckBox("Comparar com o período anterior")
        acoes.addWidget(self._comparar)
        atualizar = QPushButton("Atualizar")
        estado_secundario(atualizar)
        atualizar.clicked.connect(self.recarregar)
        acoes.addWidget(atualizar)
        acoes.addStretch(1)
        self._btn_pdf = QPushButton("Exportar PDF")
        estado_secundario(self._btn_pdf)
        self._btn_pdf.setToolTip(
            "Gera PDF local (sempre em tema claro; disponível em modo leitura)"
        )
        self._btn_pdf.clicked.connect(self._exportar_pdf)
        self._btn_xlsx = QPushButton("Exportar Excel")
        estado_secundario(self._btn_xlsx)
        self._btn_xlsx.setToolTip("Gera planilha local (disponível em modo leitura)")
        self._btn_xlsx.clicked.connect(self._exportar_excel)
        acoes.addWidget(self._btn_pdf)
        acoes.addWidget(self._btn_xlsx)
        layout.addLayout(acoes)

        self._lbl_resumo = QLabel("")
        self._lbl_resumo.setWordWrap(True)
        layout.addWidget(self._lbl_resumo)

        self._grafico = _GraficoVendas()
        self._grafico.dia_clicado.connect(self._abrir_detalhe)
        layout.addWidget(self._grafico)

        self._lbl_detalhe = QLabel("Clique numa barra para ver o detalhe do dia.")
        estado_muted(self._lbl_detalhe)
        layout.addWidget(self._lbl_detalhe)
        self._tabela_detalhe = TabelaDensa(
            ["origem", "descricao", "cliente", "valor"],
            ["Origem", "Descrição", "Cliente", "Valor"],
            [1, 3, 3, 2],
        )
        self._tabela_detalhe.formata = self._formatar_detalhe
        self._tabela_detalhe.setVisible(False)
        layout.addWidget(self._tabela_detalhe, 1)

        self._preset_mudou(0)
        self.recarregar()

    def _preset_mudou(self, _indice: int) -> None:
        dias = int(self._preset.currentData() or 0)
        if dias <= 0:
            return
        hoje = date.today()
        self._ate.setDate(hoje)
        self._de.setDate(hoje - timedelta(days=dias - 1))

    def _periodo(self) -> tuple[date, date]:
        return self._de.date().toPython(), self._ate.date().toPython()

    def _formatar_detalhe(self, dado: dict, chave) -> str:
        if chave == "origem":
            return "O.S." if dado.get(chave) == "os" else "Balcão"
        if chave == "valor":
            return formatar_moeda(str(dado.get(chave) or 0))
        return str(dado.get(chave) or "—")

    def recarregar(self) -> None:
        de, ate = self._periodo()
        comparar = self._comparar.isChecked()
        de_iso, ate_iso = de.isoformat(), ate.isoformat()

        def ok(saida) -> None:
            dados = saida if isinstance(saida, dict) else {}
            serie = dados.get("serie") or []
            self._grafico.definir(serie, None, str(dados.get("agrupamento") or "dia"))
            self._ultimo = dados
            total = Decimal(str(dados.get("total_atual") or 0))
            texto = (
                f"Período {de.strftime('%d/%m/%Y')} a {ate.strftime('%d/%m/%Y')} "
                f"({dados.get('agrupamento', 'dia')}): "
                f"total {formatar_moeda(str(total))}"
            )
            # Série anterior entra como barras cinza quando comparando: o
            # endpoint devolve só o total anterior; as barras comparativas
            # vêm da segunda chamada abaixo quando disponível.
            if dados.get("total_anterior") is not None:
                anterior = Decimal(str(dados["total_anterior"]))
                variacao = f" · anterior {formatar_moeda(str(anterior))}" + (
                    f" ({float((total - anterior) / anterior * 100):+.1f}%)"
                    if anterior > 0
                    else ""
                )
                texto += variacao
            self._lbl_resumo.setText(texto)
            self._btn_pdf.setEnabled(True)
            self._btn_xlsx.setEnabled(True)
            self._carregar_anterior(se_necessario=comparar)

        tarefas.rodar(
            lambda: self._api.vendas_periodo(de_iso, ate_iso, comparar),
            ok,
            self._erro,
        )

    def _carregar_anterior(self, *, se_necessario: bool) -> None:
        if not se_necessario or self._ultimo is None:
            return
        de, ate = self._periodo()
        dias = (ate - de).days + 1
        de2 = (de - timedelta(days=dias)).isoformat()
        ate2 = (de - timedelta(days=1)).isoformat()

        def ok(saida) -> None:
            dados = saida if isinstance(saida, dict) else {}
            self._grafico.definir(
                self._ultimo.get("serie") or [],
                dados.get("serie") or [],
                str(self._ultimo.get("agrupamento") or "dia"),
            )
            self._ultimo["serie_anterior"] = dados.get("serie") or []

        tarefas.rodar(
            lambda: self._api.vendas_periodo(de2, ate2, False), ok, lambda _m: None
        )

    def _erro(self, msg: str) -> None:
        self._lbl_resumo.setText(f"Erro ao carregar vendas: {msg}")

    def _abrir_detalhe(self, dia_iso: str) -> None:
        self._lbl_detalhe.setText(f"Detalhe de {dia_iso}: carregando…")
        self._tabela_detalhe.setVisible(True)

        def ok(saida) -> None:
            dados = saida if isinstance(saida, dict) else {}
            itens = dados.get("itens") or []
            self._tabela_detalhe.preencher(itens)
            self._lbl_detalhe.setText(
                f"Detalhe de {dia_iso}: {len(itens)} item(ns) · "
                f"total {formatar_moeda(str(dados.get('total') or 0))}"
            )

        tarefas.rodar(lambda: self._api.vendas_dia(dia_iso), ok, self._erro)

    # ------------------------------------------------------------- exportar

    def _linhas_exportacao(self) -> list[dict]:
        if not self._ultimo:
            return []
        anterior = {
            str(p.get("periodo_inicio")): p.get("valor")
            for p in self._ultimo.get("serie_anterior") or []
        }
        linhas = []
        for ponto in self._ultimo.get("serie") or []:
            linhas.append(
                {
                    "periodo": str(ponto.get("periodo_inicio") or ""),
                    "atual": ponto.get("valor"),
                    "anterior": anterior.get(str(ponto.get("periodo_inicio"))),
                }
            )
        return linhas

    def _exportar_pdf(self) -> None:
        if not self._ultimo:
            return
        caminho, _ = QFileDialog.getSaveFileName(
            self, "Exportar PDF", "vendas.pdf", "PDF (*.pdf)"
        )
        if not caminho:
            return
        from PySide6.QtGui import QTextDocument
        from PySide6.QtPrintSupport import QPrinter

        linhas_html = "".join(
            "<tr>"
            f"<td>{html.escape(l['periodo'])}</td>"
            f"<td>{html.escape(formatar_moeda(str(l['atual'] or 0)))}</td>"
            f"<td>{html.escape(formatar_moeda(str(l['anterior'] or 0)) if l['anterior'] is not None else '—')}</td>"
            "</tr>"
            for l in self._linhas_exportacao()
        )
        documento = QTextDocument()
        documento.setHtml(
            "<h2>PrintGest — Vendas por período</h2>"
            f"<p>{html.escape(str(self._ultimo.get('de')))} a "
            f"{html.escape(str(self._ultimo.get('ate')))} · "
            f"Total: {html.escape(formatar_moeda(str(self._ultimo.get('total_atual') or 0)))}</p>"
            "<table border='1' cellspacing='0' cellpadding='4'>"
            "<tr><th>Período</th><th>Atual</th><th>Anterior</th></tr>"
            f"{linhas_html}</table>"
        )
        impressora = QPrinter()
        impressora.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        impressora.setOutputFileName(caminho)
        gerenciador = (
            QApplication.instance().property("themeManager")
            if QApplication.instance()
            else None
        )
        if gerenciador is not None:
            with gerenciador.temporary_light():
                documento.print_(impressora)
        else:
            documento.print_(impressora)

    def _exportar_excel(self) -> None:
        if not self._ultimo:
            return
        caminho, _ = QFileDialog.getSaveFileName(
            self, "Exportar Excel", "vendas.xlsx", "Excel (*.xlsx)"
        )
        if not caminho:
            return
        try:
            from openpyxl import Workbook
        except ImportError:
            QMessageBox.warning(
                self, "Relatórios", "Componente de Excel indisponível nesta instalação."
            )
            return
        livro = Workbook()
        folha = livro.active
        folha.title = "Vendas"
        folha.append(["Período", "Atual", "Anterior"])
        for linha in self._linhas_exportacao():
            folha.append(
                [
                    _neutralizar(linha["periodo"]),
                    float(Decimal(str(linha["atual"] or 0))),
                    float(Decimal(str(linha["anterior"] or 0)))
                    if linha["anterior"] is not None
                    else None,
                ]
            )
        livro.save(caminho)


class PaginaRelClientes(_PaginaRelatorioBase):
    """Clientes que Mais Compram — ranking por valor no período."""

    ROTULO_PAGINA = "Clientes que Mais Compram"
    CHAVES = ["nome", "compras", "valor_total", "ultima_compra"]
    COLUNAS = ["Cliente", "Compras", "Total", "Última compra"]
    PESOS = [5, 2, 3, 3]
    OPCOES = [
        ("Últimos 30 dias", 30),
        ("Últimos 90 dias", 90),
        ("Últimos 365 dias", 365),
    ]

    def _buscar(self, valor_seletor):
        return self._api.clientes_mais_compram(dias=int(valor_seletor or 90))

    def _resumo_texto(self, linhas: list[dict]) -> str:
        total = sum(
            (Decimal(str(l.get("valor_total") or 0)) for l in linhas), Decimal(0)
        )
        return f"{len(linhas)} cliente(s) · {formatar_moeda(str(total))} no período"


class PaginaRelServicos(_PaginaRelatorioBase):
    """Serviços Mais Executados — frequência e receita por item de OS."""

    ROTULO_PAGINA = "Serviços Mais Executados"
    CHAVES = ["nome", "quantidade", "ocorrencias", "receita"]
    COLUNAS = ["Serviço/Produto", "Qtd", "Ocorrências", "Receita"]
    PESOS = [5, 2, 2, 3]
    OPCOES = [
        ("Últimos 30 dias", 30),
        ("Últimos 90 dias", 90),
        ("Últimos 365 dias", 365),
    ]

    def _buscar(self, valor_seletor):
        return self._api.servicos_mais_executados(dias=int(valor_seletor or 90))

    def _resumo_texto(self, linhas: list[dict]) -> str:
        total = sum((Decimal(str(l.get("receita") or 0)) for l in linhas), Decimal(0))
        return (
            f"{len(linhas)} item(ns) · receita {formatar_moeda(str(total))} no período"
        )


class PaginaRelAniversariantes(_PaginaRelatorioBase):
    """Aniversariantes do mês selecionado — contato e idade no aniversário."""

    ROTULO_PAGINA = "Aniversariantes"
    CHAVES = ["dia", "nome", "data_nascimento", "contato"]
    COLUNAS = ["Dia", "Cliente", "Nascimento", "Contato"]
    PESOS = [1, 5, 3, 4]
    _MESES = [
        "Janeiro",
        "Fevereiro",
        "Março",
        "Abril",
        "Maio",
        "Junho",
        "Julho",
        "Agosto",
        "Setembro",
        "Outubro",
        "Novembro",
        "Dezembro",
    ]
    OPCOES = [("Este mês", None)] + [(m, i + 1) for i, m in enumerate(_MESES)]

    def _buscar(self, valor_seletor):
        return self._api.aniversariantes(mes=valor_seletor)

    def _resumo_texto(self, linhas: list[dict]) -> str:
        return f"{len(linhas)} aniversariante(s) no mês selecionado."


__all__ = [
    "PaginaRelAniversariantes",
    "PaginaRelClientes",
    "PaginaRelServicos",
    "PaginaRelVendas",
    "PaginaRelatorios",
]
