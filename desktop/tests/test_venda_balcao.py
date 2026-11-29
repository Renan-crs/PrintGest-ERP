"""Testes do PDV / Venda de Balcão (duas visões) contra um daemon fictício."""

from __future__ import annotations

import json

import httpx
import pytest
from printgest.core.api import Api
from printgest.ui.modulos.venda_balcao import PaginaVendaBalcao
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton

_VENDAS = [
    {
        "id": 10,
        "numero": 2894,
        "status": "ok",
        "cliente_id": None,
        "cliente_nome": None,
        "vendedor_id": None,
        "forma_pagamento": "pix",
        "parcelas": 1,
        "data_venda": "2026-09-23",
        "desconto": "0",
        "valor_itens": "100.00",
        "valor_total": "100.00",
        "itens": [
            {
                "id": 1,
                "seq": 1,
                "produto_id": 5,
                "descricao_avulsa": None,
                "quantidade": "1",
                "valor_unitario": "100.00",
                "desconto": "0",
                "valor_total": "100.00",
            }
        ],
    }
]

_CLIENTES = [
    {"id": 1, "nome_razao": "Ana"},
    {"id": 2, "nome_razao": "Biz", "sinal": True, "sinal_pct": "50"},
]
_FUNCIONARIOS = [{"id": 10, "nome": "Vina", "e_vendedor": True, "e_atendente": False}]
_PRODUTOS = [
    {
        "id": 5,
        "codigo": "B015",
        "sku": "B015-3MM-FROST",
        "nome": "Adesivo Frosted 3mm",
        "preco_venda": "100.00",
        "codigo_barras": "7891000100103",
    }
]

_GETS: list[httpx.Request] = []
_ESCRITAS: list[tuple[str, str, str]] = []
_CAIXA_ABERTO: dict = {"valor": True}


def _handler(request: httpx.Request) -> httpx.Response:
    if request.method == "GET" and request.url.path == "/v1/financeiro/caixa/atual":
        # M0: o PDV consulta o caixa do vendedor logado. O estado vem da
        # variável global _CAIXA_ABERTO controlada por cada teste.
        dado = (
            {
                "id": 7,
                "status": "aberto",
                "data_abertura": "2026-10-26T08:00:00",
                "valor_abertura": "0",
                "saldo": "0",
                "usuario_id": 1,
            }
            if _CAIXA_ABERTO["valor"]
            else None
        )
        return httpx.Response(200, json={"data": dado})
    if request.method == "GET" and request.url.path == "/v1/vendas":
        _GETS.append(request)
        status = request.url.params.get("status_venda")
        linhas = (
            _VENDAS if not status else [v for v in _VENDAS if v["status"] == status]
        )
        return httpx.Response(
            200,
            json={
                "data": linhas,
                "meta": {"total": len(linhas), "limit": 50, "offset": 0},
            },
        )
    if request.method == "GET" and request.url.path in (
        "/v1/clientes",
        "/v1/pdv/clientes",
    ):
        return httpx.Response(
            200,
            json={"data": _CLIENTES, "meta": {"total": 2, "limit": 50, "offset": 0}},
        )
    if request.method == "GET" and request.url.path in (
        "/v1/funcionarios",
        "/v1/pdv/funcionarios",
    ):
        return httpx.Response(
            200,
            json={
                "data": _FUNCIONARIOS,
                "meta": {"total": 1, "limit": 50, "offset": 0},
            },
        )
    if request.method == "GET" and request.url.path in (
        "/v1/produtos",
        "/v1/pdv/produtos",
    ):
        return httpx.Response(
            200,
            json={"data": _PRODUTOS, "meta": {"total": 1, "limit": 50, "offset": 0}},
        )
    if request.method == "GET" and request.url.path == "/v1/pdv/operadores":
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": 1, "nome": "Operador", "login": "op"},
                    {"id": 2, "nome": "Caixa", "login": "cx"},
                ],
                "meta": {"total": 2, "limit": 200, "offset": 0},
            },
        )
    if request.method == "GET" and request.url.path.startswith(
        "/v1/pdv/produtos/buscar-sku/"
    ):
        return httpx.Response(404, json={"detail": "não encontrado"})
    if request.method == "POST" and request.url.path == "/v1/vendas":
        _ESCRITAS.append(("POST", "", request.read().decode()))
        return httpx.Response(200, json={"data": {"id": 11, "numero": 2895}})
    if request.method == "DELETE" and request.url.path == "/v1/vendas/10":
        _ESCRITAS.append(("DELETE", "10", ""))
        return httpx.Response(204)
    return httpx.Response(404, json={"detail": "rota não esperada"})


def _api() -> Api:
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "nome": "x", "login": "x"}})
    return api


@pytest.fixture
def pagina():
    _GETS.clear()
    _ESCRITAS.clear()
    _CAIXA_ABERTO["valor"] = True
    return PaginaVendaBalcao(_api())


def _sem_dialogos(monkeypatch):

    class Falso:
        StandardButton = QMessageBox.StandardButton

        @staticmethod
        def question(*_a, **_k):
            return QMessageBox.StandardButton.Yes

        @staticmethod
        def information(*_a, **_k):
            return None

        @staticmethod
        def warning(*_a, **_k):
            return None

        @staticmethod
        def critical(*_a, **_k):
            return None

    class FalsoInput:
        @staticmethod
        def getMultiLineText(*_a, **_k):
            return ("", True)

    monkeypatch.setattr("printgest.ui.modulos.venda_balcao.QMessageBox", Falso)
    monkeypatch.setattr("printgest.ui.modulos.venda_balcao.QInputDialog", FalsoInput)


def _adicionar_item(pagina, codigo="B015"):
    pagina._itens_editor._entrada.setText(codigo)
    pagina._itens_editor._adicionar_pela_busca()


# --- Visões e histórico ---------------------------------------------------------


def test_abre_na_visao_nova_venda(app, pagina):
    """Abre na vista Nova venda; só há alternância Histórico no topo (P1#6)."""
    assert pagina._vistas.currentIndex() == 0
    assert pagina._botao_historico.isChecked() is False


def test_visao_historico_carrega_lista(app, pumpar, pagina):
    pumpar(lambda: pagina._tabela.rowCount() == 1)
    pagina._ir_para_historico()
    assert pagina._vistas.currentIndex() == 1
    assert pagina._paginador._info.text().startswith("Exibindo 1–1 de 1")
    assert pagina._btn_exportar.isEnabled() is True


def test_estado_vazio_da_lista(app, pumpar):
    def _vazio(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/v1/vendas":
            return httpx.Response(
                200, json={"data": [], "meta": {"total": 0, "limit": 50, "offset": 0}}
            )
        return httpx.Response(404, json={})

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_vazio))
    api.autenticar({"token": "t", "usuario": {"id": 1, "nome": "x", "login": "x"}})
    pagina = PaginaVendaBalcao(api)
    pumpar(
        lambda: (
            pagina._total == 0 and pagina._pilha_lista.currentWidget() is pagina._vazio
        )
    )
    assert "Nenhuma venda" in pagina._vazio.text()
    assert pagina._btn_exportar.isEnabled() is False
    # C1: a contagem vive só no rodapé, não há badge no topo.
    assert not hasattr(pagina, "_contador")


def test_filtro_finalizadas_vai_ao_daemon(app, pumpar, pagina):
    pumpar(lambda: pagina._tabela.rowCount() == 1)
    pagina._btn_filtros["ok"].click()
    pumpar(lambda: len(_GETS) >= 2)
    assert _GETS[-1].url.params["status_venda"] == "ok"
    assert pagina._btn_filtros["ok"].isChecked() is True


def test_historico_usa_ctrl_f_sem_conflito_com_f2(app, pagina):
    # C3: a busca local usa Ctrl+F (F2 é global para Clientes) e não exibe chip.
    from PySide6.QtGui import QKeySequence

    assert pagina._busca._atalho.key() == QKeySequence("Ctrl+F")
    assert pagina._busca._atalho.key() != QKeySequence("F2")


# --- Nova venda: itens e totais ------------------------------------------------


def test_busca_de_produto_adiciona_item(app, pumpar, pagina):
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    _adicionar_item(pagina)
    itens = pagina._itens_editor.valor()
    assert len(itens) == 1
    assert itens[0]["produto_id"] == 5
    assert itens[0]["valor_unitario"] == "100.00"
    assert pagina._lbl_total.text() == "R$ 100,00"


def test_totais_consideram_quantidade_e_desconto(app, pumpar, pagina):
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    _adicionar_item(pagina)  # 1 × 100
    pagina._itens_editor._itens[0]["quantidade"] = "3"
    pagina._itens_editor._atualizar()  # 300
    assert pagina._lbl_total.text() == "R$ 300,00"

    pagina._desconto.definir("50")  # 250
    assert pagina._lbl_total.text() == "R$ 250,00"


def test_valor_grande_usa_separador_de_milhar(app, pumpar, pagina):
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    _adicionar_item(pagina)
    pagina._itens_editor._itens[0]["valor_unitario"] = "123456.78"
    pagina._itens_editor._atualizar()
    assert pagina._lbl_total.text() == "R$ 123.456,78"


def test_campos_condicionais_por_forma_de_pagamento(app, pagina):
    # Padrão: dinheiro → valor recebido/troco visíveis, parcelas oculto.
    assert not pagina._campo_recebido.isHidden()
    assert not pagina._campo_troco.isHidden()
    assert pagina._campo_parcelas.isHidden()

    pagina._forma.definir("cartao_credito")
    assert not pagina._campo_parcelas.isHidden()
    assert pagina._campo_recebido.isHidden()
    assert pagina._campo_troco.isHidden()

    pagina._forma.definir("pix")
    assert pagina._campo_parcelas.isHidden()
    assert pagina._campo_recebido.isHidden()


def test_formulario_limpa_apos_finalizar(app, pumpar, pagina):
    pumpar(
        lambda: (
            "b015" in pagina._itens_editor._por_codigo
            and pagina._cliente.widget.count() == 3
        )
    )
    _adicionar_item(pagina)
    pagina._btn_salvar.click()
    pumpar(lambda: pagina._itens_editor.valor() == [])
    # Formulário limpo após sucesso: sem itens e total zerado.
    assert pagina._itens_editor.valor() == []
    assert pagina._lbl_total.text() == "R$ 0,00"


# --- Finalização ---------------------------------------------------------------


def test_finalizar_venda_posta_apenas(app, pumpar, pagina):
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    _adicionar_item(pagina)
    pagina._forma.definir("cartao_debito")
    pumpar(lambda: len(pagina._itens_editor.valor()) == 1)

    pagina._btn_salvar.click()
    pumpar(lambda: any(e[0] == "POST" for e in _ESCRITAS))

    enviado = json.loads(_ESCRITAS[-1][2])
    assert enviado["forma_pagamento"] == "cartao_debito"
    assert enviado["parcelas"] == 1  # forma não parcelável força 1
    assert enviado["cliente_id"] is None
    assert len(enviado["itens"]) == 1
    assert enviado["itens"][0]["quantidade"] == "1"
    assert "dimensoes" not in enviado["itens"][0]


def test_modo_leitura_bloqueia_finalizacao(app):
    _GETS.clear()
    _ESCRITAS.clear()
    pagina = PaginaVendaBalcao(_api(), modo_leitura=True)
    assert pagina._btn_salvar.isEnabled() is False
    assert pagina._itens_editor._entrada.isEnabled() is False
    pagina._btn_salvar.click()
    assert _ESCRITAS == []


# --- Pagamento antecipado / sinal ----------------------------------------------


def test_venda_exige_confirmacao_para_cliente_com_sinal(
    app, pumpar, pagina, monkeypatch
):
    avisos = []

    class Falso:
        StandardButton = QMessageBox.StandardButton

        @staticmethod
        def warning(*_a, **_k):
            avisos.append(_a[-1] if _a else "")

        @staticmethod
        def information(*_a, **_k):
            return None

        @staticmethod
        def critical(*_a, **_k):
            return None

    monkeypatch.setattr("printgest.ui.modulos.venda_balcao.QMessageBox", Falso)

    pumpar(
        lambda: (
            "b015" in pagina._itens_editor._por_codigo
            and pagina._cliente.widget.count() == 3
        )
    )
    pagina._cliente.definir(2)
    assert "sinal" in pagina._pagamento_confirmado.widget.text().lower()
    _adicionar_item(pagina)
    pumpar(lambda: len(pagina._itens_editor.valor()) == 1)

    pagina._btn_salvar.click()
    assert _ESCRITAS == []
    assert avisos and "sinal" in avisos[0].lower()


def test_venda_confirmada_envia_pagamento_confirmado(app, pumpar, pagina):
    pumpar(
        lambda: (
            "b015" in pagina._itens_editor._por_codigo
            and pagina._cliente.widget.count() == 3
        )
    )
    pagina._cliente.definir(2)
    _adicionar_item(pagina)
    pumpar(lambda: len(pagina._itens_editor.valor()) == 1)

    pagina._pagamento_confirmado.definir(True)
    pagina._btn_salvar.click()
    pumpar(lambda: any(e[0] == "POST" for e in _ESCRITAS))

    enviado = json.loads(_ESCRITAS[-1][2])
    assert enviado["cliente_id"] == 2
    assert enviado["pagamento_confirmado"] is True


# --- Cancelamento e navegação --------------------------------------------------


def test_cancelar_venda_exclui_registro(app, pumpar, pagina, monkeypatch):
    _sem_dialogos(monkeypatch)
    pumpar(lambda: pagina._tabela.rowCount() == 1)
    pagina._cancelar_venda(pagina._linhas[0], motivo="Teste")
    pumpar(lambda: any(e[0] == "DELETE" for e in _ESCRITAS))
    assert _ESCRITAS[-1][1] == "10"


def test_remover_item_atualiza_grade(app, pumpar, pagina):
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    _adicionar_item(pagina)
    _adicionar_item(pagina)
    assert pagina._itens_editor._tabela.rowCount() == 2
    pagina._itens_editor._remover_linha(0)
    assert pagina._itens_editor._tabela.rowCount() == 1
    assert len(pagina._itens_editor.valor()) == 1


def test_detalhes_venda_explicam_sinal_saldo_e_split(app, monkeypatch):
    """Recebido menor que o total não pode aparecer sem contexto."""
    from PySide6.QtWidgets import QDialog, QLabel, QTableWidget

    capturado = []

    def falso_exec(self):
        capturado.append(self)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", falso_exec)
    pagina = PaginaVendaBalcao(_api())
    pagina._mostrar_dialogo_detalhes(
        {
            "numero": 12,
            "data_venda": "2026-11-28",
            "status": "ok",
            "valor_itens": "120.00",
            "desconto": "0.00",
            "valor_total": "120.00",
            "valor_recebido": "60.00",
            "troco": "0.00",
            "forma_pagamento": "dinheiro",
            "saldo": "60.00",
            "valor_sinal": "0.00",
            "pagamentos": [
                {
                    "forma_pagamento": "dinheiro",
                    "valor": "60.00",
                    "valor_recebido": "60.00",
                    "troco": "0.00",
                    "parcelas": 1,
                },
                {"forma_pagamento": "pix", "valor": "60.00", "parcelas": 1},
            ],
            "lancamentos": [
                {
                    "id": 1,
                    "descricao": "Adiantamento — Venda #12 (sinal de 30%)",
                    "valor": "36.00",
                    "valor_pago": "36.00",
                    "status": "paga",
                    "usuario_baixa_nome": "Ana",
                    "criado_em": "2026-11-28T09:00:00",
                }
            ],
        }
    )

    assert capturado, "modal não foi aberto"
    dlg = capturado[0]
    textos = [lbl.text() for lbl in dlg.findChildren(QLabel)]
    assert any("Natureza do pagamento" in t for t in textos)
    assert any("Sinal/entrada" in t for t in textos)
    assert any("Saldo em aberto" in t for t in textos)
    assert any("R$ 60,00" in t for t in textos)
    # Com sinal confirmado, a natureza prioritária é o adiantamento; o split
    # continua visível na tabela própria.
    assert any("Sinal/adiantamento" in t for t in textos)
    tabelas = dlg.findChildren(QTableWidget)
    assert len(tabelas) == 3  # itens, pagamentos, lançamentos
    assert tabelas[1].rowCount() == 2
    assert "PIX" in tabelas[1].item(1, 0).text()
    assert "Adiantamento" in tabelas[2].item(0, 0).text()
    assert "Ana" in tabelas[2].item(0, 5).text()


# --- M0 (PRD v3.0 §2): PDV não opera com caixa fechado ------------------------


def test_banner_de_caixa_fechado_orienta_e_abre_modal_sem_sair_do_pdv(
    app, pumpar, monkeypatch
):
    """P0#3: caixa fechado bloqueia a venda e oferece Abrir caixa no próprio PDV."""
    from PySide6.QtWidgets import QDialog

    _CAIXA_ABERTO["valor"] = False
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar({"token": "t", "usuario": {"id": 1, "nome": "Ana", "login": "ana"}})
    pagina = PaginaVendaBalcao(api, nivel="admin")
    pumpar(lambda: not pagina._banner_caixa.isHidden())

    # Formulário bloqueado enquanto o caixa estiver fechado.
    assert pagina._caixa_fechado is True
    assert pagina._btn_salvar.isEnabled() is False
    assert "Abra o caixa" in pagina._btn_salvar.toolTip()

    alvo = []
    pagina.navegar.connect(alvo.append)
    # Evita bloquear o teste: o modal é aberto, mas cancelado.
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    pagina._banner_caixa.findChild(QPushButton).click()
    assert alvo == []  # abre modal no PDV, não navega para outra tela


def test_banner_de_caixa_sumindo_quando_o_caixa_esta_aberto(app, pumpar):
    _CAIXA_ABERTO["valor"] = True  # teste anterior pode ter fechado
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar({"token": "t", "usuario": {"id": 1, "nome": "Ana", "login": "ana"}})
    pagina = PaginaVendaBalcao(api, nivel="admin")
    pumpar(lambda: pagina._banner_caixa.isHidden())


def test_banner_reaparece_ao_voltar_para_a_venda(app, pumpar, monkeypatch):
    """Voltar do Financeiro (caixa reaberto/fechado) reconfere o estado."""
    _CAIXA_ABERTO["valor"] = True
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar({"token": "t", "usuario": {"id": 1, "nome": "Ana", "login": "ana"}})
    pagina = PaginaVendaBalcao(api, nivel="admin")
    pumpar(lambda: pagina._banner_caixa.isHidden())

    _CAIXA_ABERTO["valor"] = False
    pagina._ir_para_venda()
    pumpar(lambda: not pagina._banner_caixa.isHidden())


# --- Revisão PDV out/2026 (Fase A — itens 1 a 8 e 17) ---------------------------


def test_estado_vazio_da_lista_de_itens_orienta(app, pumpar, pagina):
    """Sem itens: overlay com instrução + chips; cabeçalhos sempre visíveis (P1#7/#8)."""
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    editor = pagina._itens_editor
    assert not editor._vazio_itens.isHidden()  # overlay por cima da tabela
    assert not editor._tabela.horizontalHeader().isHidden()  # cabeçalho fixo
    assert "Busque um produto/serviço" in editor._vazio_itens.findChild(QLabel).text()

    _adicionar_item(pagina)
    assert editor._vazio_itens.isHidden()  # tabela de volta
    assert editor._tabela.rowCount() == 1
    editor._remover_linha(0)
    assert not editor._vazio_itens.isHidden()  # vazio de novo


def test_busca_sem_chip_enter_e_placeholder_curto(app, pumpar, pagina):
    """Placeholder curto, sem o chip “Enter” que parecia um botão (nº 3)."""
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    editor = pagina._itens_editor
    assert editor._entrada.placeholderText() == "Código, nome ou código de barras"
    chips = [
        w
        for w in editor._entrada.parentWidget().findChildren(QLabel)
        if w.property("kbdHint") == "true"
    ]
    assert chips == []


def test_codigo_de_barras_exato_adiciona_direto(app, pumpar, pagina, monkeypatch):
    """Bipe: EAN exato entra sem lista; foco volta à busca (revisão nº 3)."""
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    editor = pagina._itens_editor
    voltas = []
    monkeypatch.setattr(editor, "focar_busca", lambda: voltas.append(True))
    editor._entrada.setText("7891000100103")
    editor._adicionar_pela_busca()
    assert editor._tabela.rowCount() == 1
    assert editor._itens[0]["produto_id"] == 5
    assert voltas == [True]  # foco devolvido à busca para o próximo bipe


def test_busca_com_varios_candidatos_abre_lista_navegavel(
    app, pumpar, pagina, monkeypatch
):
    """Vários resultados: popup navegável em vez de “não encontrado” (nº 3)."""
    import printgest.ui.modulos.venda_balcao as mod

    extras = [
        {
            "id": 6,
            "codigo": "B016",
            "nome": "AdesivoTransparente 2mm",
            "preco_venda": "50.00",
            "codigo_barras": None,
        },
        {
            "id": 7,
            "codigo": "B017",
            "nome": "AdesivoEspelhado 2mm",
            "preco_venda": "60.00",
            "codigo_barras": None,
        },
    ]
    original = mod.EditorItensVenda._produtos_recebidos

    def com_extras(self, saida):
        original(self, saida)
        self._produtos.update({r["id"]: r for r in extras})
        for r in extras:
            self._por_nome[r["nome"].lower()] = r["id"]

    monkeypatch.setattr(mod.EditorItensVenda, "_produtos_recebidos", com_extras)
    editor = pagina._itens_editor
    editor.carregar(pagina._api)
    pumpar(lambda: "adesivoespelhado 2mm" in editor._por_nome)

    editor._entrada.setText("adesivo")
    chamado = []
    monkeypatch.setattr(editor._completer, "complete", lambda *a: chamado.append(True))
    editor._adicionar_pela_busca()
    assert chamado == [True]  # abriu a lista, não adds nem warning
    assert editor._tabela.rowCount() == 0


def test_finalizar_desabilitado_sem_itens_e_habilita_ao_adicionar(app, pumpar, pagina):
    """Finalizar com 0 itens: desabilitado + dica (revisão nº 4)."""
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    assert pagina._btn_salvar.isEnabled() is False
    assert "Adicione ao menos 1 item" in pagina._btn_salvar.toolTip()

    _adicionar_item(pagina)
    assert pagina._btn_salvar.isEnabled() is True
    assert pagina._btn_salvar.toolTip() == "Finalizar venda (F9)"

    pagina._itens_editor._remover_linha(0)
    assert pagina._btn_salvar.isEnabled() is False


def test_desconto_por_item_na_grade_entra_no_total(app, pumpar, pagina):
    """Coluna Desc. editável; desconto da linha entra no total (nº 2)."""
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    editor = pagina._itens_editor
    _adicionar_item(pagina)

    coluna = editor._COL_DESC_ITEM
    editor._tabela.item(0, coluna).setText("10")  # -10 no item de R$ 100
    assert editor._itens[0]["desconto"] == "10"
    assert editor._tabela.item(0, editor._COL_TOTAL).text() == "R$ 90,00"
    assert pagina._lbl_total.text() == "R$ 90,00"
    # e vai no payload
    assert editor.valor()[0]["desconto"] == "10"

    # desconto negativo não passa: vira 0
    editor._tabela.item(0, coluna).setText("-5")
    assert editor._itens[0]["desconto"] == "0"


def test_colunas_numericas_alinhadas_a_direita(app, pumpar, pagina):
    """Qtd/Unit/Desc/Total alinhadas à direita (revisão nº 2)."""
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    _adicionar_item(pagina)
    editor = pagina._itens_editor
    esperado = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    for coluna in (
        editor._COL_QTD,
        editor._COL_UNIT,
        editor._COL_DESC_ITEM,
        editor._COL_TOTAL,
    ):
        assert editor._tabela.item(0, coluna).textAlignment() == esperado


def test_falta_quando_recebido_nao_cobre_e_troco_quando_cobre(app, pumpar, pagina):
    """“Falta R$ X” em aviso; troco em verde quando cobre (nº 7)."""
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    _adicionar_item(pagina)  # total R$ 100
    pagina._recebido.definir("40")
    assert pagina._lbl_troco_rotulo.text() == "FALTA"
    assert pagina._lbl_troco.text() == "R$ 60,00"
    assert pagina._lbl_troco.property("role") == "atencao"

    pagina._recebido.definir("150")
    assert pagina._lbl_troco_rotulo.text() == "TROCO"
    assert pagina._lbl_troco.text() == "R$ 50,00"
    assert pagina._lbl_troco.property("role") == "success"

    # sem valor digitado: não grita “falta”
    pagina._recebido.definir(None)
    assert pagina._lbl_troco_rotulo.text() == "TROCO"


def test_resumo_tem_desconto_e_total_em_destaque(app, pumpar, pagina):
    """Bloco Subtotal/Desconto/Total com o Total em 28 px (nº 7)."""
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    _adicionar_item(pagina)
    pagina._desconto.definir("25")
    assert pagina._lbl_desconto_totais.text() == "-R$ 25,00"
    assert pagina._lbl_subtotal.text() == "R$ 100,00"
    assert pagina._lbl_total.text() == "R$ 75,00"
    assert pagina._lbl_total.objectName() == "totalPdv"


def test_resumo_fica_colado_na_barra_de_acoes(app, pumpar, pagina):
    """Resumo imediatamente acima do botão primário (nº 7/14)."""
    from PySide6.QtWidgets import QPushButton

    painel = pagina._lbl_total.parentWidget()  # cardLow do resumo
    coluna = painel.parentWidget().layout()
    idx_resumo = idx_acoes = None
    for i in range(coluna.count()):
        item = coluna.itemAt(i)
        wid = item.widget()
        if wid is painel:
            idx_resumo = i
        elif wid is not None and pagina._btn_salvar in wid.findChildren(QPushButton):
            idx_acoes = i
    assert idx_resumo is not None
    assert idx_acoes is not None
    assert idx_acoes - idx_resumo == 1  # nada entre o resumo e a barra


def test_wrappers_sem_faixa_cinza(app, pumpar, pagina):
    """Rótulos/checkboxes sobre fundo transparente (revisão nº 5)."""
    for wrapper in (
        pagina._campo_cliente,
        pagina._campo_vendedor,
        pagina._campo_troco,
        pagina._itens_editor._barra_editor(),
    ):
        assert wrapper.objectName() == "caixaForma"
    # checkbox sem faixa: QSS global (testado como texto do tema)
    from printgest.ui.theme import _QSS

    assert "QCheckBox, QRadioButton" in _QSS
    assert "background: transparent; /* sem faixa cinza atrás" in _QSS


def test_combo_vendedor_tem_placeholder(app, pumpar, pagina):
    """Vendedor vazio com placeholder, sem seleção silenciosa (nº 6)."""
    pumpar(lambda: pagina._vendedor.widget.count() > 0)
    combo = pagina._vendedor.widget
    assert combo.placeholderText() == "Selecione o vendedor"
    assert combo.currentIndex() == -1
    assert pagina._vendedor.valor() is None


def test_fonte_unica_sem_consolas_no_total(app):
    """Total/cabeçalho na família única do app — sem monoespaçada (nº 2/8).

    `Consolas` continua só no valor digitado da chave de produto (regra
    `QLineEdit[mono="true"]`) — monoespaçada é desejável ali (revisão nº 5 da
    tela de ativação); o que sai é o fallback do Total/métricas.
    """
    from printgest.ui import theme

    assert '"Inter", "Consolas"' not in theme._QSS  # regra antiga do valorCard
    assert "totalPdv" in theme._QSS
    assert isinstance(theme._resolver_familia(), str)
    assert theme.FONT_RESOLVIDA in ("Inter", "Segoe UI")


def test_seta_do_combo_vem_de_svg_embutido(app):
    """Seta de QComboBox por imagem SVG — sem a barra escura nativa (nº 6)."""

    from printgest.ui import theme

    assert "%asset_seta%" in theme._QSS
    svg = theme._ASSETS / "seta-combo.svg"
    assert svg.exists() and svg.stat().st_size > 0


def test_mira_sobre_nova_os_nao_existe_no_codigo(app):
    """Item 17: nenhuma sobreposição/efeito decorativo sobre o botão Nova OS."""
    efeitos = [
        w.graphicsEffect() for w in pagina_efeitos() if w.graphicsEffect() is not None
    ]
    assert efeitos == []


def pagina_efeitos():
    """Widgets que poderiam desenhar círculos translúcidos na barra do PDV."""
    from PySide6.QtWidgets import QWidget

    return [
        w
        for w in QWidget.findChildren(QApplication_active(), QWidget)
        if w.objectName() in {"chaveRapida"} or type(w).__name__ == "QPushButton"
    ]


def QApplication_active():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance()


# --- Verificação API ↔ endpoints (PDV) ---------------------------------------


def test_pdv_usa_apenas_catalogos_caixa_safe(app, pumpar):
    """PDV (CAIXA) não deve chamar /v1/usuarios (ADMIN) nem cadastros OPERADOR."""
    caminhos: list[tuple[str, str]] = []

    def handler(request):
        caminhos.append((request.method, request.url.path))
        return _handler(request)

    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "nome": "x", "login": "x"}})
    PaginaVendaBalcao(api)
    pumpar(lambda: "/v1/pdv/produtos" in [p for _, p in caminhos])

    vistos = {p for _, p in caminhos}
    assert "/v1/pdv/clientes" in vistos
    assert "/v1/pdv/produtos" in vistos
    assert "/v1/pdv/funcionarios" in vistos
    assert "/v1/pdv/operadores" in vistos
    assert "/v1/usuarios" not in vistos
    assert "/v1/clientes" not in vistos
    assert "/v1/produtos" not in vistos


def test_limpar_filtros_volta_para_todas_com_uma_requisicao(app, pumpar, pagina):
    pumpar(lambda: pagina._tabela.rowCount() == 1)
    pagina._btn_filtros["ok"].click()
    pumpar(lambda: len(_GETS) >= 2)
    antes = len(_GETS)

    pagina._limpar_filtros_historico()
    pumpar(lambda: len(_GETS) > antes)

    assert pagina._filtro == ""
    assert pagina._btn_filtros[""].isChecked() is True
    assert pagina._busca.texto() == ""
    assert _GETS[-1].url.params.get("status_venda") is None
    assert len(_GETS) == antes + 1  # uma única recarga, não duas


def test_resumo_consolidado_tem_rotulo_proprio(app, pagina):
    assert hasattr(pagina, "_lbl_resumo_consolidado")
    assert pagina._lbl_resumo_consolidado is not pagina._lbl_resumo_hist


def test_coluna_fiscal_mostra_documento_emitido(app, pagina):
    assert pagina._formatar_texto({"documento_fiscal_id": None}, "fiscal") == "—"
    assert (
        pagina._formatar_texto({"documento_fiscal_id": 321}, "fiscal") == "NFC-e #321"
    )


def test_erro_409_caixa_fechado_usa_mensagem_do_servidor(app, pagina, monkeypatch):
    vistos: list[tuple[str, str]] = []

    class CaixaMensagens:
        StandardButton = QMessageBox.StandardButton

        @staticmethod
        def warning(pai, titulo, texto, *_a, **_k):
            vistos.append((str(titulo), str(texto)))

        @staticmethod
        def critical(pai, titulo, texto, *_a, **_k):
            vistos.append((str(titulo), str(texto)))

    monkeypatch.setattr("printgest.ui.modulos.venda_balcao.QMessageBox", CaixaMensagens)
    pagina._erro_salvar("Caixa fechado — abra o caixa antes de registrar vendas.", 409)
    assert vistos
    titulo, texto = vistos[-1]
    assert titulo == "Caixa fechado"
    assert "abra o caixa" in texto.casefold()

    vistos.clear()
    pagina._erro_salvar("Estoque insuficiente para 'Adesivo'.", 409)
    titulo, texto = vistos[-1]
    assert titulo == "Conflito ao finalizar"
    assert "Estoque insuficiente" in texto


def test_erro_401_nao_derruba_sessao(app, pagina, monkeypatch):
    vistos: list[str] = []

    class CaixaMensagens:
        StandardButton = QMessageBox.StandardButton

        @staticmethod
        def warning(pai, titulo, texto, *_a, **_k):
            vistos.append(str(titulo))

        @staticmethod
        def critical(pai, titulo, texto, *_a, **_k):
            vistos.append(str(titulo))

    monkeypatch.setattr("printgest.ui.modulos.venda_balcao.QMessageBox", CaixaMensagens)
    pagina._erro_salvar("Sessão inválida.", 401)
    assert vistos[-1] == "Sessão encerrada"
    # A sessão permanece carregada (não houve limpeza automática).
    assert pagina._api.autenticado is True


def test_sku_exato_adiciona_pelo_cache_sem_chamar_endpoint(app, pumpar):
    """Variante com SKU próprio entra em `b015` local, sem roundtrip."""
    pagina = PaginaVendaBalcao(_api())
    pumpar(lambda: "b015" in pagina._itens_editor._por_codigo)
    assert "b015-3mm-frost" in pagina._itens_editor._por_codigo

    editor = pagina._itens_editor
    editor._entrada.setText("B015-3MM-FROST")
    editor._adicionar_pela_busca()
    assert editor._tabela.rowCount() == 1
    assert editor._itens[0]["produto_id"] == 5
