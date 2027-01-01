"""AUD-05 (#5): seq atômico, retry/DLQ, cursor/lacuna e replay.

Conexão com o consolidado é mockada (psycopg compatível): nenhum acesso
real ao Neon. Erros permanentes/transitórios são simulados com objetos
que carregam `sqlstate`, como o psycopg expõe.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core import cofre_sync
from app.core.config import settings
from app.db import SessionLocal
from app.models.plataforma import (
    EventoSync,
    LicencaEvento,
    SyncDeadLetter,
    SyncEstadoFilial,
)
from app.services import filial_service, licensa_service, sync_service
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


class _ErroPg(Exception):
    def __init__(self, sqlstate, mensagem="erro simulado"):
        super().__init__(mensagem)
        self.sqlstate = sqlstate


class _Cursor:
    """Destino falso: falha nos uuids programados, aceita o resto."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params):
        self.conn.comandos.append((sql, params))
        if "INSERT INTO consolidado" in sql:
            uuid = params[0]
            erro = self.conn.falhas.get(uuid)
            if erro is not None:
                raise erro

    def fetchone(self):
        return None  # sem coluna empresa_id (insert legado)


class _Conexao:
    def __init__(self, falhas=None):
        self.comandos = []
        self.falhas = falhas or {}
        self.commitado = False

    def cursor(self):
        return _Cursor(self)

    def commit(self):
        self.commitado = True

    def rollback(self):
        self.commitado = False

    def close(self):
        pass


def _evento(db, entidade_id=1):
    ev = filial_service.registrar_evento(
        db,
        filial_id=FILIAL,
        entidade="venda_balcao",
        entidade_id=entidade_id,
        operacao="CRS",
        payload={"valor_total": "1.00"},
    )
    db.commit()
    db.refresh(ev)
    return ev


def test_evento_nasce_com_metadados_completos(client, admin_token):
    db = SessionLocal()
    ev = _evento(db)
    assert ev.schema_version == 1
    assert ev.tentativas == 0
    assert ev.status == "pendente"
    assert ev.ultimo_erro is None
    assert ev.proxima_tentativa_em is None
    assert ev.correlation_id
    db.close()


def test_seq_unico_por_filial_e_constraint(client, admin_token):
    db = SessionLocal()
    a = _evento(db, 1)
    b = _evento(db, 2)
    assert b.seq == a.seq + 1
    # Constraint única (filial_id, seq): duplicar na mão é recusado.
    db.add(
        EventoSync(
            uuid="duplicado-aud05",
            filial_id=FILIAL,
            entidade="venda_balcao",
            operacao="CRS",
            payload={},
            seq=a.seq,
            criado_em=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.close()


def test_seq_concorrente_sem_duplicado(client, admin_token):
    def emitir(i):
        db = SessionLocal()
        try:
            ev = filial_service.registrar_evento(
                db,
                filial_id=FILIAL,
                entidade="venda_balcao",
                entidade_id=i,
                operacao="CRS",
                payload={"valor_total": "1.00"},
            )
            db.commit()
            return ev.seq
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        seqs = list(pool.map(emitir, range(24)))
    assert len(seqs) == len(set(seqs)) == 24
    assert max(seqs) - min(seqs) == 23  # contíguo, sem buraco


def test_classificacao_permanente_e_transitorio():
    assert sync_service.classificar_erro(_ErroPg("23505")) == "permanente"
    assert sync_service.classificar_erro(_ErroPg("22P02")) == "permanente"
    assert sync_service.classificar_erro(_ErroPg("42P01")) == "permanente"
    assert sync_service.classificar_erro(_ErroPg("08006")) == "transitorio"
    assert sync_service.classificar_erro(_ErroPg("40001")) == "transitorio"
    assert sync_service.classificar_erro(_ErroPg("40P01")) == "transitorio"
    assert sync_service.classificar_erro(RuntimeError("rede")) == "transitorio"


def test_falha_transitoria_agenda_backoff_e_nao_reenvia_antes(client, admin_token):
    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    ev = _evento(db)
    antes = datetime.now(UTC)
    conn = _Conexao(
        falhas={ev.uuid: _ErroPg("40001", "serialização")}
    )  # transitório do servidor; 08 é rede)
    resultado = sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn)
    assert resultado["enviados"] == 0 and resultado["retry"] == 1
    db.refresh(ev)
    assert ev.status == "pendente" and ev.tentativas == 1
    assert "40001" not in (ev.ultimo_erro or "")  # tipo+mensagem, sem segredo
    assert ev.proxima_tentativa_em is not None
    # 1ª falha agenda +1 min (RF-SY-22).
    delta = ev.proxima_tentativa_em - antes
    assert timedelta(seconds=50) <= delta <= timedelta(seconds=90)
    # Antes do vencimento, o ciclo não reenvia.
    conn2 = _Conexao()
    res2 = sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn2)
    assert res2["motivo"] == "sem_pendencias" and conn2.comandos == []
    db.close()


def test_permanente_vai_para_dlq_sem_derrubar_lote(client, admin_token):
    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    bom1 = _evento(db, 1)
    venenoso = _evento(db, 2)
    bom2 = _evento(db, 3)
    conn = _Conexao(falhas={venenoso.uuid: _ErroPg("23514", "check violado")})
    resultado = sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn)
    assert resultado["enviados"] == 2 and resultado["dlq"] == 1
    db.refresh(bom1)
    db.refresh(venenoso)
    db.refresh(bom2)
    assert bom1.status == bom2.status == "enviado"
    assert venenoso.status == "dlq" and venenoso.enviado_em is None
    item = db.query(SyncDeadLetter).one()
    assert item.evento_uuid == venenoso.uuid
    assert item.classificacao == "permanente"
    assert item.payload == {"valor_total": "1.00"}
    assert item.status == "pendente"
    # Cursor não passa do evento em DLQ; lacuna visível no status.
    estado = sync_service.estado(db, filial_id=FILIAL)
    assert estado["cursor_seq"] == bom1.seq
    assert estado["lacuna_inicio"] == venenoso.seq
    assert estado["dlq"] == 1 and estado["pendentes"] == 0
    db.close()


def test_tentativas_esgotadas_vai_para_dlq(client, admin_token):
    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    ev = _evento(db)
    ev.tentativas = sync_service.MAX_TENTATIVAS - 1
    db.commit()
    conn = _Conexao(falhas={ev.uuid: _ErroPg("40001", "serialização")})
    resultado = sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn)
    assert resultado["dlq"] == 1
    item = db.query(SyncDeadLetter).one()
    assert item.classificacao == "tentativas_esgotadas"
    db.refresh(ev)
    assert ev.status == "dlq"
    db.close()


def test_dlq_listar_reprocessar_idempotente_auditado(client, admin_token):
    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    ev = _evento(db)
    conn = _Conexao(falhas={ev.uuid: _ErroPg("23514", "check violado")})
    sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn)
    db.close()

    h = auth(client, admin_token)
    lista = client.get("/v1/plataforma/sync/dlq", headers=h)
    assert lista.status_code == 200, lista.text
    dados = lista.json()["data"]
    assert len(dados) == 1 and dados[0]["evento_uuid"] == ev.uuid
    assert "senha" not in str(dados)
    item_id = dados[0]["id"]

    r = client.post(f"/v1/plataforma/sync/dlq/{item_id}/reprocessar", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["reenfileirado"] is True
    # Repetir não duplica nem reenfileira de novo.
    r2 = client.post(f"/v1/plataforma/sync/dlq/{item_id}/reprocessar", headers=h)
    assert r2.json()["data"]["reenfileirado"] is False

    db = SessionLocal()
    ev = db.query(EventoSync).filter(EventoSync.uuid == ev.uuid).one()
    assert ev.status == "pendente" and ev.tentativas == 0
    item = db.query(SyncDeadLetter).one()
    assert item.status == "reprocessado" and item.reprocessado_por is not None
    auditoria = (
        db.query(LicencaEvento)
        .filter(LicencaEvento.tipo == "sync_dlq_reprocessado")
        .count()
    )
    assert auditoria == 1
    # E o reenfileirado envia no ciclo seguinte.
    conn2 = _Conexao()
    assert (
        sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn2)["enviados"] == 1
    )
    db.close()


def test_cursor_avanca_e_lacuna_por_seq_ausente(client, admin_token):
    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    a = _evento(db, 1)
    b = _evento(db, 2)
    c = _evento(db, 3)
    # Simula perda do evento do meio (ex.: restore parcial).
    db.query(EventoSync).filter(EventoSync.id == b.id).delete()
    db.commit()
    conn = _Conexao()
    sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn)
    estado = sync_service.estado(db, filial_id=FILIAL)
    # a confirmado, c confirmado, mas o cursor para na lacuna (b).
    assert estado["cursor_seq"] == a.seq
    assert estado["lacuna_inicio"] == b.seq
    assert estado["lacuna_fim"] == b.seq
    assert estado["ultimo_seq_emitido"] == c.seq
    db.close()


def test_replay_intervalo_idempotente_auditado(client, admin_token):
    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    a = _evento(db, 1)
    b = _evento(db, 2)
    conn = _Conexao()
    sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn)
    db.close()

    h = auth(client, admin_token)
    r = client.post(
        "/v1/plataforma/sync/replay",
        headers=h,
        json={"seq_inicio": a.seq, "seq_fim": b.seq},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["reenfileirados"] == 2
    # Intervalo inválido é recusado.
    ruim = client.post(
        "/v1/plataforma/sync/replay",
        headers=h,
        json={"seq_inicio": b.seq, "seq_fim": a.seq},
    )
    assert ruim.status_code == 400

    db = SessionLocal()
    # Reenvio usa o mesmo uuid (consolidado deduplica ON CONFLICT).
    conn2 = _Conexao()
    assert (
        sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn2)["enviados"] == 2
    )
    inserts = [c for c in conn2.comandos if "INSERT INTO consolidado" in c[0]]
    assert {c[1][0] for c in inserts} == {a.uuid, b.uuid}
    auditoria = (
        db.query(LicencaEvento)
        .filter(LicencaEvento.tipo == "sync_replay_intervalo")
        .count()
    )
    assert auditoria == 1
    db.close()


def test_dlq_exportar_e_modo_leitura(client, admin_token):
    cofre_sync.definir_url(FILIAL, URL)
    db = SessionLocal()
    ev = _evento(db)
    conn = _Conexao(falhas={ev.uuid: _ErroPg("23514", "check violado")})
    sync_service.sincronizar(db, filial_id=FILIAL, conexao=conn)
    item_id = db.query(SyncDeadLetter).one().id
    db.close()

    h = auth(client, admin_token)
    exportado = client.get("/v1/plataforma/sync/dlq/exportar", headers=h)
    assert exportado.status_code == 200
    assert len(exportado.json()["data"]) == 1

    # Modo leitura: listar (GET) segue livre; reprocessar é escrita (423).
    licensa_service.ESTADO["modo_leitura"] = True
    try:
        assert client.get("/v1/plataforma/sync/dlq", headers=h).status_code == 200
        r = client.post(f"/v1/plataforma/sync/dlq/{item_id}/reprocessar", headers=h)
        assert r.status_code == 423
    finally:
        licensa_service.ESTADO["modo_leitura"] = False


def test_migration_renumera_duplicados(client, admin_token):
    """SQL da migration sobre duplicados pré-existentes (sem a constraint).

    Recria o cenário legado numa tabela temporária e aplica o mesmo
    UPDATE de renumeração da migration f0a1b2c3d4e5.
    """
    db = SessionLocal()
    db.execute(
        text(
            "CREATE TEMP TABLE evento_legado ("
            "id bigint primary key, filial_id bigint, seq bigint, "
            "criado_em timestamptz)"
        )
    )
    db.execute(
        text(
            "INSERT INTO evento_legado VALUES "
            "(1, 1, 1, now()), (2, 1, 2, now()), (3, 1, 2, now()), "
            "(4, 1, 2, now()), (5, 1, 3, now())"
        )
    )
    db.execute(
        text(
            """
            WITH duplicados AS (
                SELECT id, filial_id,
                       ROW_NUMBER() OVER (
                           PARTITION BY filial_id, seq
                           ORDER BY criado_em, id
                       ) AS ordem,
                       ROW_NUMBER() OVER (
                           PARTITION BY filial_id
                           ORDER BY seq, criado_em, id
                       ) AS posicao
                FROM evento_legado
            ),
            maximos AS (
                SELECT filial_id, MAX(seq) AS maximo
                FROM evento_legado GROUP BY filial_id
            ),
            renumerar AS (
                SELECT d.id,
                       m.maximo + ROW_NUMBER() OVER (
                           PARTITION BY d.filial_id ORDER BY d.posicao
                       ) AS novo_seq
                FROM duplicados d
                JOIN maximos m ON m.filial_id = d.filial_id
                WHERE d.ordem > 1
            )
            UPDATE evento_legado e
            SET seq = r.novo_seq
            FROM renumerar r
            WHERE e.id = r.id
            """
        )
    )
    linhas = db.execute(
        text("SELECT id, seq FROM evento_legado ORDER BY id")
    ).fetchall()
    db.rollback()
    db.close()
    assert [seq for _, seq in linhas] == [1, 2, 4, 5, 3]
