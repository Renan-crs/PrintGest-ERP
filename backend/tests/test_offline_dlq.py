"""Queda de internet não manda evento do sync para a DLQ.

Premissa do produto: operar sem internet por horas/dias com o balcão
funcionando. Falha de conexão/DNS/timeout não consome tentativa; ao
reconectar, a fila drena sozinha. Erro do servidor segue o AUD-05.
"""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from app.core import cofre_sync
from app.core.config import settings
from app.db import SessionLocal
from app.models.plataforma import EventoSync, SyncDeadLetter, SyncEstadoFilial
from app.services import filial_service, sync_service
from tests.test_aud05_sync_dlq import URL, _Conexao, _ErroPg, _evento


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


def test_classificacao_rede_nao_mascara_erro_do_servidor():
    assert sync_service.eh_falha_rede(ConnectionError("recusada"))
    assert sync_service.eh_falha_rede(TimeoutError("timeout"))
    assert sync_service.eh_falha_rede(_ErroPg("08006"))
    assert sync_service.eh_falha_rede(_ErroPg("57P03"))
    assert sync_service.eh_falha_rede(psycopg.OperationalError("dns"))
    # Resposta do Postgres nunca é rede, mesmo permanente ou auth.
    assert not sync_service.eh_falha_rede(_ErroPg("23505"))
    assert not sync_service.eh_falha_rede(_ErroPg("28P01"))
    assert not sync_service.eh_falha_rede(_ErroPg("40001"))


def test_queda_longa_nao_consome_tentativa_nem_dlq(client, admin_token):
    cofre_sync.definir_url(1, URL)
    db = SessionLocal()
    ev = _evento(db)
    # Um dia de queda: muitas falhas de conexão seguidas.
    for _ in range(30):
        resultado = sync_service.enviar_lote(
            db,
            filial_id=1,
            eventos=[ev],
            conexao=_Conexao(falhas={ev.uuid: ConnectionError("sem rota")}),
        )
        assert resultado["aguardando_conexao"] == 1
        assert resultado["dlq"] == 0
        db.refresh(ev)
        assert ev.tentativas == 0
        assert ev.status == "pendente"
        assert ev.proxima_tentativa_em is not None
        assert ev.ultimo_erro.startswith("rede: ")
    assert db.query(SyncDeadLetter).count() == 0
    resumo = filial_service.defasagem(db, filial_id=1)
    assert resumo["aguardando_conexao"] == 1
    assert resumo["dlq"] == 0
    db.close()


def test_volta_da_conexao_drena_sozinho(client, admin_token):
    db = SessionLocal()
    cofre_sync.definir_url(1, URL)
    ev = _evento(db)
    sync_service.enviar_lote(
        db,
        filial_id=1,
        eventos=[ev],
        conexao=_Conexao(falhas={ev.uuid: TimeoutError("timeout")}),
    )
    db.refresh(ev)
    assert ev.status == "pendente" and ev.tentativas == 0
    # Rede voltou e a espera venceu: drena sem reprocesso manual.
    ev.proxima_tentativa_em = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    resultado = sync_service.sincronizar(db, filial_id=1, conexao=_Conexao())
    assert resultado["enviados"] == 1
    db.refresh(ev)
    assert ev.status == "enviado"
    assert ev.ultimo_erro is None
    db.close()


def test_permanente_continua_dlq_e_transitorio_esgota(client, admin_token):
    cofre_sync.definir_url(1, URL)
    db = SessionLocal()
    venenoso = _evento(db, 1)
    resultado = sync_service.enviar_lote(
        db,
        filial_id=1,
        eventos=[venenoso],
        conexao=_Conexao(falhas={venenoso.uuid: _ErroPg("23505")}),
    )
    assert resultado["dlq"] == 1
    db.refresh(venenoso)
    assert venenoso.status == "dlq"

    transitorio = _evento(db, 2)
    for _ in range(sync_service.MAX_TENTATIVAS):
        sync_service.enviar_lote(
            db,
            filial_id=1,
            eventos=[transitorio],
            conexao=_Conexao(falhas={transitorio.uuid: _ErroPg("40001")}),
        )
        db.refresh(transitorio)
    assert transitorio.status == "dlq"
    assert db.query(SyncDeadLetter).count() == 2
    db.close()
