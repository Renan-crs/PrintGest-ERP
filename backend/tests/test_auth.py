"""Autenticação e sessão — login, bloqueio por tentativas, logout."""

import uuid

from tests.conftest import auth


def _login_unico(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def test_login_admin(client, admin_token):
    assert admin_token
    resp = client.get("/v1/auth/me", headers=auth(client, admin_token))
    assert resp.status_code == 200
    assert resp.json()["data"]["nivel_acesso"] == "admin"


def test_login_senha_errada(client):
    resp = client.post("/v1/auth/login", json={"login": "admin", "senha": "errada"})
    assert resp.status_code in (401, 423)


def test_sem_token_401(client):
    resp = client.get("/v1/clientes")
    assert resp.status_code == 401


def test_bloqueio_apos_5_falhas(client, admin_token):
    login = _login_unico("bloq")
    resp = client.post(
        "/v1/usuarios",
        headers=auth(client, admin_token),
        json={
            "nome": "Teste Bloqueio",
            "login": login,
            "senha": "abc12345",
            "nivel_acesso": "operador",
        },
    )
    assert resp.status_code == 200, resp.text

    for _ in range(5):
        client.post("/v1/auth/login", json={"login": login, "senha": "errada"})

    resp = client.post("/v1/auth/login", json={"login": login, "senha": "abc12345"})
    assert resp.status_code == 423
    assert "bloqueado" in resp.json()["detail"].lower()


def test_logout_invalida_token(client, admin_token):
    resp = client.post("/v1/auth/logout", headers=auth(client, admin_token))
    assert resp.status_code == 200
    resp = client.get("/v1/auth/me", headers=auth(client, admin_token))
    assert resp.status_code == 401


def test_primeiro_acesso_funcionario(client, admin_token):
    """Funcionário criado pelo admin define a própria senha no primeiro acesso."""
    login = _login_unico("prim")
    criado = client.post(
        "/v1/funcionarios",
        headers=auth(client, admin_token),
        json={"nome": "Primeiro Acesso", "login": login},
    )
    assert criado.status_code == 200, criado.text
    assert criado.json()["data"]["login"] == login
    codigo = criado.json()["data"]["codigo_primeiro_acesso"]
    assert codigo  # P1: código de posse entregue uma vez na criação

    # Sem senha definida o login é recusado com 407 (a UI abre o primeiro acesso).
    resp = client.post("/v1/auth/login", json={"login": login, "senha": "qualquer"})
    assert resp.status_code == 407

    # A senha nova segue a mesma regra do trocar-senha (mínimo de 8).
    resp = client.post(
        "/v1/auth/primeiro-acesso",
        json={"login": login, "nova_senha": "123", "codigo": codigo},
    )
    assert resp.status_code == 422

    # P1 posse: sem código (ou com código errado) não assume a conta.
    resp = client.post(
        "/v1/auth/primeiro-acesso",
        json={"login": login, "nova_senha": "senha12345"},
    )
    assert resp.status_code == 401
    resp = client.post(
        "/v1/auth/primeiro-acesso",
        json={"login": login, "nova_senha": "senha12345", "codigo": "XXXX-XXXX"},
    )
    assert resp.status_code == 401

    resp = client.post(
        "/v1/auth/primeiro-acesso",
        json={"login": login, "nova_senha": "senha12345", "codigo": codigo},
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["data"]["token"]
    assert client.get("/v1/auth/me", headers=auth(client, token)).status_code == 200

    # O primeiro acesso é de uso único (código consumido junto).
    resp = client.post(
        "/v1/auth/primeiro-acesso",
        json={"login": login, "nova_senha": "outra12345", "codigo": codigo},
    )
    assert resp.status_code == 401

    resp = client.post("/v1/auth/login", json={"login": login, "senha": "senha12345"})
    assert resp.status_code == 200, resp.text


def test_primeiro_acesso_conta_legada_sem_codigo_recusa(client, admin_token):
    """0.6.39: conta sem código de posse não define senha; a gerência emite."""
    from app.db import SessionLocal
    from app.models.core import Usuario

    login = _login_unico("legado")
    criado = client.post(
        "/v1/funcionarios",
        headers=auth(client, admin_token),
        json={"nome": "Conta Legada", "login": login},
    )
    assert criado.status_code == 200, criado.text
    db = SessionLocal()
    try:
        usuario = db.query(Usuario).filter(Usuario.login == login).first()
        # Simula conta pré-P1: primeiro acesso sem código de posse.
        usuario.codigo_primeiro_acesso_hash = None
        usuario.codigo_primeiro_acesso_expira_em = None
        usuario_id = usuario.id
        db.commit()
    finally:
        db.close()

    resp = client.post(
        "/v1/auth/primeiro-acesso",
        json={"login": login, "nova_senha": "senha12345"},
    )
    assert resp.status_code == 401
    assert "código" in resp.json()["detail"].lower()

    gerado = client.post(
        f"/v1/usuarios/{usuario_id}/gerar-codigo-primeiro-acesso",
        headers=auth(client, admin_token),
    )
    assert gerado.status_code == 200, gerado.text
    codigo = gerado.json()["data"]["codigo"]
    resp = client.post(
        "/v1/auth/primeiro-acesso",
        json={"login": login, "nova_senha": "senha12345", "codigo": codigo},
    )
    assert resp.status_code == 201, resp.text


def test_primeiro_acesso_conta_inativa_recusa(client, admin_token):
    """P1: funcionário desativado não recebe sessão pelo primeiro acesso."""
    login = _login_unico("inativo")
    criado = client.post(
        "/v1/funcionarios",
        headers=auth(client, admin_token),
        json={"nome": "Inativo Primeiro", "login": login},
    )
    assert criado.status_code == 200, criado.text
    dados = criado.json()["data"]
    resp = client.put(
        f"/v1/usuarios/{dados['usuario_id']}",
        headers=auth(client, admin_token),
        json={"ativo": False},
    )
    assert resp.status_code == 200, resp.text
    resp = client.post(
        "/v1/auth/primeiro-acesso",
        json={
            "login": login,
            "nova_senha": "senha12345",
            "codigo": dados["codigo_primeiro_acesso"],
        },
    )
    assert resp.status_code == 401


def test_primeiro_acesso_bloqueia_apos_5_codigos_errados(client, admin_token):
    """P1.3: falhas de código contam para o lockout — e o bloqueio vale aqui."""
    login = _login_unico("trava")
    criado = client.post(
        "/v1/funcionarios",
        headers=auth(client, admin_token),
        json={"nome": "Trava Primeiro", "login": login},
    )
    assert criado.status_code == 200, criado.text
    codigo = criado.json()["data"]["codigo_primeiro_acesso"]
    for _ in range(5):
        resp = client.post(
            "/v1/auth/primeiro-acesso",
            json={"login": login, "nova_senha": "senha12345", "codigo": "XXXX-XXXX"},
        )
        assert resp.status_code == 401
    # Bloqueado: nem o código certo passa até expirar/desbloquear.
    resp = client.post(
        "/v1/auth/primeiro-acesso",
        json={"login": login, "nova_senha": "senha12345", "codigo": codigo},
    )
    assert resp.status_code == 423


def test_funcionario_login_duplicado_409(client, admin_token):
    login = _login_unico("dup")
    primeiro = client.post(
        "/v1/funcionarios",
        headers=auth(client, admin_token),
        json={"nome": "Titular", "login": login},
    )
    assert primeiro.status_code == 200, primeiro.text

    resp = client.post(
        "/v1/funcionarios",
        headers=auth(client, admin_token),
        json={"nome": "Outro", "login": login},
    )
    assert resp.status_code == 409
    assert "login" in resp.json()["detail"].lower()


def test_trocar_senha(client, admin_token):
    resp = client.post(
        "/v1/auth/trocar-senha",
        headers=auth(client, admin_token),
        json={"senha_atual": "admin123", "nova_senha": "novaSenha1"},
    )
    assert resp.status_code == 200, resp.text
    # volta senha para não quebrar demais fixtures/estado
    resp = client.post(
        "/v1/auth/trocar-senha",
        headers=auth(client, admin_token),
        json={"senha_atual": "novaSenha1", "nova_senha": "admin123"},
    )
    assert resp.status_code == 200, resp.text


def test_trocar_senha_invalida_outras_sessoes(client, admin_token):
    """Troca de senha encerra as demais sessões ativas, mantendo a atual (P16 §5)."""
    login = _login_unico("trc")
    resp = client.post(
        "/v1/usuarios",
        headers=auth(client, admin_token),
        json={
            "nome": "Troca Senha",
            "login": login,
            "senha": "senha123",
            "nivel_acesso": "operador",
        },
    )
    assert resp.status_code == 200, resp.text

    sessao_a = client.post("/v1/auth/login", json={"login": login, "senha": "senha123"})
    sessao_b = client.post("/v1/auth/login", json={"login": login, "senha": "senha123"})
    assert sessao_a.status_code == 200 and sessao_b.status_code == 200
    token_a = sessao_a.json()["data"]["token"]
    token_b = sessao_b.json()["data"]["token"]

    resp = client.post(
        "/v1/auth/trocar-senha",
        headers=auth(client, token_a),
        json={"senha_atual": "senha123", "nova_senha": "novaSenha2"},
    )
    assert resp.status_code == 200, resp.text

    # sessão B (outra) foi encerrada; sessão A (que trocou) permanece válida
    resp_b = client.get("/v1/auth/me", headers=auth(client, token_b))
    assert resp_b.status_code == 401
    resp_a = client.get("/v1/auth/me", headers=auth(client, token_a))
    assert resp_a.status_code == 200

    # login com a nova senha funciona; com a antiga não
    resp_antiga = client.post(
        "/v1/auth/login", json={"login": login, "senha": "senha123"}
    )
    assert resp_antiga.status_code in (401, 423)
    resp_nova = client.post(
        "/v1/auth/login", json={"login": login, "senha": "novaSenha2"}
    )
    assert resp_nova.status_code == 200


def test_trocar_senha_errada_conta_para_bloqueio(client, admin_token):
    """Sessão válida não testa a senha atual sem custo: 5 erros bloqueiam."""
    login = _login_unico("trcf")
    resp = client.post(
        "/v1/usuarios",
        headers=auth(client, admin_token),
        json={
            "nome": "Troca Falha",
            "login": login,
            "senha": "senha123",
            "nivel_acesso": "operador",
        },
    )
    assert resp.status_code == 200, resp.text
    sessao = client.post("/v1/auth/login", json={"login": login, "senha": "senha123"})
    assert sessao.status_code == 200, sessao.text
    token = sessao.json()["data"]["token"]
    for _ in range(5):
        resp = client.post(
            "/v1/auth/trocar-senha",
            headers=auth(client, token),
            json={"senha_atual": "errada123", "nova_senha": "novaSenha3"},
        )
        assert resp.status_code == 400
    # Bloqueado: nem a senha atual certa passa mais (423 no _autenticar).
    resp = client.post(
        "/v1/auth/trocar-senha",
        headers=auth(client, token),
        json={"senha_atual": "senha123", "nova_senha": "novaSenha3"},
    )
    assert resp.status_code == 423
