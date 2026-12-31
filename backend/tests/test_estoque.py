"""Módulo Estoque (PRD v2.0 §1.3/§1.4) — consulta de saldos, movimentação manual, kardex e reposição."""

import uuid
from decimal import Decimal

from app.models.enums import NivelAcesso
from tests.conftest import auth


def _u() -> str:
    return uuid.uuid4().hex[:8]


def _criar_categoria(client, admin_token, nome=None):
    resp = client.post(
        "/v1/categorias",
        headers=auth(client, admin_token),
        json={"nome": nome or f"Categoria {_u()}"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def _criar_produto(client, admin_token, **extra):
    payload = {
        "codigo": f"EST{uuid.uuid4().hex[:8].upper()}",
        "nome": "Papel Couché 90g",
        "tipo": "produto",
        "unidade": "resma",
        "preco_custo": 12.5,
        "preco_venda": 25.9,
        "estoque_minimo": 5,
    }
    payload.update(extra)
    resp = client.post("/v1/produtos", headers=auth(client, admin_token), json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def _movimentar(client, admin_token, produto_id, tipo, quantidade, **extra):
    payload = {"produto_id": produto_id, "tipo": tipo, "quantidade": quantidade}
    payload.update(extra)
    return client.post(
        "/v1/estoque/movimentar", headers=auth(client, admin_token), json=payload
    )


def test_consulta_estoque_saldo_zero(client, admin_token):
    produto = _criar_produto(client, admin_token)
    resp = client.get("/v1/estoque", headers=auth(client, admin_token))
    assert resp.status_code == 200, resp.text
    linha = next(i for i in resp.json()["data"] if i["produto_id"] == produto["id"])
    assert Decimal(linha["saldo"]) == Decimal(0)
    assert linha["status"] == "critico"  # 0 < mínimo 5
    assert Decimal(linha["valor_estoque"]) == Decimal("0.00")
    assert "categoria_nome" in linha


def test_resumo_estoque(client, admin_token):
    _criar_produto(client, admin_token)
    resp = client.get("/v1/estoque/resumo", headers=auth(client, admin_token))
    assert resp.status_code == 200, resp.text
    dados = resp.json()["data"]
    assert dados["total_itens"] >= 1
    assert dados["abaixo_minimo"] >= 1
    assert Decimal(dados["valor_total"]) >= Decimal("0.00")


def test_movimentacao_entrada_atualiza_saldo_e_kardex(client, admin_token):
    produto = _criar_produto(client, admin_token)
    resp = _movimentar(
        client, admin_token, produto["id"], "entrada", 10, motivo="Entrada NF-e"
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert Decimal(data["saldo"]) == Decimal(10)
    assert data["movimento"]["tipo"] == "entrada"
    assert data["movimento"]["origem"] == "ajuste_manual"
    assert Decimal(data["movimento"]["quantidade"]) == Decimal(10)
    assert Decimal(data["movimento"]["saldo_anterior"]) == Decimal(0)
    assert Decimal(data["movimento"]["saldo_posterior"]) == Decimal(10)

    kardex = client.get(
        f"/v1/estoque/{produto['id']}/kardex", headers=auth(client, admin_token)
    )
    assert kardex.status_code == 200, kardex.text
    assert kardex.json()["meta"]["total"] == 1
    mov = kardex.json()["data"][0]
    assert mov["tipo"] == "entrada"


def test_movimentacao_saida_e_estoque_insuficiente(client, admin_token):
    produto = _criar_produto(client, admin_token)
    _movimentar(client, admin_token, produto["id"], "entrada", 10)
    resp = _movimentar(client, admin_token, produto["id"], "saida", 4)
    assert resp.status_code == 200, resp.text
    assert Decimal(resp.json()["data"]["saldo"]) == Decimal(6)

    resp = _movimentar(client, admin_token, produto["id"], "saida", 99)
    assert resp.status_code == 409
    assert "insuficiente" in resp.json()["detail"].lower()


def test_movimentacao_ajuste_iguala_saldo(client, admin_token):
    produto = _criar_produto(client, admin_token)
    _movimentar(client, admin_token, produto["id"], "entrada", 25)
    resp = _movimentar(
        client, admin_token, produto["id"], "ajuste", 2, motivo="Balanço Gaveta 04"
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert Decimal(data["saldo"]) == Decimal(2)
    assert Decimal(data["movimento"]["quantidade"]) == Decimal(-23)
    assert Decimal(data["movimento"]["saldo_posterior"]) == Decimal(2)


def test_movimentacao_servico_nao_tem_estoque(client, admin_token):
    servico = _criar_produto(
        client,
        admin_token,
        tipo="servico",
        controla_estoque=False,
        codigo=f"SERV_{_u()}",
        preco_custo=0,
    )
    resp = _movimentar(client, admin_token, servico["id"], "entrada", 5)
    assert resp.status_code == 400
    assert "estoque" in resp.json()["detail"].lower()


def test_filtro_abaixo_do_minimo(client, admin_token):
    abaixo = _criar_produto(client, admin_token)  # saldo 0, mínimo 5
    _criar_produto(client, admin_token, estoque_minimo=0)  # nunca abaixo
    cliente = _criar_produto(client, admin_token)
    _movimentar(
        client,
        admin_token,
        cliente["id"],
        "entrada",
        50,
    )

    resp = client.get(
        "/v1/estoque", params={"abaixo_minimo": True}, headers=auth(client, admin_token)
    )
    assert resp.status_code == 200, resp.text
    ids = [i["produto_id"] for i in resp.json()["data"]]
    assert abaixo["id"] in ids
    assert cliente["id"] not in ids


def test_reposicao_lista_criticos_e_sugere_lote(client, admin_token):
    produto = _criar_produto(client, admin_token)
    _movimentar(client, admin_token, produto["id"], "entrada", 2)  # mínimo 5
    resp = client.get("/v1/estoque/reposicao", headers=auth(client, admin_token))
    assert resp.status_code == 200, resp.text
    linha = next(i for i in resp.json()["data"] if i["produto_id"] == produto["id"])
    assert Decimal(linha["saldo"]) == Decimal(2)
    assert Decimal(linha["estoque_minimo"]) == Decimal(5)
    assert linha["status"] == "critico"
    # sem consumo nos últimos 30d → giro 0, sem autonomia, sugere só até o mínimo
    assert Decimal(linha["giro_diario"]) == Decimal(0)
    assert linha["autonomia_dias"] is None
    assert Decimal(linha["sugestao"]) >= Decimal(3)


def test_reposicao_apos_consumo_calcula_giro(client, admin_token):
    produto = _criar_produto(client, admin_token, estoque_minimo=200)
    _movimentar(client, admin_token, produto["id"], "entrada", 100)
    for _ in range(5):
        _movimentar(client, admin_token, produto["id"], "saida", 3)

    resp = client.get("/v1/estoque/reposicao", headers=auth(client, admin_token))
    assert resp.status_code == 200, resp.text
    linha = next(i for i in resp.json()["data"] if i["produto_id"] == produto["id"])
    # 15 unidades consumidas em 30 dias
    assert Decimal(linha["giro_diario"]) == Decimal("0.5")
    assert Decimal(linha["autonomia_dias"]) == Decimal(170)
    assert Decimal(linha["sugestao"]) > Decimal(0)


def _criar_fornecedor(client, admin_token):
    resp = client.post(
        "/v1/fornecedores",
        headers=auth(client, admin_token),
        json={
            "nome_razao": f"Fornecedor Reposição {_u()}",
            "tipo_pessoa": "pj",
            "cpf_cnpj": _u()[:11],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["id"]


def test_filtro_status_granular(client, admin_token):
    """Critico / atencao / normal usam as mesmas regras do status da linha."""
    h = auth(client, admin_token)
    critico = _criar_produto(client, admin_token)  # saldo 0, mínimo 5
    atencao = _criar_produto(client, admin_token)  # saldo 6, mínimo 5 → < 7,5
    _movimentar(client, admin_token, atencao["id"], "entrada", 6)
    normal = _criar_produto(client, admin_token)  # saldo 10, mínimo 5
    _movimentar(client, admin_token, normal["id"], "entrada", 10)

    def ids(status):
        resp = client.get(
            "/v1/estoque", params={"status": status, "q": "Papel Couché"}, headers=h
        )
        assert resp.status_code == 200, resp.text
        return {i["produto_id"] for i in resp.json()["data"]}

    assert critico["id"] in ids("critico")
    assert atencao["id"] not in ids("critico")
    assert atencao["id"] in ids("atencao")
    assert normal["id"] not in ids("atencao")
    assert normal["id"] in ids("normal")
    assert critico["id"] not in ids("normal")

    # Combina com categoria e busca sem quebrar a paginação.
    resp = client.get(
        "/v1/estoque", params={"status": "critico", "q": _u()[:4]}, headers=h
    )
    assert resp.status_code == 200, resp.text


def test_resumo_quebra_severidade_e_disponivel(client, admin_token):
    """O resumo expõe contagem por severidade e saldo disponível agregado."""
    produto = _criar_produto(client, admin_token)
    _movimentar(client, admin_token, produto["id"], "entrada", 10)
    resp = client.get("/v1/estoque/resumo", headers=auth(client, admin_token))
    assert resp.status_code == 200, resp.text
    dados = resp.json()["data"]
    for chave in ("abaixo_minimo", "atencao", "normal", "disponivel_total"):
        assert chave in dados
    assert dados["normal"] >= 1


def test_filiais_para_transferencia(client, admin_token):
    """O seletor lista filiais ativas, menos a origem, com nome legível."""
    from app.db import SessionLocal
    from app.models.core import Empresa, Filial

    db = SessionLocal()
    try:
        empresa = db.query(Empresa).order_by(Empresa.id).first()
        destino = Filial(empresa_id=empresa.id, nome=f"Filial Destino {_u()}")
        db.add(destino)
        db.commit()
        destino_id = destino.id
        nome = destino.nome
    finally:
        db.close()

    resp = client.get("/v1/estoque/filiais", headers=auth(client, admin_token))
    assert resp.status_code == 200, resp.text
    opcoes = resp.json()["data"]
    assert destino_id in [f["id"] for f in opcoes]
    assert any(f["id"] == destino_id and f["nome"] == nome for f in opcoes)
    assert 1 not in [f["id"] for f in opcoes]  # origem não é opção


def test_pedido_compra_via_reposicao(client, admin_token):
    """Gera rascunho de pedido sem movimentar estoque."""
    from app.db import SessionLocal
    from app.models.cadastros import MovimentoEstoque
    from app.models.movimento import PedidoCompra, PedidoCompraItem

    h = auth(client, admin_token)
    produto = _criar_produto(client, admin_token)
    fornecedor_id = _criar_fornecedor(client, admin_token)
    db = SessionLocal()
    try:
        antes = db.query(MovimentoEstoque).count()
    finally:
        db.close()

    resp = client.post(
        "/v1/estoque/pedido-compra",
        headers=h,
        json={
            "itens": [{"produto_id": produto["id"], "quantidade": 5}],
            "fornecedor_id": fornecedor_id,
            "observacoes": "Reposição automática",
        },
    )
    assert resp.status_code == 201, resp.text
    dados = resp.json()["data"]
    assert dados["itens"] == 1
    assert Decimal(dados["valor_total"]) == Decimal("62.50")  # 5 × 12,50

    db = SessionLocal()
    try:
        pedido = db.get(PedidoCompra, dados["pedido_id"])
        assert pedido.fornecedor_id == fornecedor_id
        assert pedido.status == "aberto"
        item = (
            db.query(PedidoCompraItem)
            .filter(PedidoCompraItem.pedido_compra_id == pedido.id)
            .one()
        )
        assert item.produto_id == produto["id"]
        assert Decimal(item.quantidade) == Decimal(5)
        assert db.query(MovimentoEstoque).count() == antes  # pedido NÃO baixa estoque
    finally:
        db.close()


def test_pedido_compra_reposicao_valida_itens(client, admin_token):
    h = auth(client, admin_token)
    resp = client.post("/v1/estoque/pedido-compra", headers=h, json={"itens": []})
    assert resp.status_code == 422  # min_length=1
    resp = client.post(
        "/v1/estoque/pedido-compra",
        headers=h,
        json={"itens": [{"produto_id": 999999999, "quantidade": 1}]},
    )
    assert resp.status_code == 404


def test_transferencia_exposta_nomes(client, admin_token):
    """A listagem devolve nomes resolvidos, não só IDs crus."""
    from app.db import SessionLocal
    from app.models.core import Empresa, Filial

    db = SessionLocal()
    try:
        empresa = db.query(Empresa).order_by(Empresa.id).first()
        destino = Filial(empresa_id=empresa.id, nome=f"Filial Nomes {_u()}")
        db.add(destino)
        db.commit()
        destino_id, nome = destino.id, destino.nome
    finally:
        db.close()

    produto = _criar_produto(client, admin_token)
    _movimentar(client, admin_token, produto["id"], "entrada", 10)
    resp = client.post(
        "/v1/estoque/transferencias",
        headers=auth(client, admin_token),
        json={
            "filial_destino_id": destino_id,
            "produto_id": produto["id"],
            "quantidade": 2,
        },
    )
    assert resp.status_code == 201, resp.text
    doc = resp.json()["data"]
    assert doc["produto_nome"] == produto["nome"]
    assert doc["filial_destino_nome"] == nome
    assert doc["filial_origem_nome"]


def test_completude_aponta_campos_essenciais(client, admin_token):
    """Completude leve (P1): categoria + custo + preço, sem EAV nem regras."""
    h = auth(client, admin_token)
    cat = _criar_categoria(client, admin_token)
    sem_dados = _criar_produto(client, admin_token, preco_custo=0)
    completo = _criar_produto(client, admin_token, categoria_id=cat["id"])

    r = client.get("/v1/estoque/completude", headers=h)
    assert r.status_code == 200, r.text
    linhas = {i["produto_id"]: i for i in r.json()["data"]}
    assert "preco_custo" in linhas[sem_dados["id"]]["faltando"]
    assert completo["id"] not in linhas


def test_estoque_requer_operador(client, admin_token):
    login, senha = f"cx{uuid.uuid4().hex[:8]}", "senha123"
    resp = client.post(
        "/v1/usuarios",
        headers=auth(client, admin_token),
        json={
            "nome": "Caixa Estoque",
            "login": login,
            "senha": senha,
            "nivel_acesso": NivelAcesso.CAIXA.value,
        },
    )
    assert resp.status_code == 200, resp.text
    token = client.post("/v1/auth/login", json={"login": login, "senha": senha}).json()[
        "data"
    ]["token"]

    resp = client.get("/v1/estoque", headers=auth(client, token))
    assert resp.status_code == 403
    resp = client.post(
        "/v1/estoque/movimentar",
        headers=auth(client, token),
        json={"produto_id": 1, "tipo": "entrada", "quantidade": 1},
    )
    assert resp.status_code == 403
