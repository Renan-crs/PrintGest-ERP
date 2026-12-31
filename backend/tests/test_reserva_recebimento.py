"""Reserva de estoque e recebimento de pedido de compra (P0 do roadmap)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from app.db import SessionLocal
from app.models.cadastros import MovimentoEstoque, ProdutoEstoque
from app.models.movimento import PedidoCompra, PedidoCompraItem
from tests.conftest import auth
from tests.test_vendas import _criar_produto, _entrada


def _posicao(produto_id: int) -> tuple[Decimal, Decimal]:
    db = SessionLocal()
    try:
        est = (
            db.query(ProdutoEstoque)
            .filter(ProdutoEstoque.produto_id == produto_id)
            .first()
        )
        if est is None:
            return Decimal(0), Decimal(0)
        return Decimal(est.saldo), Decimal(est.reservado)
    finally:
        db.close()


def test_reservar_nao_baixa_saldo_e_liberar_devolve(client, admin_token):
    produto = _criar_produto(client, admin_token)
    _entrada(client, admin_token, produto["id"], 10)
    h = auth(client, admin_token)

    r = client.post(
        "/v1/estoque/reservar",
        headers=h,
        json={"produto_id": produto["id"], "quantidade": 4},
    )
    assert r.status_code == 200, r.text
    assert Decimal(r.json()["data"]["disponivel"]) == Decimal(6)
    assert _posicao(produto["id"]) == (Decimal(10), Decimal(4))  # saldo intacto

    excede = client.post(
        "/v1/estoque/reservar",
        headers=h,
        json={"produto_id": produto["id"], "quantidade": 7},
    )
    assert excede.status_code == 409
    assert _posicao(produto["id"]) == (Decimal(10), Decimal(4))

    libera = client.post(
        "/v1/estoque/liberar-reserva",
        headers=h,
        json={"produto_id": produto["id"], "quantidade": 4},
    )
    assert libera.status_code == 200, libera.text
    assert _posicao(produto["id"]) == (Decimal(10), Decimal(0))


def test_reserva_concorrente_nao_estoura_disponivel(client, admin_token):
    produto = _criar_produto(client, admin_token)
    _entrada(client, admin_token, produto["id"], 10)
    barreira = threading.Event()
    h = auth(client, admin_token)

    def reservar() -> int:
        barreira.wait()
        return client.post(
            "/v1/estoque/reservar",
            headers=h,
            json={"produto_id": produto["id"], "quantidade": 2},
        ).status_code

    with ThreadPoolExecutor(max_workers=8) as executor:
        futuros = [executor.submit(reservar) for _ in range(8)]
        barreira.set()
        status = [f.result(timeout=30) for f in futuros]

    assert status.count(200) == 5
    assert status.count(409) == 3
    assert _posicao(produto["id"]) == (Decimal(10), Decimal(10))


def _criar_pedido(client, admin_token, produto_id, quantidade=5):
    r = client.post(
        "/v1/estoque/pedido-compra",
        headers=auth(client, admin_token),
        json={"itens": [{"produto_id": produto_id, "quantidade": quantidade}]},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _item_id(pedido_id: int) -> int:
    db = SessionLocal()
    try:
        return (
            db.query(PedidoCompraItem)
            .filter(PedidoCompraItem.pedido_compra_id == pedido_id)
            .one()
            .id
        )
    finally:
        db.close()


def test_receber_pedido_soma_saldo_grava_kardex_e_fechado(client, admin_token):
    produto = _criar_produto(client, admin_token)
    pedido = _criar_pedido(client, admin_token, produto["id"], 5)
    antes_saldo, antes_reservado = _posicao(produto["id"])
    db = SessionLocal()
    try:
        movimentos = (
            db.query(MovimentoEstoque)
            .filter(MovimentoEstoque.produto_id == produto["id"])
            .count()
        )
    finally:
        db.close()

    r = client.post(
        f"/v1/estoque/pedido-compra/{pedido['pedido_id']}/receber",
        headers=auth(client, admin_token),
        json={"itens": [{"item_id": _item_id(pedido["pedido_id"]), "quantidade": 5}]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "recebido"
    assert _posicao(produto["id"]) == (
        antes_saldo + Decimal(5),
        antes_reservado,
    )
    db = SessionLocal()
    try:
        mov = (
            db.query(MovimentoEstoque)
            .filter(MovimentoEstoque.produto_id == produto["id"])
            .order_by(MovimentoEstoque.id.desc())
            .first()
        )
        assert mov.origem == "pedido_compra"
        assert Decimal(mov.quantidade) == Decimal(5)
        pedido_db = db.get(PedidoCompra, pedido["pedido_id"])
        assert pedido_db.data_recebimento is not None
        agora = (
            db.query(MovimentoEstoque)
            .filter(MovimentoEstoque.produto_id == produto["id"])
            .count()
        )
        assert agora == movimentos + 1
    finally:
        db.close()


def test_recebimento_parcial_e_limite(client, admin_token):
    produto = _criar_produto(client, admin_token)
    pedido = _criar_pedido(client, admin_token, produto["id"], 5)
    item_id = _item_id(pedido["pedido_id"])
    h = auth(client, admin_token)

    parcial = client.post(
        f"/v1/estoque/pedido-compra/{pedido['pedido_id']}/receber",
        headers=h,
        json={"itens": [{"item_id": item_id, "quantidade": 2}]},
    )
    assert parcial.status_code == 200, parcial.text
    assert parcial.json()["data"]["status"] == "aberto"
    assert _posicao(produto["id"])[0] == Decimal(2)

    excede = client.post(
        f"/v1/estoque/pedido-compra/{pedido['pedido_id']}/receber",
        headers=h,
        json={"itens": [{"item_id": item_id, "quantidade": 4}]},
    )
    assert excede.status_code == 409
    assert _posicao(produto["id"])[0] == Decimal(2)

    restante = client.post(
        f"/v1/estoque/pedido-compra/{pedido['pedido_id']}/receber",
        headers=h,
        json={"itens": [{"item_id": item_id, "quantidade": 3}]},
    )
    assert restante.status_code == 200, restante.text
    assert restante.json()["data"]["status"] == "recebido"
    assert _posicao(produto["id"])[0] == Decimal(5)

    repetido = client.post(
        f"/v1/estoque/pedido-compra/{pedido['pedido_id']}/receber",
        headers=h,
        json={"itens": [{"item_id": item_id, "quantidade": 5}]},
    )
    assert repetido.status_code == 409


def test_pedido_de_outra_filial_nao_pode_ser_recebido(client, admin_token):
    from app.models.core import Empresa, Filial

    db = SessionLocal()
    try:
        empresa = db.query(Empresa).order_by(Empresa.id).first()
        filial = Filial(empresa_id=empresa.id, nome=f"Outra {_u()}")
        db.add(filial)
        db.commit()
        outra_id = filial.id
    finally:
        db.close()

    produto = _criar_produto(client, admin_token)
    pedido = _criar_pedido(client, admin_token, produto["id"], 1)
    db = SessionLocal()
    try:
        pedido_db = db.get(PedidoCompra, pedido["pedido_id"])
        pedido_db.filial_id = outra_id
        db.commit()
    finally:
        db.close()

    r = client.post(
        f"/v1/estoque/pedido-compra/{pedido['pedido_id']}/receber",
        headers=auth(client, admin_token),
        json={"itens": [{"item_id": _item_id(pedido["pedido_id"]), "quantidade": 1}]},
    )
    assert r.status_code == 404


def _u() -> str:
    import uuid

    return uuid.uuid4().hex[:8]
