"""Sync Agent (PRD v3.3 §5.4): outbox -> Neon com RLS e idempotência.

Conexão psycopg é mockada: nenhum acesso real ao Neon.
"""

import json

import pytest

from app.core import cofre_sync
from app.core.config import settings
from app.db import SessionLocal
from app.models.plataforma import EventoSync, SyncDeadLetter, SyncEstadoFilial
from app.services import filial_service, sync_service
from tests.conftest import auth

FILIAL = 1
URL = "postgresql://user:pass@ep-test.neon.tech/consolidado?sslmode=require"


@pytest.fixture(autouse=True)
def _limpar(client, tmp_path, monkeypatch):
    monkeypatch.setattr(
        settings, "cofre_integracoes_arquivo", str(tmp_path / "integracoes.dat")
    )
    cofre_sync.limpar()
    db = SessionLocal()
    try:
        db.query(SyncDeadLetter).delete()
        db.query(EventoSync).delete()
        db.query(SyncEstadoFilial).delete()
        db.commit()
    finally:
        db.close()
    yield
    cofre_sync.limpar()


class _Cursor:
    def __init__(self, registrar):
        self.registrar = registrar

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params):
        self.registrar.append((sql, params))

    def fetchone(self):
        return None  # consolidado falso sem coluna empresa_id (insert legado)


class _Conexao:
    def __init__(self):
        self.comandos = []
        self.commitado = False
        self.fechado = False

    def cursor(self):
        return _Cursor(self.comandos)

    def commit(self):
        self.commitado = True

    def rollback(self):
        self.commitado = False

    def close(self):
        self.fechado = True


def test_sem_configuracao_nao_envia(client, admin_token):
    db = SessionLocal()
    ev = filial_service.registrar_evento(
        db,
        filial_id=FILIAL,
        entidade="venda_balcao",
        entidade_id=1,
        operacao="CRS",
        payload={"valor_total": "1.00"},
    )
    db.commit()
    res = sync_service.sincronizar(db, filial_id=FILIAL)
    assert res["ok"] is False and res["motivo"] == "nao_configurado"
    assert ev.enviado_em is None


def test_envia_lote_com_rls_e_marca_enviados(client, admin_token):
    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    for i in range(3):
        filial_service.registrar_evento(
            db,
            filial_id=FILIAL,
            entidade="venda_balcao",
            entidade_id=i,
            operacao="CRS",
            payload={"valor_total": str(i)},
        )
    db.commit()

    conn = _Conexao()
    resultado = sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn)
    assert resultado == {
        "ok": True,
        "motivo": "ok",
        "enviados": 3,
        "retry": 0,
        "dlq": 0,
        "aguardando_conexao": 0,
    }
    assert conn.commitado
    assert not conn.fechado  # conexão injetada pertence ao chamador
    # 1 checagem de coluna empresa_id + 1 set_config (RLS) + 3 INSERTs,
    # cada um sob SAVEPOINT (AUD-05: retry/DLQ por evento).
    assert "empresa_id" in conn.comandos[0][0]
    inserts = [c for c in conn.comandos if "INSERT INTO consolidado" in c[0]]
    assert len(inserts) == 3

    sql_rls, params_rls = conn.comandos[1]
    assert "set_config('app.filial_id'" in sql_rls
    assert params_rls == (str(FILIAL),)

    sql, params = inserts[0]
    assert "consolidado.evento_sync" in sql
    assert "ON CONFLICT (uuid) DO NOTHING" in sql
    assert params[1] == FILIAL  # filial_id (após o uuid)
    assert json.loads(params[5]) == {"valor_total": "0"}

    _pendentes, total = filial_service.eventos(db, filial_id=FILIAL, pendentes=True)
    assert total == 0

    # Reexecutar não reenvia nada (idempotente no outbox local).
    conn2 = _Conexao()
    assert (
        sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn2)["motivo"]
        == "sem_pendencias"
    )
    assert conn2.comandos == []


def test_falha_de_rede_nao_marca_como_enviado(client, admin_token):
    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    ev = filial_service.registrar_evento(
        db,
        filial_id=FILIAL,
        entidade="os",
        entidade_id=9,
        operacao="UPD",
        payload={},
    )
    db.commit()

    class _Falha(_Conexao):
        def cursor(self):
            raise RuntimeError("conexão caiu")

    resultado = sync_service.sincronizar(db, filial_id=FILIAL, conexao=_Falha())
    assert resultado["ok"] is False
    assert "nao" in resultado["motivo"] or "Falha" in resultado["motivo"]
    # AUD-05: permanece pendente com retry agendado (não reenvia antes).
    db.refresh(ev)
    assert ev.status == "pendente" and ev.tentativas == 1
    assert ev.proxima_tentativa_em is not None
    _, total = filial_service.eventos(db, filial_id=FILIAL, pendentes=True)
    assert total == 0  # aguardando a próxima tentativa


def test_configuracao_url_mascarada_e_admin_only(client, admin_token):
    h = auth(client, admin_token)
    r = client.put("/v1/plataforma/sync/config", headers=h, json={"url": URL})
    assert r.status_code == 200, r.text
    dados = r.json()["data"]
    assert dados["configurado"] is True
    assert dados["url_mascarada"].endswith(URL[-8:])
    assert "pass" not in str(dados)

    # URL inválida
    assert (
        client.put(
            "/v1/plataforma/sync/config", headers=h, json={"url": "ftp://x"}
        ).status_code
        == 400
    )

    status = client.get("/v1/plataforma/sync/status", headers=h).json()["data"]
    assert status["configurado"] is True
    assert status["intervalo_segundos"] == settings.sync_intervalo_segundos

    from tests.test_fiscal import _token_de

    gerente = auth(client, _token_de(client, admin_token, "gerente"))
    assert client.get("/v1/plataforma/sync/config", headers=gerente).status_code == 403


def test_whitelist_remove_segredo_e_entidade_desconhecida(client, admin_token):
    """P1: payload que sobe ao consolidado não carrega campo fora da lista."""
    db = SessionLocal()
    ev = filial_service.registrar_evento(
        db,
        filial_id=FILIAL,
        entidade="mestre:produto",
        entidade_id=1,
        operacao="CRS",
        payload={"chave": "X1", "nome": "Prod", "senha_hash": "vazaria", "senha": "x"},
    )
    db.commit()
    assert ev.payload == {"chave": "X1", "nome": "Prod"}

    ev2 = filial_service.registrar_evento(
        db,
        filial_id=FILIAL,
        entidade="usuario",
        entidade_id=1,
        operacao="CRS",
        payload={"senha_hash": "vazaria"},
    )
    db.commit()
    assert ev2.payload == {}


def test_registrar_url_recusa_downgrade_tls():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        sync_service.registrar_url(
            None,
            filial_id=FILIAL,
            url="postgresql://u:p@ep-x.neon.tech/db?sslmode=disable",
        )
    assert exc.value.status_code == 400


def test_enviar_lote_refiltra_payload_legado(client, admin_token):
    """P1.2: linha pré-whitelist é filtrada de novo no upload ao Neon."""
    from datetime import UTC, datetime
    from types import SimpleNamespace

    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    ev = SimpleNamespace(
        uuid="uuid-legado-teste",
        entidade="mestre:produto",
        entidade_id=1,
        operacao="CRS",
        payload={"chave": "L1", "nome": "Prod", "senha_hash": "vazaria"},
        seq=1,
        criado_em=datetime.now(UTC),
    )
    conn = _Conexao()
    resultado = sync_service.enviar_lote(
        db, filial_id=FILIAL, eventos=[ev], conexao=conn
    )
    assert resultado["enviados"] == 1
    insert = next(c for c in conn.comandos if "INSERT INTO consolidado" in c[0])
    assert json.loads(insert[1][5]) == {"chave": "L1", "nome": "Prod"}


def test_backoff_com_jitter():
    # AUD-05: política 1/2/5/15/30/60 min.
    vals = [sync_service.backoff(i) for i in range(6)]
    assert vals[0] >= 40 and vals[0] <= 80  # 60 ±20%
    assert vals[5] >= 2880 and vals[5] <= 4320  # 3600 ±20%
