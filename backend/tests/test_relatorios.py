"""Relatórios gerenciais (`/v1/relatorios`): RBAC + aniversariantes + ranking."""

from __future__ import annotations

import uuid

from app.core.fuso import hoje_local
from tests.conftest import auth


def _u() -> str:
    return uuid.uuid4().hex[:8]


def _operador(client, admin_token):
    login = f"relop{_u()}"
    resp = client.post(
        "/v1/usuarios",
        headers=auth(client, admin_token),
        json={
            "nome": f"Operador Rel {login}",
            "login": login,
            "senha": "senha12345",
            "nivel_acesso": "operador",
        },
    )
    assert resp.status_code == 200, resp.text
    return client.post(
        "/v1/auth/login", json={"login": login, "senha": "senha12345"}
    ).json()["data"]["token"]


def test_relatorios_exige_gerente(client, admin_token):
    token_op = _operador(client, admin_token)
    for caminho in ("/clientes", "/servicos", "/aniversariantes"):
        resp = client.get(f"/v1/relatorios{caminho}", headers=auth(client, token_op))
        assert resp.status_code == 403, caminho


def test_aniversariantes_por_mes(client, admin_token):
    headers = auth(client, admin_token)
    nome = f"Aniversariante {_u()}"
    resp = client.post(
        "/v1/clientes",
        headers=headers,
        json={
            "nome_razao": nome,
            "tipo_pessoa": "pf",
            "data_nascimento": "1990-12-15",
            "celular": "(11) 99999-0000",
        },
    )
    assert resp.status_code == 200, resp.text

    dezembro = client.get(
        "/v1/relatorios/aniversariantes", headers=headers, params={"mes": 12}
    )
    assert dezembro.status_code == 200, dezembro.text
    achado = next(c for c in dezembro.json()["data"] if c["nome"] == nome)
    assert achado["dia"] == 15
    assert achado["idade_no_aniversario"] == hoje_local().year - 1990

    janeiro = client.get(
        "/v1/relatorios/aniversariantes", headers=headers, params={"mes": 1}
    ).json()["data"]
    assert all(c["nome"] != nome for c in janeiro)


def test_os_entra_no_ranking_de_servicos(client, admin_token):
    headers = auth(client, admin_token)
    cliente = client.post(
        "/v1/clientes",
        headers=headers,
        json={"nome_razao": f"Cliente Rel {_u()}", "tipo_pessoa": "pf"},
    ).json()["data"]
    descricao = f"Servico Rel {_u()}"
    resp = client.post(
        "/v1/os",
        headers=headers,
        json={
            "tipo": "os",
            "cliente_id": cliente["id"],
            "itens": [
                {"descricao_avulsa": descricao, "quantidade": 2, "valor_unitario": 10}
            ],
        },
    )
    assert resp.status_code == 200, resp.text

    # Ranking paginado (limite padrão 20): na suíte completa há centenas de
    # serviços de outros testes — percorre as páginas até achar o deste.
    achado = None
    offset = 0
    while achado is None:
        pagina = client.get(
            "/v1/relatorios/servicos",
            headers=headers,
            params={"dias": 3650, "limite": 200, "offset": offset},
        ).json()
        achado = next((i for i in pagina["data"] if i["nome"] == descricao), None)
        offset += len(pagina["data"])
        if not pagina["data"] or offset >= pagina["meta"]["total"]:
            break
    assert achado is not None
    assert achado["ocorrencias"] >= 1
    assert float(achado["receita"]) >= 20
