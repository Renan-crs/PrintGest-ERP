"""AUD-01 (defaults seguros) e AUD-03 (endpoints de licença) — issues #1 e #3.

AUD-01: `env` default fail-closed, primeiro acesso ligado por padrão, sem
senha de fábrica no código e guard que `local` não anula.
AUD-03: ativar/renovar exigem admin fora da instalação virgem, situação
pública mínima e rate limit por IP.
"""

import datetime as dt
import os
import subprocess
import sys

import httpx
import pytest

from app.core.config import Settings, settings
from app.services import licensa_service
from tests.conftest import auth

CHAVE = "A1B2-C3D4-E5F6-7890"
# Valor de fábrica conhecido: o que o conftest define para a suíte. Lido do
# ambiente para este arquivo não reproduzir a senha de fábrica (AUD-01).
SENHA_DE_FABRICA = os.environ["PRINTGEST_ADMIN_INICIAL_SENHA"]


# ------------------------------------------------------------------- AUD-01
def test_defaults_fail_closed(monkeypatch):
    for var in (
        "PRINTGEST_ENV",
        "PRINTGEST_DOCS_HABILITADAS",
        "PRINTGEST_ADMIN_INICIAL_SENHA",
        "PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO",
    ):
        monkeypatch.delenv(var, raising=False)
    padrao = Settings(_env_file=None)
    assert padrao.env == "producao"
    assert padrao.admin_inicial_primeiro_acesso is True
    assert padrao.admin_inicial_senha == ""
    assert padrao.docs_habilitadas is False


@pytest.mark.parametrize("env", ["producao", "local", "dev", "qualquer-outro"])
@pytest.mark.parametrize("senha", ["", SENHA_DE_FABRICA])
def test_senha_de_fabrica_recusada_fora_de_test(env, senha):
    cfg = Settings(
        _env_file=None,
        env=env,
        admin_inicial_primeiro_acesso=False,
        admin_inicial_senha=senha,
        database_url="postgresql+psycopg://u:propria@127.0.0.1:5432/printgest",
    )
    with pytest.raises(RuntimeError, match="primeiro acesso|senha própria"):
        cfg.validar_producao()


def test_primeiro_acesso_dispensa_senha_inicial():
    cfg = Settings(
        _env_file=None,
        env="producao",
        admin_inicial_primeiro_acesso=True,
        admin_inicial_senha="",
        database_url="postgresql+psycopg://u:propria@127.0.0.1:5432/printgest",
    )
    cfg.validar_producao()  # não levanta


def test_local_nao_anula_guard_de_banco():
    """Instalação local empacotada é produção: credencial padrão é recusada."""
    cfg = Settings(_env_file=None, env="local", admin_inicial_primeiro_acesso=True)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        cfg.validar_producao()


def test_dev_explicito_isenta_credencial_de_banco():
    cfg = Settings(_env_file=None, env="dev", admin_inicial_primeiro_acesso=True)
    cfg.validar_producao()  # não levanta


def test_test_isenta_senha_da_suite():
    cfg = Settings(
        _env_file=None,
        env="test",
        admin_inicial_primeiro_acesso=False,
        admin_inicial_senha=SENHA_DE_FABRICA,
    )
    cfg.validar_producao()  # não levanta


@pytest.mark.parametrize(
    "extra, esperado",
    [({}, "None"), ({"PRINTGEST_DOCS_HABILITADAS": "true"}, "/docs")],
)
def test_docs_desligadas_sem_opt_in(extra, esperado):
    """Em produção, /docs só existe com opt-in explícito (AUD-01)."""
    env = {
        **os.environ,
        "PRINTGEST_ENV": "producao",
        **extra,
    }
    env.pop("PRINTGEST_DOCS_HABILITADAS", None)
    env.update(extra)
    resultado = subprocess.run(
        [sys.executable, "-c", "from app.main import app; print(app.docs_url)"],
        check=False,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout.strip() == esperado


# ------------------------------------------------------------------- AUD-03
@pytest.fixture(autouse=True)
def _licenca_isolada(client, monkeypatch):
    from app.db import SessionLocal
    from app.models.licenca import Licenca

    monkeypatch.setattr(settings, "redgest_api_key", "chave-de-teste-aud03")
    monkeypatch.setattr(settings, "licenca_desabilitada", False)
    monkeypatch.setattr(settings, "maquina_fingerprint", "c" * 64)
    sessao = SessionLocal()
    try:
        sessao.query(Licenca).delete()
        sessao.commit()
    finally:
        sessao.close()
    licensa_service.ESTADO["modo_leitura"] = True
    licensa_service._abrir_chave.cache_clear()
    yield


def _mock_redgest_ok(monkeypatch):
    corpo = {
        "valido": True,
        "expira_em": (licensa_service._agora() + dt.timedelta(days=30)).isoformat(),
        "primeira_ativacao": True,
        "ativacoes_realizadas": 1,
        "limite_ativacoes": 3,
    }
    transporte = httpx.MockTransport(lambda _req: httpx.Response(200, json=corpo))
    monkeypatch.setattr(
        licensa_service,
        "_cliente",
        lambda: httpx.Client(base_url="http://redgest.local", transport=transporte),
    )


def _ativar_com_admin(client, admin_token, monkeypatch):
    _mock_redgest_ok(monkeypatch)
    resp = client.post(
        "/v1/licenca/ativar",
        headers=auth(client, admin_token),
        json={"chave_ativacao": CHAVE},
    )
    assert resp.status_code == 200, resp.text
    return resp


def test_ativar_e_renovar_sem_auth_com_licenca_existente_401(
    client, admin_token, monkeypatch
):
    _ativar_com_admin(client, admin_token, monkeypatch)
    resp = client.post("/v1/licenca/ativar", json={"chave_ativacao": CHAVE})
    assert resp.status_code == 401
    resp = client.post("/v1/licenca/renovar")
    assert resp.status_code == 401


def test_ativar_sem_auth_em_instalacao_virgem_permitido(client, monkeypatch):
    """Virgem = sem licença e nenhum usuário com senha definida ainda."""
    from app.db import SessionLocal
    from app.models.core import Usuario

    sessao = SessionLocal()
    try:
        hashes = [(u.id, u.senha_hash) for u in sessao.query(Usuario).all()]
        sessao.query(Usuario).update({Usuario.senha_hash: None})
        sessao.commit()
    finally:
        sessao.close()
    try:
        _mock_redgest_ok(monkeypatch)
        resp = client.post("/v1/licenca/ativar", json={"chave_ativacao": CHAVE})
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["estado"] == "ativa"
    finally:
        sessao = SessionLocal()
        try:
            for usuario_id, senha_hash in hashes:
                usuario = sessao.get(Usuario, usuario_id)
                if usuario is not None:
                    usuario.senha_hash = senha_hash
            sessao.commit()
        finally:
            sessao.close()


def test_situacao_publica_sem_dados_do_tenant(client, admin_token, monkeypatch):
    _ativar_com_admin(client, admin_token, monkeypatch)
    from app.db import SessionLocal
    from app.models.licenca import Licenca

    sessao = SessionLocal()
    try:
        lic = sessao.query(Licenca).first()
        lic.plano = "PLANO-TESTE"
        lic.ultimo_erro = "detalhe interno qualquer"
        sessao.commit()
    finally:
        sessao.close()

    publica = client.get("/v1/licenca").json()["data"]
    assert publica["estado"] == "ativa"
    assert publica["modo_leitura"] is False
    for campo in (
        "empresa_cnpj",
        "empresa_razao_social",
        "plano",
        "chave",
        "expira_em",
        "limite_ativacoes",
        "ativacoes_realizadas",
        "ultimo_erro",
    ):
        assert publica.get(campo) is None, campo

    completa = client.get("/v1/licenca", headers=auth(client, admin_token)).json()[
        "data"
    ]
    assert completa["plano"] == "PLANO-TESTE"
    assert completa["ultimo_erro"] == "detalhe interno qualquer"
    assert completa["expira_em"] is not None


def test_token_invalido_nao_degrada_para_publico(client):
    resp = client.get("/v1/licenca", headers={"Authorization": "Bearer lixo"})
    assert resp.status_code == 401


def test_ativar_com_usuario_sem_perfil_admin_403(client, admin_token, monkeypatch):
    _ativar_com_admin(client, admin_token, monkeypatch)
    from app.core.security import hash_password
    from app.db import SessionLocal
    from app.models.core import Usuario
    from app.models.enums import NivelAcesso

    sessao = SessionLocal()
    try:
        admin = sessao.query(Usuario).filter(Usuario.login == "admin").first()
        operador = Usuario(
            filial_id=admin.filial_id,
            empresa_id=admin.empresa_id,
            nome="Operador AUD03",
            login="operador_aud03",
            senha_hash=hash_password("senha-operador-123"),
            primeiro_acesso=False,
            nivel_acesso=NivelAcesso.OPERADOR,
            ativo=True,
        )
        sessao.add(operador)
        sessao.commit()
        operador_id = operador.id
    finally:
        sessao.close()
    try:
        login = client.post(
            "/v1/auth/login",
            json={"login": "operador_aud03", "senha": "senha-operador-123"},
        )
        assert login.status_code == 200, login.text
        token = login.json()["data"]["token"]
        resp = client.post("/v1/licenca/renovar", headers=auth(client, token))
        assert resp.status_code == 403
    finally:
        sessao = SessionLocal()
        try:
            from app.models.core import UsuarioSessao

            sessao.query(UsuarioSessao).filter(
                UsuarioSessao.usuario_id == operador_id
            ).delete()
            usuario = sessao.get(Usuario, operador_id)
            if usuario is not None:
                sessao.delete(usuario)
            sessao.commit()
        finally:
            sessao.close()


def test_rate_limit_por_ip(client, admin_token, monkeypatch):
    _ativar_com_admin(client, admin_token, monkeypatch)
    from app.api import licenca as licenca_api

    monkeypatch.setattr(settings, "licenca_rate_limit_por_minuto", 3)
    with licenca_api._TENTATIVAS_LOCK:
        licenca_api._TENTATIVAS.clear()
    try:
        for _ in range(3):
            resp = client.post("/v1/licenca/renovar")
            assert resp.status_code == 401  # sem auth, mas dentro do limite
        resp = client.post("/v1/licenca/renovar")
        assert resp.status_code == 429
    finally:
        with licenca_api._TENTATIVAS_LOCK:
            licenca_api._TENTATIVAS.clear()
