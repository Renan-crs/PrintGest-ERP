"""Sync Agent — envio do outbox ao Neon (PRD v3.3 §5.4/§5.5).

- Lê eventos **pendentes** de `evento_sync` em ordem de `seq`, em lotes.
- Envia ao banco consolidado no Neon usando um **role por filial** com RLS
  (RF-SC-02): a URL vem do cofre (`cofre_sync`) e a sessão faz
  `SET LOCAL app.filial_id` antes do INSERT.
- Idempotente: `uuid` é a chave no destino (`ON CONFLICT DO NOTHING`), então
  reenvio após falha não duplica (RF-SY-02).
- Marca como enviados **somente** os uuids efetivamente aceitos.
- Sem internet os eventos acumulam; ao voltar, o envio retoma sem perda.
- Backoff exponencial com jitter após falhas; nunca bloqueia a operação.

NOTA: nenhuma credencial é logada. O destino é validado (psycopg com SSL).
"""

from __future__ import annotations

import logging
import random
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import psycopg
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import cofre_sync
from app.core.config import settings
from app.models.core import Filial
from app.models.plataforma import EventoSync
from app.services import filial_service

# SQL de consolidação — executado no Neon com role da filial e RLS ativo.
# `set_config` aceita parâmetro (ao contrário de `SET LOCAL`, que exige
# literal e falharia com "syntax error at or near $1" no psycopg3).
# As duas instruções DEVEM ser executadas separadamente: psycopg3 usa
# prepared statements e rejeita múltiplos comandos numa só `execute()`.
_SET_FILIAL = "SELECT set_config('app.filial_id', %s::text, true)"
_INSERT = """
INSERT INTO consolidado.evento_sync
    (uuid, filial_id, entidade, entidade_id, operacao, payload, seq, criado_em)
VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s)
ON CONFLICT (uuid) DO NOTHING;
"""
# Bancos consolidados já provisionados com a coluna (script P1) recebem a
# empresa; os antigos seguem no INSERT acima (checado por conexão).
_INSERT_COM_EMPRESA = """
INSERT INTO consolidado.evento_sync
    (uuid, empresa_id, filial_id, entidade, entidade_id, operacao, payload, seq, criado_em)
VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
ON CONFLICT (uuid) DO NOTHING;
"""


def validar_url_consolidado(url: str) -> None:
    """Recusa downgrade de TLS e esquema estranho (nunca ecoa a URL).

    `sslmode` explícito diferente de require/verify-full é recusado: o
    chamador pode ter colado uma URL com `disable`/`prefer` achando que é
    "só um parâmetro" — a credencial do role iria em claro.
    """
    partes = urlsplit(url or "")
    if partes.scheme.split("+")[0] not in {"postgresql", "postgres"}:
        raise ValueError("A URL deve ser postgresql://… com TLS.")
    sslmode = parse_qs(partes.query).get("sslmode", [None])[0]
    if sslmode and sslmode.lower() not in {"require", "verify-full"}:
        raise ValueError(
            "sslmode explícito diferente de require/verify-full é recusado."
        )


class SyncNaoConfigurado(RuntimeError):
    """Nenhuma URL de consolidação cadastrada para a filial."""


def configurado(db: Session, filial_id: int) -> bool:
    # A URL consolidada é sempre por filial, guardada no cofre.
    return bool(cofre_sync.url(filial_id))


def _url_destino(filial_id: int) -> str:
    url = cofre_sync.url(filial_id)
    if not url:
        raise SyncNaoConfigurado("Consolidação não configurada para esta filial.")
    return url


logger = logging.getLogger(__name__)


def avisar_role_owner(conn) -> None:
    """Avisa (sem bloquear) se a URL do cofre for de role DONO do banco.

    O desenho é role mínimo por filial/t tenant; com owner, a RLS vira
    convenção (dono ignora policy sem FORCE). Não bloqueia para não quebrar
    instalações já provisionadas assim — o conserto é trocar a URL.
    """
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_user", ())
            linha = cur.fetchone()
    except Exception:  # noqa: BLE001 - aviso nunca pode derrubar a conexão
        return
    papel = str(linha[0]) if linha else ""
    if "owner" in papel.lower():
        logger.warning(
            "Consolidação conectando como papel de DONO (%s): use o role "
            "mínimo por filial/tenant guardado no cofre.",
            papel,
        )


def _conectar(url: str):
    # sslmode=require por padrão (RF-SC-01: só conexões de saída TLS).
    if "sslmode=" not in url:
        separador = "&" if "?" in url else "?"
        url = f"{url}{separador}sslmode=require"
    validar_url_consolidado(url)
    conn = psycopg.connect(url, connect_timeout=10, autocommit=False)
    avisar_role_owner(conn)
    return conn


def enviar_lote(
    db: Session,
    *,
    filial_id: int,
    eventos: list[EventoSync],
    conexao=None,
) -> dict:
    """Envia um lote. `conexao` é injetável nos testes (psycopg compatível)."""
    if not eventos:
        return {"enviados": 0, "erro": None}
    url = _url_destino(filial_id)
    dono = conexao is None
    conn = conexao or _conectar(url)
    aceitos: list[str] = []
    erro: str | None = None
    filial_obj = db.get(Filial, filial_id)
    empresa_id = filial_obj.empresa_id if filial_obj is not None else None
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'consolidado' "
                "AND table_name = 'evento_sync' AND column_name = 'empresa_id'",
                (),
            )
            tem_empresa = cur.fetchone() is not None
            # is_local=True → vigente só nesta transação (equivale ao SET LOCAL).
            cur.execute(_SET_FILIAL, (str(filial_id),))
            for ev in eventos:
                # Re-whitelist no upload: linha legado pré-P1 (ou inserida
                # direto no banco) não pode levar campo fora da lista ao Neon.
                payload_json = __import__("json").dumps(
                    filial_service.payload_sincronizavel(ev.entidade, ev.payload),
                    ensure_ascii=False,
                )
                if tem_empresa:
                    cur.execute(
                        _INSERT_COM_EMPRESA,
                        (
                            ev.uuid,
                            empresa_id,
                            filial_id,
                            ev.entidade,
                            ev.entidade_id,
                            ev.operacao,
                            payload_json,
                            ev.seq,
                            ev.criado_em,
                        ),
                    )
                else:
                    cur.execute(
                        _INSERT,
                        (
                            ev.uuid,
                            filial_id,
                            ev.entidade,
                            ev.entidade_id,
                            ev.operacao,
                            payload_json,
                            ev.seq,
                            ev.criado_em,
                        ),
                    )
                aceitos.append(ev.uuid)
        conn.commit()
    except Exception as exc:  # psycopg/rede, não expor senha
        if dono:
            conn.rollback()
        # Causa raiz (rede/psycopg) com stack no log; a UI recebe só o tipo.
        logger.exception("Falha no envio de eventos ao banco de consolidação")
        erro = f"Falha no envio: {type(exc).__name__}."
        aceitos = []
    finally:
        if dono:
            conn.close()

    if aceitos:
        filial_service.marcar_enviados(db, filial_id=filial_id, uuids=aceitos)
    return {"enviados": len(aceitos), "erro": erro}


def sincronizar(db: Session, *, filial_id: int, conexao=None) -> dict:
    """Executa um ciclo: lê pendentes, envia e marca. Nunca lança para o loop."""
    if not configurado(db, filial_id):
        return {"ok": False, "motivo": "nao_configurado", "enviados": 0}
    pendentes, _ = filial_service.eventos(
        db, filial_id=filial_id, pendentes=True, limit=settings.sync_lote
    )
    if not pendentes:
        return {"ok": True, "motivo": "sem_pendencias", "enviados": 0}
    resultado = enviar_lote(db, filial_id=filial_id, eventos=pendentes, conexao=conexao)
    return {
        "ok": resultado["erro"] is None,
        "motivo": resultado["erro"] or "ok",
        "enviados": resultado["enviados"],
    }


def backoff(falhas: int) -> float:
    """Segundos até a próxima tentativa, com jitter ±%."""
    valores = [
        int(v) for v in settings.sync_backoff_segundos.split(",") if v.strip().isdigit()
    ] or [60, 300, 900, 3600]
    base = valores[min(falhas, len(valores) - 1)]
    jitter = max(0, settings.sync_jitter_percentual) / 100.0
    return base * (1 + random.uniform(-jitter, jitter))


def registrar_url(db: Session, *, filial_id: int, url: str | None) -> dict:
    """Configura a URL por filial (Admin). Nunca devolve a URL em claro."""
    if url:
        try:
            validar_url_consolidado(url)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    cofre_sync.definir_url(filial_id, url)
    return {
        "filial_id": filial_id,
        "configurado": bool(url),
        "url_mascarada": ("***" + url[-8:]) if url else None,
    }


def estado(db: Session, *, filial_id: int) -> dict:
    info = filial_service.defasagem(db, filial_id=filial_id)
    return {
        **info,
        "configurado": configurado(db, filial_id),
        "intervalo_segundos": settings.sync_intervalo_segundos,
        "ultima_verificacao": datetime.now(UTC),
    }
