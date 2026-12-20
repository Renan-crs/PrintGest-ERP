"""Escopo multi-tenant dos cadastros (banco Neon compartilhado).

Regras cobertas aqui:

* o **gestor/matriz** (`usuario.filial_id` NULO) vê todas as filiais do SEU
  inquilino — e NUNCA as de outra empresa (antes o `filial_id is None`
  dispensava o filtro e vazava dado entre inquilinos);
* usuário de filial vê **só** a própria filial;
* cliente de outro inquilino não é listado,_detailado nem alterado;
* a escrita pela matriz grava na filial MATRIZ do próprio inquilino (registro
  com filial NULL não pertence a ninguém e sumiria das listas);
* o gate de "cliente bloqueado" da O.S. vale para o gestor da matriz (o
  `filial_id == None` em SQL nunca casava e o bloqueio era ignorado).
"""

import itertools

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.core.security import hash_password
from app.models.cadastros import Cliente
from app.models.core import Empresa, Filial, Usuario, UsuarioSessao
from app.models.enums import NivelAcesso

SENHA = "senha-teste-escopo"
_contador = itertools.count(1)


def _cnpj_unico() -> str:
    """CNPJ de 14 dígitos, único por teste (o banco de teste é de sessão)."""
    return f"{next(_contador):08d}000100"


def _empresa(db, cnpj, razao, filiais):
    """Cria empresa + filiais; devolve (empresa_id, [ids das filiais])."""
    empresa = Empresa(razao_social=razao, cnpj=cnpj, nome_fantasia=razao)
    db.add(empresa)
    db.flush()
    ids = []
    for nome, papel in filiais:
        filial = Filial(empresa_id=empresa.id, nome=nome, papel=papel)
        db.add(filial)
        db.flush()
        ids.append(filial.id)
    db.commit()
    return empresa.id, ids


def _usuario(db, login, filial_id, nivel=NivelAcesso.ADMIN):
    usuario = Usuario(
        nome=login,
        login=login,
        senha_hash=hash_password(SENHA),
        filial_id=filial_id,
        nivel_acesso=nivel,
    )
    db.add(usuario)
    db.commit()
    return usuario.id


def _cliente(db, nome, filial_id, bloqueado=False):
    cliente = Cliente(nome_razao=nome, filial_id=filial_id, bloqueio_pedidos=bloqueado)
    db.add(cliente)
    db.commit()
    return cliente.id


def _login(client, login):
    resp = client.post("/v1/auth/login", json={"login": login, "senha": SENHA})
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _limpar(db, empresas, filiais, usuarios) -> None:
    """Remove os dados dos inquilinos do teste (filha→pai), respeitando as FKs."""
    import sqlalchemy as sa

    def _lista(ids):
        return ", ".join(str(i) for i in ids) or "0"

    fil = _lista(filiais)
    usr = _lista(usuarios)
    os_ids = f"(SELECT id FROM ordem_servico WHERE filial_id IN ({fil}))"
    item_ids = (
        f"(SELECT i.id FROM ordem_servico_item i WHERE i.ordem_servico_id IN {os_ids})"
    )
    del_usuario = (
        f"DELETE FROM usuario_sessao WHERE usuario_id IN (SELECT id FROM usuario "
        f"WHERE filial_id IN ({fil}) OR id IN ({usr}))"
    )
    del_aprovacao = (
        f"DELETE FROM arte_aprovacao WHERE versao_id IN (SELECT id FROM arte_versao "
        f"WHERE os_id IN {os_ids})"
    )
    for sql in (
        del_usuario,
        f"DELETE FROM os_item_consumo WHERE ordem_servico_item_id IN {item_ids}",
        f"DELETE FROM os_item_cotacao WHERE item_id IN {item_ids}",
        f"DELETE FROM os_terceirizado WHERE item_id IN {item_ids}",
        f"DELETE FROM os_terceirizado WHERE os_id IN {os_ids}",
        del_aprovacao,
        f"DELETE FROM arte_versao WHERE os_id IN {os_ids}",
        f"DELETE FROM link_publico WHERE os_id IN {os_ids}",
        f"DELETE FROM ordem_servico_item WHERE ordem_servico_id IN {os_ids}",
        f"DELETE FROM ordem_servico WHERE filial_id IN ({fil})",
        # Vendas/caixa (fila → pai): o item da venda referencia o produto.
        (
            f"DELETE FROM movimento_caixa WHERE caixa_id IN "
            f"(SELECT id FROM caixa WHERE filial_id IN ({fil}))"
        ),
        f"DELETE FROM conta_receber WHERE filial_id IN ({fil})",
        f"DELETE FROM conta_pagar WHERE filial_id IN ({fil})",
        f"DELETE FROM venda_balcao WHERE filial_id IN ({fil})",
        f"DELETE FROM caixa WHERE filial_id IN ({fil})",
        f"DELETE FROM evento_sync WHERE filial_id IN ({fil})",
        f"DELETE FROM cliente WHERE filial_id IN ({fil})",
        (
            f"DELETE FROM transferencia_estoque WHERE filial_origem_id IN ({fil}) "
            f"OR filial_destino_id IN ({fil})"
        ),
        f"DELETE FROM movimento_estoque WHERE filial_id IN ({fil})",
        f"DELETE FROM produto_estoque WHERE filial_id IN ({fil})",
        f"DELETE FROM produto WHERE filial_id IN ({fil})",
        # Cartões (RN2 cria cartão ao criar OS): filhos antes do pai/usuário.
        f"DELETE FROM cartao_membro WHERE cartao_id IN (SELECT id FROM cartao WHERE filial_id IN ({fil}))",
        f"DELETE FROM cartao_atividade WHERE cartao_id IN (SELECT id FROM cartao WHERE filial_id IN ({fil}))",
        f"DELETE FROM cartao_etiqueta WHERE cartao_id IN (SELECT id FROM cartao WHERE filial_id IN ({fil}))",
        f"DELETE FROM cartao_checklist_item WHERE checklist_id IN (SELECT id FROM cartao_checklist WHERE cartao_id IN (SELECT id FROM cartao WHERE filial_id IN ({fil})))",
        f"DELETE FROM cartao_checklist WHERE cartao_id IN (SELECT id FROM cartao WHERE filial_id IN ({fil}))",
        f"DELETE FROM cartao_comentario WHERE cartao_id IN (SELECT id FROM cartao WHERE filial_id IN ({fil}))",
        f"DELETE FROM cartao WHERE filial_id IN ({fil})",
        # RN2 semeia quadro/listas ao criar a OS — apagar antes da filial.
        f"DELETE FROM quadro WHERE filial_id IN ({fil})",
        f"DELETE FROM usuario WHERE filial_id IN ({fil}) OR id IN ({usr})",
        f"DELETE FROM filial WHERE id IN ({fil})",
        f"DELETE FROM empresa WHERE id IN ({_lista(empresas)})",
    ):
        db.execute(sa.text(sql))
    db.commit()


@pytest.fixture()
def cenario(client, monkeypatch):
    """Dois inquilinos no mesmo banco + usuários/clientes de cada um.

    * Inquilino A: matriz + filial 2.
    * Inquilino B: só a matriz.
    * `gestor.*`: usuário da matriz (`filial_id` NULO) — enxerga o inquilino
      inteiro, mas NADA do outro.
    """
    from app.db import SessionLocal

    db = SessionLocal()
    empresas, filiais, usuarios, clientes = [], [], [], []
    try:
        empresa_a, filiais_a = _empresa(
            db,
            _cnpj_unico(),
            "Gráfica Kurosaki",
            [("Matriz", "MATRIZ"), ("Filial 2", "FILIAL")],
        )
        empresa_b, filiais_b = _empresa(
            db, _cnpj_unico(), "Gráfica 32667694000101", [("Matriz", None)]
        )
        empresas += [empresa_a, empresa_b]
        filiais += filiais_a + filiais_b

        ids = {
            "cnpj_a": db.get(Empresa, empresa_a).cnpj,
            "cnpj_b": db.get(Empresa, empresa_b).cnpj,
            "a_matriz": filiais_a[0],
            "a_filial": filiais_a[1],
            "b_matriz": filiais_b[0],
        }
        ids["gestor_a"] = _usuario(db, "gestor.a", None)
        ids["user_a_matriz"] = _usuario(db, "user.a.matriz", ids["a_matriz"])
        ids["user_a_filial"] = _usuario(db, "user.a.filial", ids["a_filial"])
        ids["gestor_b"] = _usuario(db, "gestor.b", None)
        usuarios += [
            ids["gestor_a"],
            ids["user_a_matriz"],
            ids["user_a_filial"],
            ids["gestor_b"],
        ]

        ids["cliente_a_matriz"] = _cliente(db, "Cliente A Matriz", ids["a_matriz"])
        ids["cliente_a_filial"] = _cliente(db, "Cliente A Filial", ids["a_filial"])
        ids["cliente_b"] = _cliente(db, "Cliente B Matriz", ids["b_matriz"])
        clientes += [
            ids["cliente_a_matriz"],
            ids["cliente_a_filial"],
            ids["cliente_b"],
        ]
        db.commit()
        yield ids
    finally:
        # Limpeza em cascata (SQL cru): a O.S. criada pelos testes tem itens,
        # arte e consumos apontando para ela — apagar a filial direto violaria
        # a FK e deixaria lixo para os testes seguintes (inclusive o login do
        # gestor, que ficaria ambíguo).
        try:
            _limpar(db, empresas, filiais, usuarios)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


def _listar_clientes(client, token):
    resp = client.get("/v1/clientes", headers=_auth(token))
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_matriz_ve_todas_as_filiais_do_proprio_inquilino(client, cenario, monkeypatch):
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "gestor.a")

    nomes = {c["nome_razao"] for c in _listar_clientes(client, token)}
    assert "Cliente A Matriz" in nomes
    assert "Cliente A Filial" in nomes


def test_matriz_nao_ve_clientes_de_outro_inquilino(client, cenario, monkeypatch):
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "gestor.a")

    ids = {c["id"] for c in _listar_clientes(client, token)}
    assert cenario["cliente_b"] not in ids
    assert "Cliente B Matriz" not in {
        c["nome_razao"] for c in _listar_clientes(client, token)
    }


def test_matriz_nao_detalha_nem_altera_cliente_de_outro_inquilino(
    client, cenario, monkeypatch
):
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "gestor.a")

    resp = client.get(f"/v1/clientes/{cenario['cliente_b']}", headers=_auth(token))
    assert resp.status_code == 404, resp.text

    resp = client.put(
        f"/v1/clientes/{cenario['cliente_b']}",
        headers=_auth(token),
        json={"nome_razao": "Invadido"},
    )
    assert resp.status_code == 404, resp.text


def test_usuario_de_filial_ve_somente_a_propria_filial(client, cenario, monkeypatch):
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "user.a.filial")

    nomes = {c["nome_razao"] for c in _listar_clientes(client, token)}
    assert nomes == {"Cliente A Filial"}


def test_usuario_da_matriz_ve_somente_a_propria_filial(client, cenario, monkeypatch):
    """O admin da MATRIZ (filial preenchida) enxerga os dados da matriz."""
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "user.a.matriz")

    nomes = {c["nome_razao"] for c in _listar_clientes(client, token)}
    assert nomes == {"Cliente A Matriz"}


def test_matriz_cria_cliente_na_matriz_do_proprio_inquilino(
    client, cenario, monkeypatch
):
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "gestor.a")

    resp = client.post(
        "/v1/clientes",
        headers=_auth(token),
        json={"nome_razao": "Novo pela matriz"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["filial_id"] == cenario["a_matriz"]


def test_matriz_cria_cliente_na_matriz_apos_reparenting_do_cadastro(
    client, cenario, monkeypatch
):
    """O cliente criado pela matriz nasce na MATRIZ — nunca na filial 1 de outra."""
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_b"])
    token = _login(client, "gestor.b")

    resp = client.post(
        "/v1/clientes",
        headers=_auth(token),
        json={"nome_razao": "Cliente da outra grafica"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["filial_id"] == cenario["b_matriz"]


def test_cliente_bloqueado_bloqueia_os_da_matriz(client, cenario, monkeypatch):
    """O gate de bloqueio precisa valer também para o gestor (`filial_id` NULO).

    Antes, `Cliente.filial_id == None` nunca casava em SQL e o bloqueio era
    ignorado silenciosamente.
    """
    from app.db import SessionLocal
    from app.services.os_service import _exigir_cliente_liberado

    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    db = SessionLocal()
    try:
        bloqueado = _cliente(
            db, "Cliente bloqueado", cenario["a_filial"], bloqueado=True
        )
        with pytest.raises(HTTPException) as exc:
            _exigir_cliente_liberado(db, filial_id=None, cliente_id=bloqueado)
        assert exc.value.status_code == 409
        assert "Consultar financeiro" in exc.value.detail

        # Cliente de outro inquilino NÃO bloqueia o gestor deste.
        _exigir_cliente_liberado(db, filial_id=None, cliente_id=cenario["cliente_b"])
    finally:
        db.close()


def _criar_os(client, token, cliente_id):
    resp = client.post(
        "/v1/os",
        headers=_auth(token),
        json={
            "tipo": "os",
            "cliente_id": cliente_id,
            "itens": [
                {
                    "produto_id": None,
                    "descricao_avulsa": "Corte A4",
                    "quantidade": 10,
                    "valor_unitario": 5.0,
                }
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_matriz_enxerga_os_do_tenant_inteiro_e_nao_do_outro(
    client, cenario, monkeypatch
):
    """O.S. é o módulo mais exposto ao `filial_id == NULL` (filtros por filial).

    O gestor da matriz de A enxerga a O.S. das DUAS filiais de A e nenhuma da
    empresa B.
    """
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token_matriz = _login(client, "user.a.matriz")
    token_filial = _login(client, "user.a.filial")

    os_matriz = _criar_os(client, token_matriz, cenario["cliente_a_matriz"])
    os_filial = _criar_os(client, token_filial, cenario["cliente_a_filial"])

    # Gestor da matriz: vê as duas O.S. do próprio tenant.
    token_gestor = _login(client, "gestor.a")
    ids_gestor = {
        o["id"]
        for o in client.get("/v1/os", headers=_auth(token_gestor)).json()["data"]
    }
    assert os_matriz["id"] in ids_gestor
    assert os_filial["id"] in ids_gestor

    # Usuário de filial: só a própria.
    ids_filial = {
        o["id"]
        for o in client.get("/v1/os", headers=_auth(token_filial)).json()["data"]
    }
    assert os_filial["id"] in ids_filial
    assert os_matriz["id"] not in ids_filial

    # Gestor da OUTRA empresa: não vê nenhuma das duas.
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_b"])
    token_b = _login(client, "gestor.b")
    ids_b = {
        o["id"] for o in client.get("/v1/os", headers=_auth(token_b)).json()["data"]
    }
    assert os_matriz["id"] not in ids_b
    assert os_filial["id"] not in ids_b


def test_matriz_enxerga_o_dashboard_do_proprio_tenant(client, cenario, monkeypatch):
    """O painel da matriz agrega as filiais do SEU tenant — e só elas."""
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token_matriz = _login(client, "user.a.matriz")
    _criar_os(client, token_matriz, cenario["cliente_a_matriz"])

    token_gestor = _login(client, "gestor.a")
    resp = client.get("/v1/dashboard/resumo", headers=_auth(token_gestor))
    assert resp.status_code == 200, resp.text
    resumo = resp.json()["data"]
    # A O.S. da matriz do tenant A entra no painel do gestor de A.
    assert resumo["projetos_em_producao"] is not None

    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_b"])
    token_b = _login(client, "gestor.b")
    resp = client.get("/v1/dashboard/resumo", headers=_auth(token_b))
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["projetos_em_producao"] in (0, None)


def test_matriz_nao_lista_filiais_de_outro_inquilino(client, cenario, monkeypatch):
    """A gestão de filiais do gestor mostra só as filiais do SEU inquilino."""
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "gestor.a")

    resp = client.get("/v1/plataforma/filiais", headers=_auth(token))
    assert resp.status_code == 200, resp.text
    ids = {f["id"] for f in resp.json()["data"]}
    assert cenario["a_matriz"] in ids
    assert cenario["a_filial"] in ids
    assert cenario["b_matriz"] not in ids


def test_seletor_de_transferencia_so_lista_filiais_do_tenant(
    client, cenario, monkeypatch
):
    """O seletor de destino da transferência nunca oferece filial alheia."""
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "user.a.matriz")

    resp = client.get("/v1/estoque/filiais", headers=_auth(token))
    assert resp.status_code == 200, resp.text
    ids = {f["id"] for f in resp.json()["data"]}
    assert cenario["a_filial"] in ids
    assert cenario["b_matriz"] not in ids


def test_transferencia_para_filial_de_outro_inquilino_e_recusada(
    client, cenario, monkeypatch
):
    """Transferir estoque para a filial de OUTRA empresa é vazamento de dado."""
    from app.db import SessionLocal
    from app.models.cadastros import Produto

    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "user.a.matriz")

    db = SessionLocal()
    try:
        produto = Produto(
            codigo="PROD-TRANSF",
            nome="Produto transferência",
            filial_id=cenario["a_matriz"],
            tipo="produto",
        )
        db.add(produto)
        db.commit()
        produto_id = produto.id
    finally:
        db.close()

    resp = client.post(
        "/v1/estoque/transferencias",
        headers=_auth(token),
        json={
            "filial_destino_id": cenario["b_matriz"],
            "produto_id": produto_id,
            "quantidade": 1,
        },
    )
    assert resp.status_code == 403, resp.text


def test_escrita_sem_matriz_do_inquilino_e_recusada(client, monkeypatch):
    """Inquilino configurado SEM matriz: a escrita é recusada (409).

    Antes, o fallback "primeira filial do banco" gravava o cadastro na filial
    de OUTRA empresa do Neon compartilhado.
    """
    from app.db import SessionLocal

    db = SessionLocal()
    cnpj = _cnpj_unico()
    empresa = Empresa(razao_social="Empresa sem matriz", cnpj=cnpj)
    db.add(empresa)
    db.flush()
    empresa_id = empresa.id
    gestor = _usuario(db, "gestor.sem.matriz", None)
    db.commit()
    try:
        monkeypatch.setattr(settings, "empresa_cnpj", cnpj)
        token = _login(client, "gestor.sem.matriz")

        resp = client.post(
            "/v1/clientes",
            headers=_auth(token),
            json={"nome_razao": "Cliente sem matriz"},
        )
        assert resp.status_code == 409, resp.text
    finally:
        db.query(UsuarioSessao).filter(UsuarioSessao.usuario_id == gestor).delete(
            synchronize_session=False
        )
        db.query(Usuario).filter(Usuario.id == gestor).delete(synchronize_session=False)
        db.query(Empresa).filter(Empresa.id == empresa_id).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()


def test_gestor_movimenta_estoque_na_matriz_sem_divergencia(
    client, cenario, monkeypatch
):
    """O gestor movimenta o estoque da MATRIZ do seu inquilino (sem duplicar).

    Antes, a leitura usava o escopo amplo (todas as filiais) e a escrita a
    matriz: o saldo lido era de uma filial e o alterado de outra — na 2ª
    movimentação o `.one()` casava duas linhas (500) e o kardex divergia do
    saldo.
    """
    from decimal import Decimal

    from app.db import SessionLocal
    from app.models.cadastros import MovimentoEstoque, Produto, ProdutoEstoque

    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "gestor.a")

    db = SessionLocal()
    try:
        produto = Produto(
            codigo="PROD-GESTOR",
            nome="Produto gestor",
            filial_id=cenario["a_matriz"],
            tipo="produto",
        )
        db.add(produto)
        db.commit()
        produto_id = produto.id
    finally:
        db.close()

    for _ in range(2):
        resp = client.post(
            "/v1/estoque/movimentar",
            headers=_auth(token),
            json={"produto_id": produto_id, "tipo": "entrada", "quantidade": 5},
        )
        assert resp.status_code == 200, resp.text

    db = SessionLocal()
    try:
        saldos = (
            db.query(ProdutoEstoque)
            .filter(ProdutoEstoque.produto_id == produto_id)
            .all()
        )
        assert len(saldos) == 1, "o estoque do gestor não pode ficar duplicado"
        assert saldos[0].filial_id == cenario["a_matriz"]
        assert Decimal(saldos[0].saldo) == Decimal(10)
        movimentos = (
            db.query(MovimentoEstoque)
            .filter(MovimentoEstoque.produto_id == produto_id)
            .all()
        )
        assert movimentos, "a movimentação não gravou kardex"
        assert all(m.filial_id == cenario["a_matriz"] for m in movimentos)
    finally:
        db.close()


def test_gestor_confirma_recebimento_da_transferencia(client, cenario, monkeypatch):
    """O gestor da matriz recebe/cancela transferência do SEU inquilino.

    Antes, a comparação crua (`destino != filial_id`, com `filial_id` NULO)
    recusava tudo com 403 — o gestor nunca conseguia concluir a transferência.
    """
    from app.db import SessionLocal
    from app.models.cadastros import Produto

    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "gestor.a")

    db = SessionLocal()
    try:
        produto = Produto(
            codigo="PROD-TRF",
            nome="Produto transferência",
            filial_id=cenario["a_matriz"],
            tipo="produto",
        )
        db.add(produto)
        db.commit()
        produto_id = produto.id
    finally:
        db.close()

    # Saldo na origem (matriz do tenant) para a transferência ter estoque.
    resp = client.post(
        "/v1/estoque/movimentar",
        headers=_auth(token),
        json={"produto_id": produto_id, "tipo": "entrada", "quantidade": 10},
    )
    assert resp.status_code == 200, resp.text

    resp = client.post(
        "/v1/estoque/transferencias",
        headers=_auth(token),
        json={
            "filial_destino_id": cenario["a_filial"],
            "produto_id": produto_id,
            "quantidade": 1,
        },
    )
    assert resp.status_code == 201, resp.text
    doc = resp.json()["data"]
    # A origem é a matriz do inquilino (o gestor opera nela).
    assert doc["filial_origem_id"] == cenario["a_matriz"]

    resp = client.post(
        f"/v1/estoque/transferencias/{doc['id']}/receber", headers=_auth(token)
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["estado"] == "recebida"

    # Listagem do gestor: a transferência aparece, com o nome da filial própria.
    resp = client.get("/v1/estoque/transferencias", headers=_auth(token))
    assert resp.status_code == 200, resp.text
    itens = resp.json()["data"]
    assert any(t["id"] == doc["id"] for t in itens)
    assert next(t for t in itens if t["id"] == doc["id"])["filial_destino_nome"]


def test_login_nao_atravessa_inquilino_sem_filiais(client, cenario, monkeypatch):
    """Tenant sem filiais: o login NÃO cai no usuário homônimo de outro tenant.

    O fallback global devolveria o usuário de filial de OUTRA empresa do banco
    compartilhado — o login passaria e o usuário veria os dados alheios.
    """
    from app.db import SessionLocal

    db = SessionLocal()
    cnpj = _cnpj_unico()
    empresa = Empresa(razao_social="Empresa sem filial", cnpj=cnpj)
    db.add(empresa)
    db.flush()
    empresa_id = empresa.id
    # Usuário homônimo NO INQUILINO B (o login global acharia este).
    homonimo = _usuario(db, "user.homonimo", cenario["b_matriz"])
    db.commit()
    try:
        monkeypatch.setattr(settings, "empresa_cnpj", cnpj)
        resp = client.post(
            "/v1/auth/login", json={"login": "user.homonimo", "senha": SENHA}
        )
        assert resp.status_code == 401, resp.text
    finally:
        db.query(UsuarioSessao).filter(UsuarioSessao.usuario_id == homonimo).delete(
            synchronize_session=False
        )
        db.query(Usuario).filter(Usuario.id == homonimo).delete(
            synchronize_session=False
        )
        db.query(Empresa).filter(Empresa.id == empresa_id).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()


def test_gestao_de_usuarios_vazia_quando_o_tenant_nao_tem_filiais(client, monkeypatch):
    """Inquilino sem filiais: a gestão de usuários devolve SÓ o próprio gestor.

    Sem o recorte, a listagem devolveria os usuários de todas as empresas do
    banco compartilhado (nomes, logins e e-mails). O gestor autenticado
    continua na lista (é o administrador desta instalação) — e nada mais.
    """
    from app.db import SessionLocal

    db = SessionLocal()
    cnpj = _cnpj_unico()
    empresa = Empresa(razao_social="Empresa sem filial", cnpj=cnpj)
    db.add(empresa)
    db.flush()
    empresa_id = empresa.id
    gestor = _usuario(db, "gestor.sem.filiais", None)
    db.commit()
    try:
        monkeypatch.setattr(settings, "empresa_cnpj", cnpj)
        token = _login(client, "gestor.sem.filiais")
        resp = client.get("/v1/usuarios", headers=_auth(token))
        assert resp.status_code == 200, resp.text
        logins = {u["login"] for u in resp.json()["data"]}
        assert logins == {"gestor.sem.filiais"}
    finally:
        db.query(UsuarioSessao).filter(UsuarioSessao.usuario_id == gestor).delete(
            synchronize_session=False
        )
        db.query(Usuario).filter(Usuario.id == gestor).delete(synchronize_session=False)
        db.query(Empresa).filter(Empresa.id == empresa_id).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()


def test_gestor_do_proprio_inquilino_aparece_na_gestao_de_usuarios(
    client, cenario, monkeypatch
):
    """Com MAIS DE UM gestor no banco, o gestor do seu inquilino aparece.

    O banco Neon é compartilhado: cada empresa tem o seu gestor (`filial_id`
    NULO). Contar os gestores do BANCO INTEIRO fazia o recorte nunca casar
    (2+ gestores) e o gestor do próprio inquilino SUMIR da gestão — virando
    404 no PUT/DELETE/desbloquear do próprio administrador.
    """
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "gestor.a")

    resp = client.get("/v1/usuarios", headers=_auth(token))
    assert resp.status_code == 200, resp.text
    logins = {u["login"] for u in resp.json()["data"]}
    # O próprio gestor + os usuários das filiais do seu inquilino.
    assert "gestor.a" in logins
    assert "user.a.matriz" in logins
    assert "user.a.filial" in logins
    # O gestor de OUTRO inquilino nunca entra.
    assert "gestor.b" not in logins


def test_estorno_de_venda_pelo_gestor_volta_para_a_filial_da_venda(
    client, cenario, monkeypatch
):
    """O estorno da venda credita o estoque na filial da VENDA.

    Antes, a baixa/estorno usava a filial EFETIVA do operador: o gestor
    cancelando uma venda de filial irmã devolvia o saldo para a MATRIZ
    (saldo fantasma) e a filial vendedora ficava sem o estoque devolvido
    (ou o cancelamento quebrava com "produto sem posição de estoque").
    """
    from decimal import Decimal

    from app.db import SessionLocal
    from app.models.cadastros import MovimentoEstoque, ProdutoEstoque

    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token_filial = _login(client, "user.a.filial")

    resp = client.post(
        "/v1/produtos",
        headers=_auth(token_filial),
        json={
            "codigo": "PROD-ESTORNO",
            "nome": "Produto do estorno",
            "tipo": "produto",
            "preco_venda": 20.0,
        },
    )
    assert resp.status_code == 200, resp.text
    produto = resp.json()["data"]
    assert produto["filial_id"] == cenario["a_filial"]

    resp = client.post(
        "/v1/estoque/movimentar",
        headers=_auth(token_filial),
        json={"produto_id": produto["id"], "tipo": "entrada", "quantidade": 10},
    )
    assert resp.status_code == 200, resp.text

    resp = client.post(
        "/v1/financeiro/caixa/abrir",
        headers=_auth(token_filial),
        json={"valor_abertura": 0},
    )
    assert resp.status_code == 200, resp.text

    resp = client.post(
        "/v1/vendas",
        headers=_auth(token_filial),
        json={
            "forma_pagamento": "dinheiro",
            "itens": [
                {
                    "produto_id": produto["id"],
                    "quantidade": 3,
                    "valor_unitario": 20.0,
                }
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    venda_id = resp.json()["data"]["id"]

    # O GESTOR do mesmo inquilino cancela a venda da filial irmã.
    token_gestor = _login(client, "gestor.a")
    resp = client.delete(f"/v1/vendas/{venda_id}", headers=_auth(token_gestor))
    assert resp.status_code == 204, resp.text

    db = SessionLocal()
    try:
        posicoes = (
            db.query(ProdutoEstoque)
            .filter(ProdutoEstoque.produto_id == produto["id"])
            .all()
        )
        por_filial = {p.filial_id: Decimal(str(p.saldo)) for p in posicoes}
        # O estoque volta para a filial da venda (7 -> 10).
        assert por_filial.get(cenario["a_filial"]) == Decimal("10.000")
        # E a matriz NÃO ganha saldo fantasma.
        assert por_filial.get(cenario["a_matriz"], Decimal(0)) == Decimal(0)
        movimentos = (
            db.query(MovimentoEstoque)
            .filter(MovimentoEstoque.produto_id == produto["id"])
            .all()
        )
        entradas = [m for m in movimentos if m.origem == "venda_balcao"]
        assert entradas, "o estorno não gravou kardex"
        assert all(m.filial_id == cenario["a_filial"] for m in movimentos)
    finally:
        db.close()


def test_gestor_cria_usuario_na_matriz_e_gerencia_o_proprio_gestor(
    client, cenario, monkeypatch
):
    """O gestor cria usuário na MATRIZ e administra a própria conta.

    Cobre o caminho do `crud.atualizar/desativar` com `item=`: o gestor
    (`filial_id` NULO) não é localizável por `IN (filiais do tenant)`, então
    o registro precisa ser entregue já validado pelo escopo.
    """
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "gestor.a")

    # 1) Criar usuário pela matriz → nasce na matriz do inquilino.
    resp = client.post(
        "/v1/usuarios",
        headers=_auth(token),
        json={
            "nome": "Novo pela matriz",
            "login": "novo.pela.matriz",
            "senha": "senha-teste-escopo",
            "nivel_acesso": "operador",
        },
    )
    assert resp.status_code == 200, resp.text
    criado = resp.json()["data"]
    assert criado["filial_id"] == cenario["a_matriz"]

    # 2) O gestor gerencia o PRÓPRIO usuário (o `item=` do crud).
    resp = client.put(
        f"/v1/usuarios/{cenario['gestor_a']}",
        headers=_auth(token),
        json={"nome": "Gestor A renomeado"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["nome"] == "Gestor A renomeado"

    resp = client.post(
        f"/v1/usuarios/{cenario['gestor_a']}/desbloquear", headers=_auth(token)
    )
    assert resp.status_code == 200, resp.text

    # 3) O gestor desativa um usuário de filial do SEU inquilino.
    resp = client.delete(
        f"/v1/usuarios/{cenario['user_a_filial']}", headers=_auth(token)
    )
    assert resp.status_code == 204, resp.text

    # 4) Não pode desativar a si mesmo (anti-lockout).
    resp = client.delete(f"/v1/usuarios/{cenario['gestor_a']}", headers=_auth(token))
    assert resp.status_code == 400, resp.text

    # 5) Não administra usuário de OUTRO inquilino.
    resp = client.delete(f"/v1/usuarios/{cenario['gestor_b']}", headers=_auth(token))
    assert resp.status_code == 404, resp.text


def test_criar_usuario_sem_matriz_do_inquilino_e_recusado(client, monkeypatch):
    """Inquilino configurado SEM matriz: criar usuário é recusado (409).

    Gravar na filial de OUTRA empresa seria vazamento entre inquilinos.
    """
    from app.db import SessionLocal

    db = SessionLocal()
    cnpj = _cnpj_unico()
    empresa = Empresa(razao_social="Empresa sem matriz", cnpj=cnpj)
    db.add(empresa)
    db.flush()
    empresa_id = empresa.id
    gestor = _usuario(db, "gestor.sem.matriz.usuarios", None)
    db.commit()
    try:
        monkeypatch.setattr(settings, "empresa_cnpj", cnpj)
        token = _login(client, "gestor.sem.matriz.usuarios")
        resp = client.post(
            "/v1/usuarios",
            headers=_auth(token),
            json={
                "nome": "Não pode nascer",
                "login": "nao.pode.nascer",
                "senha": "senha-teste-escopo",
            },
        )
        assert resp.status_code == 409, resp.text
    finally:
        db.query(UsuarioSessao).filter(UsuarioSessao.usuario_id == gestor).delete(
            synchronize_session=False
        )
        db.query(Usuario).filter(Usuario.id == gestor).delete(synchronize_session=False)
        db.query(Empresa).filter(Empresa.id == empresa_id).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()


def test_admin_de_filial_nao_enxerga_o_gestor(client, cenario, monkeypatch):
    """O admin de FILIAL não vê o gestor (matriz) na gestão de usuários.

    O gestor (`filial_id` NULO) não pertence a nenhuma filial: entra no
    recorte apenas quando é o próprio usuário autenticado.
    """
    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    token = _login(client, "user.a.filial")

    resp = client.get("/v1/usuarios", headers=_auth(token))
    assert resp.status_code == 200, resp.text
    logins = {u["login"] for u in resp.json()["data"]}
    assert "gestor.a" not in logins
    assert "user.a.filial" in logins


def test_gestor_legado_gera_variacao_sem_404(client, cenario, monkeypatch):
    """Modo legado (sem CNPJ): o gestor gera variação do produto pai.

    O filtro `pai.filial_id not in (escopo or [filial_id])` virava
    `[None]` no legado (o `filial_id` do gestor) — nenhum produto casava e
    a variação devolvia 404 "Produto pai não encontrado nesta filial".
    """
    from app.db import SessionLocal
    from app.models.cadastros import Produto

    db = SessionLocal()
    try:
        pai = Produto(
            codigo="PROD-PAI-LEGADO",
            nome="Produto pai legado",
            filial_id=cenario["a_matriz"],
            tipo="produto",
        )
        db.add(pai)
        gestor = _usuario(db, "gestor.legado", None)
        db.commit()
        pai_id = pai.id
    finally:
        db.close()

    try:
        # Legado: sem CNPJ de inquilino (o cofre da máquina é isolado na suíte).
        monkeypatch.setattr(settings, "empresa_cnpj", "")
        token = _login(client, "gestor.legado")

        resp = client.post(
            "/v1/produtos/variacoes/gerar",
            headers=_auth(token),
            json={
                "produto_pai_id": pai_id,
                "variacoes": [{"tamanho": "A4", "cor": "Azul"}],
            },
        )
        assert resp.status_code == 201, resp.text
        criada = resp.json()["data"][0]
        # A variação nasce na filial do PRODUTO PAI (mesmo catálogo).
        assert criada["filial_id"] == cenario["a_matriz"]
    finally:
        db = SessionLocal()
        try:
            db.query(UsuarioSessao).filter(UsuarioSessao.usuario_id == gestor).delete(
                synchronize_session=False
            )
            db.query(Usuario).filter(Usuario.id == gestor).delete(
                synchronize_session=False
            )
            db.commit()
        finally:
            db.close()


def test_fechamento_automatico_de_caixa_nao_vaza_entre_inquilinos(
    cenario, monkeypatch
):
    """0.6.39: o fechamento automático fecha só os caixas do inquilino da instalação.

    Antes a consulta era global e fechava o caixa aberto de TODAS as empresas
    do banco compartilhado (e zerava a diferença de conferência).
    """
    from app.core.config import settings
    from app.db import SessionLocal
    from app.models.financeiro import Caixa
    from app.services import financeiro_service

    monkeypatch.setattr(settings, "empresa_cnpj", cenario["cnpj_a"])
    db = SessionLocal()
    try:
        db.add(
            Caixa(
                filial_id=cenario["a_filial"],
                usuario_id=cenario["user_a_filial"],
                status="aberto",
                valor_abertura=10,
            )
        )
        db.add(
            Caixa(
                filial_id=cenario["b_matriz"],
                usuario_id=cenario["gestor_b"],
                status="aberto",
                valor_abertura=99,
            )
        )
        db.commit()

        fechados = financeiro_service.fechar_caixas_abertos_automaticamente(db)
        assert fechados == 1
        do_b = (
            db.query(Caixa).filter(Caixa.filial_id == cenario["b_matriz"]).first()
        )
        assert do_b.status.value == "aberto"  # outro inquilino intocado
    finally:
        db.rollback()
        db.query(Caixa).filter(
            Caixa.filial_id.in_([cenario["a_filial"], cenario["b_matriz"]])
        ).delete(synchronize_session=False)
        db.commit()
        db.close()
