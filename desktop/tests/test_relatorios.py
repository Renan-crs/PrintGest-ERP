"""Tela de Relatórios: sub-abas consomem dashboard + `/v1/relatorios/*`."""

from __future__ import annotations

import httpx
from printgest.core.api import Api
from printgest.ui.modulos.relatorios import (
    PaginaRelAniversariantes,
    PaginaRelatorios,
    PaginaRelClientes,
    PaginaRelServicos,
    PaginaRelVendas,
)


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/v1/dashboard/resumo":
        return httpx.Response(
            200,
            json={
                "data": {
                    "vendas_hoje_qtd": 2,
                    "vendas_hoje_valor": "100.00",
                    "vendas_7_dias": [
                        {"data": "2026-12-09", "valor": "100.00"},
                        {"data": "2026-12-10", "valor": "50.00"},
                    ],
                    "faturamento_previsto": [
                        {"data": "2026-12-10", "valor": "20.00"},
                    ],
                }
            },
        )
    if path == "/v1/relatorios/vendas":
        return httpx.Response(
            200,
            json={
                "data": {
                    "de": request.url.params.get("de"),
                    "ate": request.url.params.get("ate"),
                    "agrupamento": "dia",
                    "serie": [
                        {"periodo_inicio": "2026-12-09", "valor": "100.00"},
                        {"periodo_inicio": "2026-12-10", "valor": "50.00"},
                    ],
                    "total_atual": "150.00",
                    "total_anterior": None,
                }
            },
        )
    if path == "/v1/relatorios/vendas/dia":
        return httpx.Response(
            200,
            json={
                "data": {
                    "data": request.url.params.get("data"),
                    "itens": [
                        {
                            "origem": "os",
                            "id": 7,
                            "descricao": "O.S. #7",
                            "cliente": "Ana",
                            "valor": "100.00",
                        }
                    ],
                    "total": "100.00",
                }
            },
        )
    if path == "/v1/relatorios/clientes":
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "cliente_id": 1,
                        "nome": "Ana",
                        "compras": 3,
                        "valor_total": "300.00",
                        "ultima_compra": "2026-12-09",
                    }
                ],
                "meta": {"total": 1, "limit": 1, "offset": 0},
            },
        )
    if path == "/v1/relatorios/servicos":
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "produto_id": 5,
                        "nome": "Adesivo Vinil",
                        "quantidade": "24",
                        "receita": "240.00",
                        "ocorrencias": 2,
                    }
                ],
                "meta": {"total": 1, "limit": 1, "offset": 0},
            },
        )
    if path == "/v1/relatorios/aniversariantes":
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "cliente_id": 1,
                        "nome": "Ana",
                        "dia": 15,
                        "data_nascimento": "1990-12-15",
                        "idade_no_aniversario": 36,
                        "telefone": None,
                        "celular": "(11) 99999-0000",
                        "email": "ana@pg.com",
                    }
                ],
                "meta": {"total": 1, "limit": 1, "offset": 0},
            },
        )
    return httpx.Response(404, json={"detail": "rota não esperada"})


def _api() -> Api:
    api = Api(base_url="http://daemon.test", transport=httpx.MockTransport(_handler))
    api.autenticar({"token": "tok", "usuario": {"id": 1, "nome": "x", "login": "x"}})
    return api


def test_rel_vendas_preenche_serie_e_resumo(app):
    pagina = PaginaRelVendas(_api())
    assert len(pagina._grafico._serie) == 2
    assert "150" in pagina._lbl_resumo.text()
    assert pagina._btn_pdf.isEnabled()
    # Detalhe do dia via clique na barra (mock síncrono do conftest).
    pagina._abrir_detalhe("2026-12-09")
    assert pagina._tabela_detalhe.rowCount() == 1
    assert "Ana" in pagina._tabela_detalhe.item(0, 2).text()


def test_rel_clientes_e_servicos_preenchem(app):
    clientes = PaginaRelClientes(_api())
    assert clientes._tabela.rowCount() == 1
    assert "Ana" in clientes._tabela.item(0, 0).text()

    servicos = PaginaRelServicos(_api())
    assert servicos._tabela.rowCount() == 1
    assert "Adesivo Vinil" in servicos._tabela.item(0, 0).text()


def test_rel_aniversariantes_preenche(app):
    pagina = PaginaRelAniversariantes(_api())
    assert pagina._tabela.rowCount() == 1
    assert "Ana" in pagina._tabela.item(0, 1).text()


def test_host_respeita_rbac(app):
    gerente = PaginaRelatorios(_api(), nivel="gerente")
    assert len(gerente._abas) == 4
    operador = PaginaRelatorios(_api(), nivel="operador")
    assert operador._abas == []
