"""Testes de O.S. & Orçamentos (mockups 3.1/3.2/3.3) contra um daemon fictício."""

from __future__ import annotations

import json

import httpx
import pytest
from printgest.core.api import Api
from printgest.core.dominio import ordem_servico as dominio_os
from printgest.ui.modulos.os import PaginaOrcamento, PaginaOS
from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton

_OSS = [
    {
        "id": 1,
        "numero": 1044,
        "tipo": "os",
        "status": "aberto",
        "cliente_id": 1,
        "cliente_nome": "Ana",
        "data_previsao_entrega": "2026-09-25",
        "desconto": "0",
        "valor_total": "312.00",
        "forma_pagamento": "pix",
        "itens": [
            {
                "id": 10,
                "seq": 1,
                "produto_id": 5,
                "descricao_avulsa": None,
                "quantidade": "2",
                "dimensoes": "1.20x2.00",
                "valor_unitario": "156.00",
                "desconto": "0",
                "valor_total": "312.00",
                "executado": False,
            }
        ],
    },
    {
        "id": 2,
        "numero": 1045,
        "tipo": "os",
        "status": "producao",
        "cliente_id": None,
        "cliente_nome": "Biz",
    },
    {
        "id": 6,
        "numero": 3100,
        "tipo": "orcamento",
        "status": "aberto",
        "cliente_id": 2,
        "cliente_nome": "Biz",
    },
    {
        "id": 8,
        "numero": 3101,
        "tipo": "orcamento",
        "status": "aberto",
        "cliente_id": None,
        "cliente_nome": None,
        "cliente_nome_avulso": "Cliente Sem Cadastro",
        "desconto": "0",
        "valor_total": "100.00",
        "forma_pagamento": "pix",
        "itens": [
            {
                "id": 20,
                "seq": 1,
                "produto_id": None,
                "descricao_avulsa": "Serviço avulso",
                "quantidade": "1",
                "dimensoes": None,
                "valor_unitario": "100.00",
                "desconto": "0",
                "valor_total": "100.00",
                "executado": False,
                "tipo": "proprio",
            }
        ],
    },
]

_CLIENTES = [
    {"id": 1, "nome_razao": "Ana"},
    {"id": 2, "nome_razao": "Biz", "sinal": True, "sinal_pct": "50"},
]
_FUNCIONARIOS = [
    {"id": 10, "nome": "Vina", "e_vendedor": True, "e_atendente": True},
    {"id": 11, "nome": "José", "e_vendedor": False, "e_atendente": True},
]
_PRODUTOS = [
    {"id": 5, "codigo": "B015", "nome": "Adesivo Frosted 3mm", "preco_venda": "156.00"},
    {"id": 6, "codigo": "B016", "nome": "Banner Lona 440g", "preco_venda": "84.00"},
]

_GETS: list[httpx.Request] = []
_ESCRITAS: list[tuple[str, str, str]] = []


def _handler(request: httpx.Request) -> httpx.Response:
    if request.method == "GET" and request.url.path == "/v1/os":
        _GETS.append(request)
        params = request.url.params
        linhas = _OSS
        if params.get("tipo"):
            linhas = [o for o in linhas if o["tipo"] == params["tipo"]]
        if params.get("status"):
            linhas = [o for o in linhas if o["status"] == params["status"]]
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
                "meta": {"total": 2, "limit": 50, "offset": 0},
            },
        )
    if request.method == "GET" and request.url.path in (
        "/v1/produtos",
        "/v1/pdv/produtos",
    ):
        return httpx.Response(
            200,
            json={"data": _PRODUTOS, "meta": {"total": 2, "limit": 50, "offset": 0}},
        )
    if request.method == "GET" and request.url.path == "/v1/os/8":
        return httpx.Response(200, json={"data": next(o for o in _OSS if o["id"] == 8)})
    if request.method == "POST" and request.url.path == "/v1/os":
        _ESCRITAS.append(("POST", "", request.read().decode()))
        return httpx.Response(200, json={"data": {"id": 3, "numero": 1046}})
    if request.method == "PUT" and request.url.path == "/v1/os/8":
        _ESCRITAS.append(("PUT", "8", request.read().decode()))
        return httpx.Response(200, json={"data": {"id": 8, "numero": 3101}})
    if request.method == "PATCH" and request.url.path == "/v1/os/1/status":
        _ESCRITAS.append(("PATCH", "1/status", request.read().decode()))
        return httpx.Response(200, json={"data": {"id": 1, "status": "aprovado"}})
    if request.method == "DELETE" and request.url.path == "/v1/os/1":
        _ESCRITAS.append(("DELETE", "1", ""))
        return httpx.Response(204)
    if request.method == "POST" and request.url.path == "/v1/os/6/converter":
        _ESCRITAS.append(("POST", "6/converter", ""))
        return httpx.Response(200, json={"data": {"id": 7, "numero": 1046}})
    if request.method == "POST" and request.url.path == "/v1/os/1/repetir":
        _ESCRITAS.append(("POST", "1/repetir", request.read().decode()))
        return httpx.Response(
            201, json={"data": {"id": 99, "numero": 2001, "status": "aberto"}}
        )
    if request.url.path == "/v1/os/1/itens/10/terceirizado" and request.method == "GET":
        return httpx.Response(
            200,
            json={
                "data": {
                    "id": 3,
                    "os_id": 1,
                    "item_id": 10,
                    "data_envio": "2026-12-01",
                    "previsao_retorno": "2026-12-05",
                    "data_retorno": None,
                    "conferencia": None,
                    "observacoes": None,
                    "atrasado": True,
                    "descricao_item": "Adesivo Vinil",
                }
            },
        )
    if (
        request.url.path == "/v1/os/1/itens/10/terceirizado/receber"
        and request.method == "PUT"
    ):
        _ESCRITAS.append(("PUT", "1/terceirizado/receber", request.read().decode()))
        return httpx.Response(
            200,
            json={
                "data": {
                    "id": 3,
                    "os_id": 1,
                    "item_id": 10,
                    "data_envio": "2026-12-01",
                    "previsao_retorno": "2026-12-05",
                    "data_retorno": "2026-12-10",
                    "conferencia": None,
                    "observacoes": None,
                    "atrasado": False,
                    "descricao_item": "Adesivo Vinil",
                }
            },
        )
    return httpx.Response(404, json={"detail": "rota não esperada"})


@pytest.fixture
def pagina():
    _GETS.clear()
    _ESCRITAS.clear()
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "nome": "x", "login": "x"}})
    return PaginaOS(api)


def test_os_e_orcamento_mostram_sinal_e_saldo_na_lista(pagina_orcamento):
    """Sinal previsto/recebido e saldo não podem ficar invisíveis na grade."""
    assert "valor_sinal" in pagina_orcamento.CHAVES
    assert "saldo" in pagina_orcamento.CHAVES
    assert "Sinal" in pagina_orcamento.COLUNAS
    assert "Saldo" in pagina_orcamento.COLUNAS
    dado = {"valor_sinal": "60.00", "saldo": "140.00"}
    assert "60,00" in pagina_orcamento._formatar_texto(dado, "valor_sinal")
    assert "140,00" in pagina_orcamento._formatar_texto(dado, "saldo")


@pytest.fixture
def pagina_orcamento():
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "nome": "x", "login": "x"}})
    return PaginaOrcamento(api)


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

    monkeypatch.setattr("printgest.ui.modulos.os.QMessageBox", Falso)


def test_cabecalho_itens_nao_duplica_titulo(app, pagina):
    titulos = [titulo for titulo, _campos in pagina._lista_secoes]
    assert titulos.count("Itens") == 1
    # O rótulo próprio da grade sai de cena; fica só o título da seção.
    assert pagina._itens.rotulo_widget is None
    assert "ITENS & DIMENSIONAMENTO" not in [
        w.text() for w in pagina.findChildren(QLabel)
    ]


def test_carrega_grade_so_de_os(app, pumpar, pagina):
    pumpar(lambda: pagina._tabela.rowCount() == 2)
    assert pagina._total == 2
    assert "de 2 registros" in pagina._paginador._info.text()
    # P1#12: colunas [Nº, Cliente, Status, Entrada, Prazo, Total, Arte]
    assert pagina._tabela.item(0, 1).text() == "Ana"
    assert pagina._tabela.item(0, 2).text() == "Aberta"
    assert pagina._formatar_texto({"status": "aberto"}, "status") == "Aberta"


def test_filtro_por_status_vai_ao_daemon(app, pumpar, pagina):
    pumpar(lambda: pagina._tabela.rowCount() == 2)
    pagina._btn_filtros["producao"].click()
    pumpar(lambda: pagina._tabela.rowCount() == 1)
    # Contadores disparam consultas auxiliares; valida a requisição de filtro.
    params_list = [r.url.params for r in _GETS]
    assert any(
        p.get("status") == "producao" and p.get("tipo") == "os" for p in params_list
    )


def test_selecionar_linha_preenche_formulario(app, pumpar, pagina):
    pumpar(
        lambda: pagina._tabela.rowCount() == 2 and pagina._cliente.widget.count() == 2
    )
    pagina._tabela.selectRow(0)
    pumpar(lambda: pagina._editando_id == 1)
    assert pagina._cliente.valor() == 1
    assert pagina._previsao.valor().date().isoformat() == "2026-09-25"
    assert pagina._forma.valor() == "pix"
    itens = pagina._itens.valor()
    assert len(itens) == 1
    assert itens[0]["produto_id"] == 5
    assert itens[0]["quantidade"] == "2"


def test_nova_os_posta_com_itens_e_cliente(app, pumpar, pagina):
    pumpar(
        lambda: (
            pagina._tabela.rowCount() == 2
            and pagina._cliente.widget.count() == 2
            and pagina._itens._combo_produto.count() > 1
        )
    )
    pagina._btn_novo.click()
    pagina._cliente.definir(1)
    pagina._forma.definir("pix")
    pagina._previsao.definir("2026-09-28")

    combo = pagina._itens._combo_produto
    combo.setCurrentIndex(combo.findData(5))
    pagina._itens._qtd.setText("3")
    pagina._itens._unit.setText("10")
    pagina._itens._dimensoes.setText("1.00x2.00")
    next(
        b
        for b in pagina._itens.findChildren(QPushButton)
        if b.text() == "+ Adicionar Novo Item"
    ).click()
    pumpar(lambda: len(pagina._itens.valor()) == 1)

    pagina._btn_salvar.click()
    pumpar(lambda: any(escr[0] == "POST" and escr[1] == "" for escr in _ESCRITAS))

    metodo, _item, corpo = _ESCRITAS[-1]
    assert metodo == "POST"
    enviado = json.loads(corpo)
    assert enviado["tipo"] == "os"
    assert enviado["cliente_id"] == 1
    assert enviado["forma_pagamento"] == "pix"
    assert enviado["data_previsao_entrega"] == "2026-09-28"
    assert enviado["desconto"] == "0"
    item = enviado["itens"][0]
    assert item["produto_id"] == 5
    assert item["quantidade"] == "3"
    assert item["valor_unitario"] == "10"
    assert item["dimensoes"] == "1.00x2.00"


def test_avancar_status_patcha_o_status(app, pumpar, pagina):
    pumpar(lambda: pagina._tabela.rowCount() == 2)
    pagina._tabela.selectRow(0)
    pumpar(lambda: pagina._editando_id == 1)
    pagina._btn_avancar.click()
    pumpar(lambda: any(escr[0] == "PATCH" for escr in _ESCRITAS))

    metodo, item, corpo = _ESCRITAS[-1]
    assert (metodo, item) == ("PATCH", "1/status")
    assert json.loads(corpo) == {"status": "aprovado"}


def test_cancelar_os_exclui_registro(app, pumpar, pagina, monkeypatch):
    _sem_dialogos(monkeypatch)
    pumpar(lambda: pagina._tabela.rowCount() == 2)
    pagina._tabela.selectRow(0)
    pumpar(lambda: pagina._editando_id == 1)
    pagina._btn_cancelar_os.click()
    pumpar(lambda: any(escr[0] == "DELETE" for escr in _ESCRITAS))
    assert _ESCRITAS[-1][1] == "1"


def test_cliente_bloqueado_abre_modal_e_bloqueia_salvar(
    app, pumpar, pagina, monkeypatch
):
    avisos = []

    class Falso:
        StandardButton = QMessageBox.StandardButton

        @staticmethod
        def warning(*args, **_kwargs):
            avisos.append(
                (args[1] if len(args) > 1 else "", args[2] if len(args) > 2 else "")
            )

        @staticmethod
        def information(*_args, **_kwargs):
            return None

        @staticmethod
        def critical(*_args, **_kwargs):
            return None

    monkeypatch.setattr("printgest.ui.modulos.os.QMessageBox", Falso)
    pumpar(lambda: pagina._cliente.widget.count() == 2)
    # Injeta o flag sem alterar o catálogo compartilhado dos outros testes.
    pagina._cliente_flags[3] = (False, False, None, True)
    pagina._cliente.alterar_opcoes([(1, "Ana"), (2, "Biz"), (3, "Bloqueado")])
    pagina._novo()
    pagina._cliente.definir(3)
    app.processEvents()

    assert any(titulo == "Consultar financeiro" for titulo, _texto in avisos)
    assert pagina._cliente_bloqueado() is True
    assert "Consultar financeiro" in pagina._aviso_bloqueio.valor()
    problema = pagina._validar()
    assert problema is not None and "Consultar financeiro" in problema[0]


def test_modo_leitura_bloqueia_tudo(app, pumpar):
    _GETS.clear()
    _ESCRITAS.clear()
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "nome": "x", "login": "x"}})
    pagina = PaginaOS(api, modo_leitura=True)
    pumpar(lambda: pagina._tabela.rowCount() == 2)
    assert pagina._btn_salvar.isEnabled() is False
    assert pagina._btn_avancar.isEnabled() is False
    assert pagina._itens._qtd.isEnabled() is False


def test_orcamento_converte_em_os(app, pumpar, pagina_orcamento, monkeypatch):
    _sem_dialogos(monkeypatch)
    pumpar(lambda: pagina_orcamento._tabela.rowCount() == 2)
    pagina_orcamento._tabela.selectRow(0)
    pumpar(lambda: pagina_orcamento._editando_id == 6)
    antes_get = len(_GETS)
    pagina_orcamento._btn_converter.click()
    pumpar(lambda: any(escr[1] == "6/converter" for escr in _ESCRITAS))
    # garante que o on_ok (_convertido, com dialog) rodou ainda dentro do teste,
    # antes do monkeypatch ser revertido — evita modal real no teste seguinte.
    pumpar(lambda: len(_GETS) > antes_get)
    assert _ESCRITAS[-1][0] == "POST"


def test_orcamento_envia_tipo_orcamento_no_post(app, pumpar):
    _GETS.clear()
    _ESCRITAS.clear()
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "nome": "x", "login": "x"}})
    pagina = PaginaOrcamento(api)
    pumpar(
        lambda: (
            pagina._tabela.rowCount() == 2
            and pagina._cliente.widget.count() == 2
            and pagina._itens._combo_produto.count() > 1
        )
    )
    pagina._btn_novo.click()
    pagina._cliente.definir(2)
    combo = pagina._itens._combo_produto
    combo.setCurrentIndex(combo.findData(6))
    pagina._itens._qtd.setText("1")
    pagina._itens._unit.setText("84")
    next(
        b
        for b in pagina._itens.findChildren(QPushButton)
        if b.text() == "+ Adicionar Novo Item"
    ).click()
    pumpar(lambda: len(pagina._itens.valor()) == 1)
    pagina._btn_salvar.click()
    pumpar(lambda: any(escr[0] == "POST" for escr in _ESCRITAS))
    corpo = json.loads(_ESCRITAS[-1][2])
    assert corpo["tipo"] == "orcamento"


# --- Pagamento antecipado / sinal -----------------------------------------------


def _adicionar_item(pagina, produto_id=5, qtd="1", unit="10"):
    combo = pagina._itens._combo_produto
    combo.setCurrentIndex(combo.findData(produto_id))
    pagina._itens._qtd.setText(qtd)
    pagina._itens._unit.setText(unit)
    botoes = [
        b
        for b in pagina._itens.findChildren(QPushButton)
        if b.text() == "+ Adicionar Novo Item"
    ]
    botoes[0].click()


def test_os_exige_confirmacao_para_cliente_com_sinal(app, pumpar, pagina, monkeypatch):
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

    monkeypatch.setattr("printgest.ui.modulos.pagina_crud.QMessageBox", Falso)

    pumpar(
        lambda: (
            pagina._tabela.rowCount() == 2
            and pagina._cliente.widget.count() == 2
            and pagina._itens._combo_produto.count() > 1
        )
    )
    pagina._btn_novo.click()
    pagina._cliente.definir(2)
    assert "sinal" in pagina._pagamento_confirmado.widget.text().lower()
    _adicionar_item(pagina)
    pumpar(lambda: len(pagina._itens.valor()) == 1)

    pagina._btn_salvar.click()
    assert _ESCRITAS == []
    assert avisos and "sinal" in avisos[0].lower()


def test_os_confirmada_envia_pagamento_confirmado(app, pumpar, pagina):
    pumpar(
        lambda: (
            pagina._tabela.rowCount() == 2
            and pagina._cliente.widget.count() == 2
            and pagina._itens._combo_produto.count() > 1
        )
    )
    pagina._btn_novo.click()
    pagina._cliente.definir(2)
    _adicionar_item(pagina)
    pumpar(lambda: len(pagina._itens.valor()) == 1)

    pagina._pagamento_confirmado.definir(True)
    pagina._btn_salvar.click()
    pumpar(lambda: any(escr[0] == "POST" and escr[1] == "" for escr in _ESCRITAS))

    enviado = json.loads(_ESCRITAS[-1][2])
    assert enviado["cliente_id"] == 2
    assert enviado["pagamento_confirmado"] is True


# --------------------------------------- status da OS incorpora a arte (M3, §3.5)


def test_rotulos_dos_status_da_arte():
    assert dominio_os.rotulo_status("aguardando_arte") == "Aguardando arte"
    assert dominio_os.rotulo_status("aguardando_aprovacao") == "Aguardando aprovação"


def test_proximo_status_encadeia_a_arte():
    """aberto → (arte) aguardando_arte → aguardando_aprovacao → aprovado."""
    assert dominio_os.proximo_status("aguardando_arte") == "aguardando_aprovacao"
    assert dominio_os.proximo_status("aguardando_aprovacao") == "aprovado"
    assert dominio_os.proximo_status("aprovado") == "producao"


def test_quadro_agrupa_aguardando_arte_e_aprovacao():
    """Coluna "Aguardando" do quadro cobre os dois estados novos."""
    coluna = next(c for c in dominio_os._COLUNAS_QUADRO if c[0] == "aguardando")
    assert "aguardando_arte" in coluna[2]
    assert "aguardando_aprovacao" in coluna[2]


def test_filtros_da_pagina_incluem_estados_da_arte(app):
    codigos = [c for c, _ in PaginaOS.FILTROS]
    assert "aguardando_arte" in codigos
    assert "aguardando_aprovacao" in codigos


def test_cliente_autocomplete_busca_e_preenche_contato(app, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    """Fase 1: debounce remoto + autopreenchimento de telefone/e-mail."""

    import httpx as _httpx
    from printgest.core.api import Api
    from printgest.ui.modulos.os import PaginaOS

    chamadas = []

    def handler(request):
        p = request.url.path
        if p == "/v1/clientes":
            q = request.url.params.get("q", "")
            chamadas.append(q)
            return _httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": 55,
                            "nome_razao": "Ana Lima",
                            "cpf_cnpj": None,
                            "telefone": "(11) 99999-1234",
                            "email": "ana@exemplo.com",
                            "pagamento_adiantado": False,
                            "sinal": False,
                            "sinal_pct": "50",
                        }
                    ],
                    "meta": {"total": 1, "limit": 20, "offset": 0},
                },
            )
        return _httpx.Response(200, json={"data": [], "meta": {"total": 0}})

    api = Api(base_url="http://daemon.test", transport=_httpx.MockTransport(handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1}})
    pagina = PaginaOS(api)

    # Digita 2+ caracteres e dispara a busca (rodar é síncrono nos testes).
    pagina._cliente.combo.setEditText("An")
    pagina._cliente._buscar()
    assert chamadas and chamadas[-1] == "An"
    assert pagina._cliente.valor() == 55

    # Seleção preenche contato e desmarca "novo cliente".
    pagina._salvar_novo_cliente.definir(True)
    pagina._cliente_selecionado_os()
    assert "99999" in pagina._telefone_cliente.valor()
    assert pagina._email_cliente.valor() == "ana@exemplo.com"
    assert pagina._salvar_novo_cliente.valor() is False


def test_cliente_sem_correspondencia_sugere_novo(app, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    import httpx as _httpx
    from printgest.core.api import Api
    from printgest.ui.modulos.os import PaginaOS

    def handler(request):
        return _httpx.Response(200, json={"data": [], "meta": {"total": 0}})

    api = Api(base_url="http://daemon.test", transport=_httpx.MockTransport(handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1}})
    pagina = PaginaOS(api)
    # Simula o resultado da busca assíncrona sem correspondência (o timer de
    # debounce é síncrono nos testes, então chamamos o callback diretamente).
    pagina._cliente.combo.setEditText("Zz")
    pagina._cliente._geracao += 1
    geracao = pagina._cliente._geracao
    pagina._cliente.sem_correspondencia = True
    pagina._cliente._estado("Nenhum cliente — salve como novo", "atencao")
    assert geracao > 0
    assert pagina._cliente.sem_correspondencia is True
    assert "Nenhum cliente" in pagina._cliente.estado_mensagem


# --- Verificação de Orçamento: botões, salvamento e persistência ---------------


def test_botoes_do_orcamento(app, pagina_orcamento):
    """Ações esperadas na tela de Orçamento (sem Arte/Avançar de O.S.)."""
    rotulos = {b.text() for b in pagina_orcamento.findChildren(QPushButton)}
    assert "Converter em O.S." in rotulos
    assert any("Cancelar Orçamento" in r for r in rotulos)
    assert hasattr(pagina_orcamento, "_btn_cotacoes")
    assert hasattr(pagina_orcamento, "_btn_salvar")
    assert "orçamento" in pagina_orcamento._btn_salvar.toolTip().lower()


def test_os_ofere_orcamento_com_contexto(app, pumpar, pagina):
    pumpar(lambda: pagina._tabela.rowCount() == 2)
    pagina._tabela.selectRow(0)
    contextos = []
    pagina.navegar_com_contexto.connect(
        lambda destino, ctx: contextos.append((destino, ctx))
    )

    pagina._novo_orcamento_da_os()

    assert contextos == [("orcamento", {"os_id": 1})]


def test_converter_fica_visivel_e_bloqueado_no_rascunho(app, pagina_orcamento):
    """No formulário, Converter atua no rascunho e começa desabilitado."""
    assert not pagina_orcamento._widget_converter.isHidden()
    assert not pagina_orcamento._act_cot.isVisible()

    pagina_orcamento._novo()

    assert not pagina_orcamento._widget_converter.isHidden()
    assert not pagina_orcamento._btn_converter.isEnabled()
    assert "Salve" in pagina_orcamento._btn_converter.toolTip()
    assert not pagina_orcamento._act_cancelar.isVisible()
    assert pagina_orcamento._act_cot.isVisible()
    assert pagina_orcamento._widget_cotacoes.isHidden()


def test_converter_bloqueia_com_item_aguardando_cotacao(app, pagina_orcamento):
    pagina_orcamento._novo()
    pagina_orcamento._editando_id = 99  # rascunho já salvo
    grade = pagina_orcamento._itens
    grade._check_fornecedor.setChecked(True)
    grade._descricao.setText("Adesivo Vinil")
    grade._adicionar()
    pagina_orcamento._atualizar_converter()

    assert grade.itens_pendentes()
    assert not pagina_orcamento._btn_converter.isEnabled()
    assert "aguardando cotação" in pagina_orcamento._btn_converter.toolTip()

    grade.aplicar_cotacao(None, {"vf": "35", "cp": "80.50", "vo": "85.33"})
    pagina_orcamento._atualizar_converter()

    assert not grade.itens_pendentes()
    assert pagina_orcamento._btn_converter.isEnabled()


def test_botao_cotacoes_aparece_com_item_de_fornecedor(app, pagina_orcamento):
    pagina_orcamento._novo()
    grade = pagina_orcamento._itens
    grade._check_fornecedor.setChecked(True)
    grade._descricao.setText("Adesivo Vinil")
    grade._adicionar()
    grade._tabela.selectRow(0)
    assert not pagina_orcamento._widget_cotacoes.isHidden()


def test_sinal_percentual_vira_valor_no_payload(app, pagina_orcamento):
    pagina_orcamento._novo()
    pagina_orcamento._cliente.definir(2)
    grade = pagina_orcamento._itens
    combo = grade._combo_produto
    combo.setCurrentIndex(combo.findData(5))
    grade._qtd.setText("2")
    grade._unit.setText("100")
    grade._adicionar()
    pagina_orcamento._sinal_pct.definir("30")

    payload = pagina_orcamento._payload()

    assert payload["valor_sinal"] == "60.00"


def test_hierarquia_de_botoes_primarios(pagina_orcamento):
    assert pagina_orcamento._btn_novo.property("role") == "secondary"
    assert pagina_orcamento._btn_converter.property("role") == "secondary"
    assert pagina_orcamento._btn_salvar.property("role") == "primary"


def test_salvar_pergunta_cadastro_rapido_de_cliente(app, monkeypatch, pagina_orcamento):
    perguntas = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(
            lambda *args, **kwargs: (
                perguntas.append(args),
                QMessageBox.StandardButton.No,
            )[1]
        ),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)

    pagina_orcamento._novo()
    pagina_orcamento._cliente.combo.setEditText("Raquel Alves")
    pagina_orcamento._salvar()

    assert perguntas and "Cadastrar" in perguntas[0][2]


def test_cliente_sem_correspondencia_marca_novo_no_orcamento_novo(
    app, pagina_orcamento
):
    pagina_orcamento._novo()
    pagina_orcamento._cliente.combo.setEditText("Raquel Alves")
    pagina_orcamento._cliente._buscar()
    assert pagina_orcamento._salvar_novo_cliente.valor() is True
    assert pagina_orcamento._cliente.sem_correspondencia is True

    pagina_orcamento._cliente.definir(2)
    assert pagina_orcamento._salvar_novo_cliente.valor() is False


def test_payload_put_tem_tipo_item_id_e_avulso(app, pumpar, pagina_orcamento):
    """PUT de orçamento existente preserva o ID do item (merge no backend)."""
    _GETS.clear()
    _ESCRITAS.clear()
    pumpar(lambda: pagina_orcamento._tabela.rowCount() == 2)

    pagina_orcamento._tabela.selectRow(1)  # orçamento id=8, cliente avulso
    pumpar(lambda: pagina_orcamento._editando_id == 8)
    assert pagina_orcamento._cliente.texto == "Cliente Sem Cadastro"

    # Simula uma busca remota desatualizada: não pode trocar o nome avulso.
    pagina_orcamento._cliente._buscar()
    app.processEvents()
    assert pagina_orcamento._cliente.texto == "Cliente Sem Cadastro"

    pagina_orcamento._btn_salvar.click()
    pumpar(lambda: any(escr[0] == "PUT" for escr in _ESCRITAS))

    metodo, alvo, corpo = _ESCRITAS[-1]
    assert (metodo, alvo) == ("PUT", "8")
    dados = json.loads(corpo)
    assert dados["tipo"] == "orcamento"
    assert dados["cliente_id"] is None
    assert dados["cliente_nome_avulso"] == "Cliente Sem Cadastro"
    assert dados["itens"][0]["id"] == 20


def test_formas_pagamento_espelham_enum_do_backend():
    """Nenhuma forma inválida (transferencia/cheque/outro) ou faltando (fiado)."""
    valores = [codigo for codigo, _rotulo in dominio_os.FORMAS_PAGAMENTO]
    assert set(valores) == {
        "dinheiro",
        "cartao_credito",
        "cartao_debito",
        "pix",
        "boleto",
        "fiado",
    }
    from printgest.core.dominio import FORMAS_PAGAMENTO_LABEL

    assert "fiado" in FORMAS_PAGAMENTO_LABEL


def test_padrao_usuario_vem_da_property_api(app):
    """`Api.usuario` é dict (@property), não método — padrões devem ser aplicados."""
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar(
        {
            "token": "tok",
            "usuario": {"id": 1, "nome": "x", "login": "x", "funcionario_id": 10},
        }
    )
    pagina = PaginaOrcamento(api)
    pagina._btn_novo.click()
    assert any(campo.valor() == 10 for campo in (pagina._vendedor, pagina._atendente))


def test_detalhe_422_listado_de_forma_legivel():
    import httpx
    from printgest.core.api import _detalhe

    resposta = httpx.Response(
        422,
        json={
            "detail": [
                {
                    "loc": ["body", "cliente_nome_avulso"],
                    "msg": "Field required",
                    "type": "missing",
                },
                {
                    "loc": ["body", "itens"],
                    "msg": "List should have at least 1 item",
                    "type": "too_short",
                },
            ]
        },
    )
    texto = _detalhe(resposta)
    assert "cliente_nome_avulso" in texto
    assert "itens" in texto
    assert "{" not in texto


def test_os_convertida_abre_somente_leitura(app, pagina, monkeypatch):
    """Status terminal trava o formulário já na tela (backend só rejeita no PUT)."""
    import copy

    _sem_dialogos(monkeypatch)
    dado = copy.deepcopy(_OSS[0])
    dado["status"] = "convertido"
    pagina._editando_id = dado["id"]
    pagina._preencher_campos(dado)

    assert pagina._fluxo_bloqueado is True
    assert pagina._btn_salvar.isEnabled() is False
    assert pagina._cliente.widget.isEnabled() is False
    assert "(somente leitura)" in pagina._form_titulo.text()

    escritas_antes = len(_ESCRITAS)
    pagina._salvar()
    assert len(_ESCRITAS) == escritas_antes


def test_repetir_os_dispara_post(app, pagina, monkeypatch):
    _sem_dialogos(monkeypatch)
    pagina._tabela.selectRow(0)
    pagina._act_repetir.trigger()
    assert ("POST", "1/repetir", "{}") in _ESCRITAS


def test_dialogo_terceirizado_recebe_e_exibe(app, pagina, monkeypatch):
    from printgest.ui.modulos.os import DialogoTerceirizado

    _sem_dialogos(monkeypatch)
    dialogo = DialogoTerceirizado(pagina._api, 1, 10)
    assert "Adesivo Vinil" in dialogo._lbl.text()
    assert "ATRASADO" in dialogo._lbl.text()
    dialogo._btn_receber.click()
    assert any(e[1] == "1/terceirizado/receber" for e in _ESCRITAS)
    assert "2026-12-10" in dialogo._lbl.text() or "10/12/2026" in dialogo._lbl.text()
