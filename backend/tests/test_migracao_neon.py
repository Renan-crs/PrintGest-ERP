"""Migração assistida Neon operacional → PostgreSQL embarcado (suporte).

Sem rede nem pg_dump reais: `_executar`/`_verificar_destino` são dublês.
O ponto é a ordem segura (segurança → recria → migrations → copia → verifica →
só então o `.env`) e as recusas (sem confirmar, API no ar, origem loopback).
"""

from __future__ import annotations

import pytest

from app.core import migracao_neon
from app.core.config import settings

NEON = (
    "postgresql+psycopg://neondb_owner:dummy@ep-x.us-east-2.aws.neon.tech/neondb"
    "?sslmode=require"
)
LOCAL = "postgresql+psycopg://printgest:printgest@127.0.0.1:5432/printgest"


@pytest.fixture(autouse=True)
def _ambiente_limpo(monkeypatch):
    monkeypatch.setattr(settings, "database_url", NEON)
    monkeypatch.setattr(settings, "empresa_cnpj", "")
    monkeypatch.delenv("PRINTGEST_NEON_URL_ORIGEM", raising=False)


def _bin(tmp_path):
    pasta = tmp_path / "pgsql" / "bin"
    pasta.mkdir(parents=True)
    for nome in ("pg_dump.exe", "pg_restore.exe", "psql.exe"):
        (pasta / nome).write_text("", encoding="utf-8")
    return pasta


def _falso_executar(registro):
    def executar(etapa, comando, segredos=()):
        registro.append((etapa, [str(c) for c in comando]))
        texto = " ".join(str(c) for c in comando)
        if "pg_dump.exe" in texto:
            alvo = comando[comando.index("-f") + 1]
            from pathlib import Path as _P

            _P(str(alvo)).write_bytes(b"dump-falso")
        if "SELECT 1 FROM pg_database" in texto:
            return "1"
        return ""

    return executar


def _preparar(monkeypatch, tmp_path, registro, *, falhar=False):
    _bin(tmp_path)
    monkeypatch.setattr(migracao_neon, "raiz_do_postgres", lambda: tmp_path)
    monkeypatch.setattr(migracao_neon, "_porta_api_em_uso", lambda: False)
    monkeypatch.setattr(migracao_neon, "garantir_postgres", lambda url=None: None)
    monkeypatch.setattr(migracao_neon, "_executar", _falso_executar(registro))

    def _migrations(destino_driver):
        registro.append(("migrations destino", [destino_driver]))

    def _copia(origem_cli, destino_cli):
        registro.append(("copia neon", []))
        if falhar:
            raise migracao_neon.MigracaoNeonError("copia falhou (teste)")
        return {"tabelas": 2, "linhas": 10}

    monkeypatch.setattr(migracao_neon, "_aplicar_migrations_destino", _migrations)
    monkeypatch.setattr(migracao_neon, "_copiar_neon_para_local", _copia)
    monkeypatch.setattr(
        migracao_neon,
        "_verificar_destino",
        lambda url, cnpj, conexao=None: {
            "empresa_localizada": True,
            "filiais": 1,
            "usuarios": 3,
            "usuarios_com_senha": 3,
        },
    )


def test_resolver_origem_usa_url_vigente_nao_loopback_e_exige_fora_do_loopback(
    monkeypatch,
):
    assert migracao_neon.resolver_origem().startswith(
        "postgresql://neondb_owner:dummy@ep-x"
    )
    monkeypatch.setattr(settings, "database_url", LOCAL)
    with pytest.raises(migracao_neon.MigracaoNeonError, match="loopback"):
        migracao_neon.resolver_origem()


def test_destino_canonico_quando_vigente_e_neon():
    assert migracao_neon.resolver_destino() == migracao_neon.URL_LOCAL_CANONICA


def test_atualizar_env_preserva_demais_chaves(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "PRINTGEST_DATABASE_URL=postgresql+psycopg://x@neon/neondb\n"
        "PRINTGEST_NEON_URL_ORIGEM=postgresql://nao-deve-ficar\n"
        "OUTRA_CHAVE=manter\nPRINTGEST_EMPRESA_CNPJ=\n",
        encoding="utf-8",
    )
    inode_antes = env.stat().st_ino
    migracao_neon.atualizar_env(env, LOCAL, "32667694000101")
    texto = env.read_text(encoding="utf-8")
    assert f"PRINTGEST_DATABASE_URL={LOCAL}" in texto
    assert "PRINTGEST_PG_EMBARCADO=true" in texto
    assert "PRINTGEST_EMPRESA_CNPJ=32667694000101" in texto
    assert "OUTRA_CHAVE=manter" in texto
    # Mesma escrita in-place (ACL do instalador preservada) e origem removida.
    assert env.stat().st_ino == inode_antes
    assert "PRINTGEST_NEON_URL_ORIGEM" not in texto
    assert not (env.parent / ".env.migracao.tmp").exists()


def test_recusa_sem_confirmar_e_com_api_no_ar(tmp_path, monkeypatch):
    registro: list = []
    _preparar(monkeypatch, tmp_path, registro)
    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    monkeypatch.setattr(settings, "empresa_cnpj", "32667694000101")

    with pytest.raises(migracao_neon.MigracaoNeonError, match="confirmar"):
        migracao_neon.migrar_neon_para_local(caminho_env=env, confirmar=False)

    monkeypatch.setattr(migracao_neon, "_porta_api_em_uso", lambda: True)
    with pytest.raises(migracao_neon.MigracaoNeonError, match="em uso"):
        migracao_neon.migrar_neon_para_local(caminho_env=env, confirmar=True)


def test_fluxo_seguro_copia_verifica_e_so_entao_env(tmp_path, monkeypatch):
    registro: list = []
    _preparar(monkeypatch, tmp_path, registro)
    env = tmp_path / ".env"
    env.write_text("PRINTGEST_DATABASE_URL=antigo\n", encoding="utf-8")

    resultado = migracao_neon.migrar_neon_para_local(
        caminho_env=env,
        cnpj_explicito="32.667.694/0001-01",
        confirmar=True,
    )
    assert resultado["ok"] is True
    assert resultado["cnpj"] == "32667694000101"
    assert resultado["verificacao"]["usuarios"] == 3
    assert resultado["dump_seguranca_local"] is not None

    etapas = [etapa for etapa, _ in registro]
    texto_geral = " ".join(" ".join(cmd) for _, cmd in registro)
    # dump de segurança ANTES do DROP; migrations+copia DEPOIS do CREATE.
    assert etapas.index("dump de segurança do banco local atual") < next(
        i for i, e in enumerate(etapas) if e.startswith("psql (drop")
    )
    assert next(i for i, e in enumerate(etapas) if e.startswith("psql (create")) < next(
        i for i, e in enumerate(etapas) if e == "copia neon"
    )
    assert etapas.index("migrations destino") < etapas.index("copia neon")
    assert resultado["copia"] == {"tabelas": 2, "linhas": 10}
    # O dump de segurança local continua sendo pg_dump do schema public.
    assert "--schema=public" in texto_geral
    # .env só foi reescrito ao fim, já com URL local + CNPJ normalizado.
    texto_env = env.read_text(encoding="utf-8")
    assert f"PRINTGEST_DATABASE_URL={LOCAL}" in texto_env
    assert "PRINTGEST_EMPRESA_CNPJ=32667694000101" in texto_env


def test_falha_na_copia_faz_rollback_e_nao_toca_o_env(tmp_path, monkeypatch):
    registro: list = []
    _preparar(monkeypatch, tmp_path, registro, falhar=True)
    env = tmp_path / ".env"
    env.write_text("PRINTGEST_DATABASE_URL=antigo\n", encoding="utf-8")

    with pytest.raises(
        migracao_neon.MigracaoNeonError, match="restaurado do dump de segurança"
    ):
        migracao_neon.migrar_neon_para_local(
            caminho_env=env, cnpj_explicito="32667694000101", confirmar=True
        )
    etapas = [e for e, _ in registro]
    assert any(e.startswith("rollback para o dump de segurança") for e in etapas)
    assert env.read_text(encoding="utf-8") == "PRINTGEST_DATABASE_URL=antigo\n"
