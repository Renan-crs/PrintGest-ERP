"""Concorrência na baixa de estoque — atualização otimista `WHERE saldo >= qtd`.

Regressão permanente: a suíte só exercitava a baixa sequencialmente. Aqui 20
threads disputam 10 unidades; exatamente 10 devem vencer (200) e 10 devem ser
recusadas (409), com saldo final zero — sem excesso e sem 500.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from app.db import SessionLocal
from app.models.cadastros import ProdutoEstoque
from tests.conftest import auth
from tests.test_vendas import _criar_produto, _entrada


def _saldo(produto_id: int, filial_id: int = 1) -> Decimal:
    db = SessionLocal()
    try:
        linha = (
            db.query(ProdutoEstoque)
            .filter(
                ProdutoEstoque.produto_id == produto_id,
                ProdutoEstoque.filial_id == filial_id,
            )
            .one()
        )
        return Decimal(linha.saldo)
    finally:
        db.close()


def test_baixa_concorrente_nao_estorna_estoque(client, admin_token):
    produto = _criar_produto(client, admin_token)
    _entrada(client, admin_token, produto["id"], 10)
    assert _saldo(produto["id"]) == Decimal(10)

    barreira = threading.Event()
    cabecalhos = auth(client, admin_token)
    payload = {
        "produto_id": produto["id"],
        "tipo": "saida",
        "quantidade": 1,
    }

    def sair() -> int:
        barreira.wait()
        return client.post(
            "/v1/estoque/movimentar", headers=cabecalhos, json=payload
        ).status_code

    with ThreadPoolExecutor(max_workers=20) as executor:
        futuros = [executor.submit(sair) for _ in range(20)]
        barreira.set()
        status = [f.result(timeout=30) for f in futuros]

    assert status.count(200) == 10
    assert status.count(409) == 10
    assert not [s for s in status if s not in (200, 409)]
    assert _saldo(produto["id"]) == Decimal(0)


def test_criacao_concorrente_de_posicao_de_estoque(client, admin_token):
    """Sem linha em `produto_estoque`: 8 entradas concorrentes não podem virar 500."""
    produto = _criar_produto(client, admin_token)
    barreira = threading.Event()
    cabecalhos = auth(client, admin_token)
    payload = {"produto_id": produto["id"], "tipo": "entrada", "quantidade": 1}

    def entrar() -> int:
        barreira.wait()
        return client.post(
            "/v1/estoque/movimentar", headers=cabecalhos, json=payload
        ).status_code

    with ThreadPoolExecutor(max_workers=8) as executor:
        futuros = [executor.submit(entrar) for _ in range(8)]
        barreira.set()
        status = [f.result(timeout=30) for f in futuros]

    assert status == [200] * 8
    assert _saldo(produto["id"]) == Decimal(8)
