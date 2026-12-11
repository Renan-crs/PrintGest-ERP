"""Módulo Relatórios (PRD v2.1 §1.7 / telas_e_fluxos §1.7) — relatórios operacionais.

Quatro relatórios sob o menu "Relatórios", reunidos num host com sub-abas:

- **Vendas por Período** — série do dashboard (`/v1/dashboard/resumo`).
- **Clientes que Mais Compram** — ranking (`/v1/relatorios/clientes`).
- **Serviços Mais Executados** — frequência/receita (`/v1/relatorios/servicos`).
- **Aniversariantes do Mês** — lista com contato/idade (`/v1/relatorios/aniversariantes`).

Todos somente leitura (consulta). RBAC: GERENTE+ (mesma regra do menu).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from printgest.core import tarefas
from printgest.core.rbac import pode_abrir
from printgest.ui.formulario import formatar_data_iso, formatar_moeda
from printgest.ui.tabela import TabelaDensa
from printgest.ui.widgets import ElideLabel, estado_secundario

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


class PaginaRelVendas(_PaginaRelatorioBase):
    """Vendas por Período — série do dashboard (`/v1/dashboard/resumo`)."""

    ROTULO_PAGINA = "Vendas por Período"
    CHAVES = ["data", "valor", "previsto"]
    COLUNAS = ["Data", "Vendido", "Previsto (a receber)"]
    PESOS = [2, 3, 3]
    OPCOES = [("Últimos 7 dias", 7), ("Últimos 30 dias", 30)]

    def _buscar(self, valor_seletor):
        return self._api.resumo_dashboard(dias=int(valor_seletor or 7))

    def _linhas_de(self, saida) -> tuple[list[dict], str]:
        dados = saida if isinstance(saida, dict) else {}
        vendido = {d.get("data"): d.get("valor") for d in dados.get("vendas_7_dias") or []}
        previsto = {
            d.get("data"): d.get("valor") for d in dados.get("faturamento_previsto") or []
        }
        datas = sorted(set(vendido) | set(previsto), key=lambda d: str(d))
        linhas = [
            {"data": d, "valor": vendido.get(d), "previsto": previsto.get(d)} for d in datas
        ]
        total = sum(float(v or 0) for v in vendido.values())
        hoje_qtd = dados.get("vendas_hoje_qtd") or 0
        hoje_valor = dados.get("vendas_hoje_valor") or 0
        resumo = (
            f"Total vendido no período: {formatar_moeda(str(total))} · "
            f"Hoje: {hoje_qtd} venda(s) ({formatar_moeda(str(hoje_valor))})"
        )
        return linhas, resumo


class PaginaRelClientes(_PaginaRelatorioBase):
    """Clientes que Mais Compram — ranking por valor no período."""

    ROTULO_PAGINA = "Clientes que Mais Compram"
    CHAVES = ["nome", "compras", "valor_total", "ultima_compra"]
    COLUNAS = ["Cliente", "Compras", "Total", "Última compra"]
    PESOS = [5, 2, 3, 3]
    OPCOES = [("Últimos 30 dias", 30), ("Últimos 90 dias", 90), ("Últimos 365 dias", 365)]

    def _buscar(self, valor_seletor):
        return self._api.clientes_mais_compram(dias=int(valor_seletor or 90))

    def _resumo_texto(self, linhas: list[dict]) -> str:
        total = sum(float(l.get("valor_total") or 0) for l in linhas)
        return f"{len(linhas)} cliente(s) · {formatar_moeda(str(total))} no período"


class PaginaRelServicos(_PaginaRelatorioBase):
    """Serviços Mais Executados — frequência e receita por item de OS."""

    ROTULO_PAGINA = "Serviços Mais Executados"
    CHAVES = ["nome", "quantidade", "ocorrencias", "receita"]
    COLUNAS = ["Serviço/Produto", "Qtd", "Ocorrências", "Receita"]
    PESOS = [5, 2, 2, 3]
    OPCOES = [("Últimos 30 dias", 30), ("Últimos 90 dias", 90), ("Últimos 365 dias", 365)]

    def _buscar(self, valor_seletor):
        return self._api.servicos_mais_executados(dias=int(valor_seletor or 90))

    def _resumo_texto(self, linhas: list[dict]) -> str:
        total = sum(float(l.get("receita") or 0) for l in linhas)
        return f"{len(linhas)} item(ns) · receita {formatar_moeda(str(total))} no período"


class PaginaRelAniversariantes(_PaginaRelatorioBase):
    """Aniversariantes do mês selecionado — contato e idade no aniversário."""

    ROTULO_PAGINA = "Aniversariantes"
    CHAVES = ["dia", "nome", "data_nascimento", "contato"]
    COLUNAS = ["Dia", "Cliente", "Nascimento", "Contato"]
    PESOS = [1, 5, 3, 4]
    _MESES = [
        "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
        "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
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
