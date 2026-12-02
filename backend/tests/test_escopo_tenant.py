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
    cliente = Cliente(
        nome_razao=nome, filial_id=filial_id, bloqueio_pedidos=bloqueado
    )
    db.add(cliente)
    db.commit()
    return cliente.id


def _login(client, login):
    resp = client.post("/v1/auth/login", json={"login": login, "senha": SENHA})
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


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
            db, _cnpj_unico(), "Gráfica Kurosaki", [("Matriz", "MATRIZ"), ("Filial 2", "FILIAL")]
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
        # Limpeza: respeita a ordem das FKs (sessão → cliente → usuário →
        # filial → empresa). Os clientes saem por FILIAL (o teste pode ter
        # criado cadastro extra) e os usuários por ID (o gestor não tem filial).
        try:
            db.query(UsuarioSessao).filter(
                UsuarioSessao.usuario_id.in_(usuarios)
            ).delete(synchronize_session=False)
            db.query(Cliente).filter(Cliente.filial_id.in_(filiais)).delete(
                synchronize_session=False
            )
            db.query(Usuario).filter(Usuario.id.in_(usuarios)).delete(
                synchronize_session=False
            )
            db.query(Filial).filter(Filial.id.in_(filiais)).delete(
                synchronize_session=False
            )
            db.query(Empresa).filter(Empresa.id.in_(empresas)).delete(
                synchronize_session=False
            )
            db.commit()
        except Exception:  # noqa: BLE001 — limpeza é best-effort
            db.rollback()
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
    assert "Cliente B Matriz" not in {c["nome_razao"] for c in _listar_clientes(client, token)}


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
        bloqueado = _cliente(db, "Cliente bloqueado", cenario["a_filial"], bloqueado=True)
        with pytest.raises(HTTPException) as exc:
            _exigir_cliente_liberado(db, filial_id=None, cliente_id=bloqueado)
        assert exc.value.status_code == 409
        assert "Consultar financeiro" in exc.value.detail

        # Cliente de outro inquilino NÃO bloqueia o gestor deste.
        _exigir_cliente_liberado(db, filial_id=None, cliente_id=cenario["cliente_b"])
    finally:
        db.close()
