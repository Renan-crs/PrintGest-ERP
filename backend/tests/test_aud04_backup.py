"""AUD-04 (#4): backup agendado, em modo leitura, validado e com alertas.

Nenhum teste chama pg_dump/pg_restore de verdade (mock de subprocess) nem
toca destino real (tmp_path). Horários: fuso da unidade America/Sao_Paulo
(UTC-3), então 06:00Z = 03:00 local e 04:00Z = 01:00 local.
"""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.core.config import settings
from app.db import SessionLocal
from app.models.plataforma import BackupConfig
from app.services import backup_service, licensa_service
from tests.conftest import auth

FILIAL = 1
GB = 1024**3


@pytest.fixture(autouse=True)
def _limpar(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "pg_raiz", str(tmp_path / "sem_pg"))
    backup_service._ULTIMAS_TENTATIVAS.clear()
    db = SessionLocal()
    try:
        db.query(BackupConfig).delete()
        db.commit()
    finally:
        db.close()
    yield
    backup_service._ULTIMAS_TENTATIVAS.clear()
    licensa_service.ESTADO["modo_leitura"] = False


def _cfg(**kwargs) -> BackupConfig:
    db = SessionLocal()
    try:
        cfg = BackupConfig(filial_id=FILIAL, horario="02:00", retencao_dias=14)
        for chave, valor in kwargs.items():
            setattr(cfg, chave, valor)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
        db.expunge(cfg)
        return cfg
    finally:
        db.close()


class _Proc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _mock_pg(monkeypatch, tmp_path, *, restore_rc=0, restore_stdout="1; TOC"):
    """pg_dump escreve o arquivo; pg_restore --list responde conforme o caso."""
    falso = tmp_path / "bin"
    falso.mkdir(exist_ok=True)
    for nome in ("pg_dump.exe", "pg_restore.exe"):
        (falso / nome).write_bytes(b"fake")
    monkeypatch.setattr(backup_service, "_binario", lambda nome: falso / f"{nome}.exe")
    chamadas = []

    def _run(cmd, **kwargs):
        chamadas.append(cmd)
        if "pg_restore" in cmd[0]:
            assert "--list" in cmd
            return _Proc(restore_rc, stdout=restore_stdout, stderr="toc inválido")
        Path(cmd[cmd.index("-f") + 1]).write_bytes(b"dump-valido")
        return _Proc(0)

    monkeypatch.setattr(backup_service.subprocess, "run", _run)
    # Disco da máquina de teste não pode decidir o resultado (limiares têm
    # teste próprio); aqui o volume tem espaço de sobra.
    monkeypatch.setattr(
        backup_service,
        "estado_disco",
        lambda caminho: {
            "total_bytes": 100 * GB,
            "livre_bytes": 50 * GB,
            "percentual_livre": 50.0,
            "nivel": "ok",
        },
    )
    return chamadas


# ------------------------------------------------------------------- disco


@pytest.mark.parametrize(
    ("total", "livre", "esperado"),
    [
        (100 * GB, 50 * GB, "ok"),
        (100 * GB, 20 * GB, "alerta"),  # <=20%
        (200 * GB, 9 * GB, "critico"),  # 4,5% <= 10%
        (100 * GB, 10 * GB, "critico"),  # <=10%
        (200 * GB, 4 * GB, "critico"),  # <5GB
        (200 * GB, 1 * GB, "bloqueio"),  # <2GB
    ],
)
def test_nivel_disco_limiares(total, livre, esperado):
    assert backup_service.nivel_disco(total, livre) == esperado


def test_nivel_disco_alerta_por_bytes_absolutos():
    # 9GB livres num volume de 40GB = 22,5% (>20%), mas <10GB -> alerta.
    assert backup_service.nivel_disco(40 * GB, 9 * GB) == "alerta"
    # 4,5GB em 40GB = 11,25% (>10%), mas <5GB -> crítico.
    assert backup_service.nivel_disco(40 * GB, int(4.5 * GB)) == "critico"


# ------------------------------------------------------------------ alertas


def test_alerta_backup_24_72h():
    agora = datetime(2026, 12, 31, 12, tzinfo=UTC)
    assert backup_service._alerta_backup(None, agora) == ("critico", None)
    nivel, idade = backup_service._alerta_backup(agora - timedelta(hours=12), agora)
    assert nivel == "ok" and idade == pytest.approx(12)
    nivel, _ = backup_service._alerta_backup(agora - timedelta(hours=30), agora)
    assert nivel == "alerta"
    nivel, _ = backup_service._alerta_backup(agora - timedelta(hours=80), agora)
    assert nivel == "critico"


def test_status_no_endpoint_backup(client, admin_token):
    h = auth(client, admin_token)
    _cfg(
        ultimo_backup_em=datetime.now(UTC) - timedelta(hours=30),
        ultimo_backup_ok=True,
    )
    dado = client.get("/v1/plataforma/backup", headers=h).json()["data"]
    assert dado["alerta_backup"] == "alerta"
    assert dado["idade_ultimo_backup_horas"] == pytest.approx(30, abs=0.1)
    assert dado["ultimo_backup_valido_em"] is not None
    assert dado["disco"]["nivel"] in {"ok", "alerta", "critico", "bloqueio"}


def test_status_sem_config_nunca_fez_backup(client, admin_token):
    h = auth(client, admin_token)
    resp = client.get("/v1/plataforma/backup", headers=h)
    assert resp.status_code == 200, resp.text
    dado = resp.json()["data"]
    assert dado["horario"] == "02:00"
    assert dado["alerta_backup"] == "critico"
    assert dado["idade_ultimo_backup_horas"] is None


# --------------------------------------------------------------- agendador


def test_deve_executar_agendado_horario_e_uma_vez_ao_dia():
    cfg = BackupConfig(filial_id=FILIAL, horario="02:00", retencao_dias=14)
    antes = datetime(2026, 12, 31, 4, 0, tzinfo=UTC)  # 01:00 local
    depois = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)  # 03:00 local
    assert backup_service.deve_executar_agendado(cfg, antes) is False
    assert backup_service.deve_executar_agendado(cfg, depois) is True
    # Backup válido hoje (local) não duplica.
    cfg.ultimo_backup_ok = True
    cfg.ultimo_backup_em = datetime(2026, 12, 31, 5, 30, tzinfo=UTC)
    assert backup_service.deve_executar_agendado(cfg, depois) is False
    # Ontem não bloqueia hoje.
    cfg.ultimo_backup_em = datetime(2026, 12, 30, 5, 30, tzinfo=UTC)
    assert backup_service.deve_executar_agendado(cfg, depois) is True
    # Falha recente espaça a nova tentativa (30 min).
    cfg.ultimo_backup_ok = False
    assert (
        backup_service.deve_executar_agendado(
            cfg, depois, ultima_tentativa=depois - timedelta(minutes=10)
        )
        is False
    )
    assert (
        backup_service.deve_executar_agendado(
            cfg, depois, ultima_tentativa=depois - timedelta(minutes=31)
        )
        is True
    )


def test_executar_agendados_dispara_e_nao_duplica(monkeypatch):
    _cfg(horario="02:00")
    chamadas = []

    def _fake(db, *, filial_id, usuario_id=None):
        chamadas.append((filial_id, usuario_id))
        return {"ok": True, "contingencia": False, "validado": True}

    monkeypatch.setattr(backup_service, "executar_backup", _fake)
    db = SessionLocal()
    try:
        agora = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
        assert len(backup_service.executar_agendados(db, agora=agora)) == 1
        # Mesmo ciclo de novo: espaçamento impede duplicar.
        assert backup_service.executar_agendados(db, agora=agora) == []
        assert chamadas == [(FILIAL, None)]
    finally:
        db.close()


def test_executar_agendados_semeia_config_padrao(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        backup_service,
        "executar_backup",
        lambda db, *, filial_id, usuario_id=None: (
            chamadas.append(filial_id)
            or {"ok": True, "contingencia": False, "validado": True}
        ),
    )
    db = SessionLocal()
    try:
        agora = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)  # 03:00 local > 02:00
        backup_service.executar_agendados(db, agora=agora)
        assert chamadas == [FILIAL]
        assert db.query(BackupConfig).count() == 1
    finally:
        db.close()


# ------------------------------------------------- execução/validação/etc.


def test_backup_contingencia_local_destino_rede_fora(monkeypatch, tmp_path):
    padrao = tmp_path / "padrao"
    padrao.mkdir()
    monkeypatch.setattr(backup_service, "destino_padrao", lambda: padrao)
    _cfg(destino=str(tmp_path / "rede-que-sumiu"))
    _mock_pg(monkeypatch, tmp_path)
    db = SessionLocal()
    try:
        resultado = backup_service.executar_backup(db, filial_id=FILIAL)
    finally:
        db.close()
    assert resultado["ok"] is True
    assert resultado["contingencia"] is True
    assert resultado["validado"] is True
    assert "contingência" in resultado["aviso"]
    arquivo = Path(resultado["caminho"])
    assert arquivo.parent == padrao and arquivo.exists()
    if os.name == "posix":
        assert stat.S_IMODE(arquivo.stat().st_mode) == 0o600


def test_backup_reprovado_pg_restore_list_nao_conta(monkeypatch, tmp_path):
    destino = tmp_path / "backups"
    destino.mkdir()
    _cfg(destino=str(destino))
    _mock_pg(monkeypatch, tmp_path, restore_rc=1, restore_stdout="")
    db = SessionLocal()
    try:
        resultado = backup_service.executar_backup(db, filial_id=FILIAL)
        cfg = db.query(BackupConfig).one()
        assert cfg.ultimo_backup_ok is False
    finally:
        db.close()
    assert resultado["ok"] is False
    assert resultado["caminho"] is None
    assert "integridade" in resultado["mensagem"]
    assert list(destino.glob("*.dump")) == []
    assert len(list(destino.glob("*.dump.invalido"))) == 1


def test_backup_sem_pg_restore_sinaliza_nao_validado(monkeypatch, tmp_path):
    destino = tmp_path / "backups"
    destino.mkdir()
    _cfg(destino=str(destino))

    def _binario(nome):
        return tmp_path / "sem_pg" / f"{nome}.exe"  # não existe

    monkeypatch.setattr(backup_service, "_binario", _binario)

    def _run(cmd, **kwargs):
        Path(cmd[cmd.index("-f") + 1]).write_bytes(b"dump")
        return _Proc(0)

    monkeypatch.setattr(backup_service.subprocess, "run", _run)
    monkeypatch.setattr(
        backup_service,
        "estado_disco",
        lambda caminho: {
            "total_bytes": 100 * GB,
            "livre_bytes": 50 * GB,
            "percentual_livre": 50.0,
            "nivel": "ok",
        },
    )
    db = SessionLocal()
    try:
        resultado = backup_service.executar_backup(db, filial_id=FILIAL)
    finally:
        db.close()
    assert resultado["ok"] is True
    assert resultado["validado"] is False
    assert "não executada" in resultado["aviso"]


def test_backup_bloqueado_sem_espaco(monkeypatch, tmp_path):
    destino = tmp_path / "backups"
    destino.mkdir()
    padrao = tmp_path / "padrao"
    padrao.mkdir()
    monkeypatch.setattr(backup_service, "destino_padrao", lambda: padrao)
    monkeypatch.setattr(
        backup_service,
        "estado_disco",
        lambda caminho: {
            "total_bytes": 100 * GB,
            "livre_bytes": 1 * GB,
            "percentual_livre": 1.0,
            "nivel": "bloqueio",
        },
    )
    _cfg(destino=str(destino))
    db = SessionLocal()
    try:
        resultado = backup_service.executar_backup(db, filial_id=FILIAL)
    finally:
        db.close()
    assert resultado["ok"] is False
    assert "2 GB" in resultado["mensagem"]


def test_configurar_destino_sem_escrita_rejeita(
    client, admin_token, monkeypatch, tmp_path
):
    destino = tmp_path / "backups"
    destino.mkdir()
    monkeypatch.setattr(
        backup_service,
        "_problema_destino",
        lambda d, criar, exigir_espaco=True: "sem escrita (teste)",
    )
    h = auth(client, admin_token)
    resp = client.put(
        "/v1/plataforma/backup", headers=h, json={"destino": str(destino)}
    )
    assert resp.status_code == 400


# ------------------------------------------------------------ modo leitura


def test_backup_manual_liberado_em_modo_leitura(
    client, admin_token, monkeypatch, tmp_path
):
    destino = tmp_path / "backups"
    destino.mkdir()
    _cfg(destino=str(destino))
    _mock_pg(monkeypatch, tmp_path)
    h = auth(client, admin_token)
    licensa_service.ESTADO["modo_leitura"] = True
    try:
        resp = client.post("/v1/plataforma/backup/executar", headers=h)
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["ok"] is True
        assert resp.json()["data"]["validado"] is True
        resp = client.post("/v1/plataforma/backup/rotacionar", headers=h)
        assert resp.status_code == 200, resp.text
        # O resto continua bloqueado: configurar backup é escrita comum.
        resp = client.put("/v1/plataforma/backup", headers=h, json={"horario": "03:00"})
        assert resp.status_code == 423
    finally:
        licensa_service.ESTADO["modo_leitura"] = False
