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
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import psycopg
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import cofre_sync
from app.core.config import settings
from app.models.core import Filial
from app.models.plataforma import EventoSync, LicencaEvento, SyncDeadLetter
from app.services import filial_service, tenants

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


# AUD-05 (RF-SY-22..24): retry por evento 1/2/5/15/30/60 min; erro
# permanente ou tentativas esgotadas vai para a DLQ persistente.
BACKOFF_MINUTOS = (1, 2, 5, 15, 30, 60)
MAX_TENTATIVAS = len(BACKOFF_MINUTOS) + 1  # inicial + 6 retries


def classificar_erro(exc: Exception) -> str:
    """permanente | transitorio, pelo SQLSTATE quando houver.

    Permanente: dado inválido (22), integridade (23), sintaxe/objeto
    inexistente (42), auth (28) e feature não suportada (0A) — repetir
    sem corrigir a causa só queima tentativas. Transitório: rede,
    conexão (08), recursos (53), intervenção do operador (57), sistema
    (58), lock/serialização (55/40001/40P01) e qualquer erro sem código
    conhecido (ex.: queda de conexão) — o default seguro é tentar de novo.
    """
    codigo = str(getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None) or "")
    if codigo in {"40001", "40P01"}:
        return "transitorio"
    if codigo[:2] in {"22", "23", "42", "28", "0A"}:
        return "permanente"
    return "transitorio"


# Queda de internet não é culpa do evento: falha de rede não consome
# tentativa nem manda para a DLQ (premissa offline do produto). O evento
# espera a conexão voltar e drena sozinho, em ordem.
PREFIXO_ERRO_REDE = "rede: "
ESPERA_REDE_MINUTOS = 10


def eh_falha_rede(exc: Exception) -> bool:
    """True só para falha de conexão/DNS/timeout, nunca p/ erro do servidor.

    SQLSTATE presente manda: classe 08 (connection exception) e
    57P01/57P02/57P03 (servidor encerrando/indisponível) são rede;
    qualquer outro código é resposta do Postgres e segue a
    classificação permanente/transitório do AUD-05. Sem código, só
    tipos de rede do Python/psycopg contam.
    """
    codigo = str(getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None) or "")
    if codigo:
        return codigo[:2] == "08" or codigo in {"57P01", "57P02", "57P03"}
    return isinstance(
        exc, (ConnectionError, TimeoutError, OSError, psycopg.OperationalError)
    )


def _registrar_falha(
    db: Session, *, filial_id: int, evento: EventoSync, exc: Exception
) -> str:
    """Aplica espera/retry/DLQ a UM evento. Sem commit.

    Devolve 'aguardando_conexao' (rede: tentativa NÃO consumida),
    'retry' ou 'dlq'.
    """
    if eh_falha_rede(exc):
        evento.status = "pendente"
        evento.ultimo_erro = f"{PREFIXO_ERRO_REDE}{type(exc).__name__}: {exc}"[:500]
        evento.proxima_tentativa_em = datetime.now(UTC) + timedelta(
            minutes=ESPERA_REDE_MINUTOS
        )
        return "aguardando_conexao"
    classificacao = classificar_erro(exc)
    evento.tentativas = int(evento.tentativas or 0) + 1
    evento.ultimo_erro = f"{type(exc).__name__}: {exc}"[:500]
    if classificacao == "permanente" or evento.tentativas >= MAX_TENTATIVAS:
        motivo = (
            "erro permanente"
            if classificacao == "permanente"
            else "tentativas esgotadas"
        )
        existente = (
            db.query(SyncDeadLetter)
            .filter(SyncDeadLetter.evento_uuid == evento.uuid)
            .first()
        )
        dados = {
            "filial_id": evento.filial_id,
            "seq": evento.seq,
            "entidade": evento.entidade,
            "entidade_id": evento.entidade_id,
            "operacao": evento.operacao,
            # Payload já filtrado pela whitelist — DLQ nunca guarda segredo.
            "payload": filial_service.payload_sincronizavel(
                evento.entidade, evento.payload
            ),
            "schema_version": evento.schema_version or 1,
            "correlation_id": evento.correlation_id,
            "classificacao": (
                "permanente"
                if classificacao == "permanente"
                else "tentativas_esgotadas"
            ),
            "motivo": f"{motivo}: {evento.ultimo_erro}"[:1000],
            "tentativas": evento.tentativas,
            "status": "pendente",
            "evento_criado_em": evento.criado_em,
            "movido_em": datetime.now(UTC),
            "reprocessado_em": None,
            "reprocessado_por": None,
        }
        if existente is None:
            db.add(SyncDeadLetter(evento_uuid=evento.uuid, **dados))
        else:
            for chave, valor in dados.items():
                setattr(existente, chave, valor)
        evento.status = "dlq"
        evento.proxima_tentativa_em = None
        logger.error(
            "sync DLQ filial=%s seq=%s uuid=%s motivo=%s",
            filial_id,
            evento.seq,
            evento.uuid,
            motivo,
        )
        return "dlq"
    minutos = BACKOFF_MINUTOS[min(evento.tentativas - 1, len(BACKOFF_MINUTOS) - 1)]
    evento.status = "pendente"
    evento.proxima_tentativa_em = datetime.now(UTC) + timedelta(minutes=minutos)
    return "retry"


def _auditar(db: Session, *, tipo: str, detalhe: dict, correlation_id=None) -> None:
    """Trilha de replay/reprocessamento (sem segredo) no log de eventos."""
    db.add(
        LicencaEvento(
            em=datetime.now(UTC),
            tipo=tipo[:40],
            correlation_id=(correlation_id or "")[:64] or None,
            detalhe=detalhe,
        )
    )


def listar_dlq(
    db: Session, *, filial_id: int, limit: int = 50, offset: int = 0
) -> tuple[list[SyncDeadLetter], int]:
    gravacao = tenants.filial_de_gravacao(db, filial_id)
    query = db.query(SyncDeadLetter).filter(SyncDeadLetter.filial_id == gravacao)
    total = query.count()
    linhas = (
        query.order_by(SyncDeadLetter.movido_em.desc(), SyncDeadLetter.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    return linhas, total


def reprocessar_dlq(
    db: Session, *, filial_id: int, dlq_id: int, usuario_id: int
) -> dict:
    """Reenfileira um item da DLQ (auditado, idempotente pelo uuid).

    Repetir o reprocessamento não duplica: item já reprocessado (ou
    evento já enviado) devolve o estado atual sem nova escrita.
    """
    gravacao = tenants.filial_de_gravacao(db, filial_id)
    item = (
        db.query(SyncDeadLetter)
        .filter(SyncDeadLetter.id == dlq_id, SyncDeadLetter.filial_id == gravacao)
        .first()
    )
    if item is None:
        raise HTTPException(404, "Item de DLQ não encontrado.")
    evento = db.query(EventoSync).filter(EventoSync.uuid == item.evento_uuid).first()
    if item.status == "reprocessado" or (
        evento is not None and evento.status == "enviado"
    ):
        return {"id": item.id, "status": item.status, "reenfileirado": False}
    if evento is None:
        # Evento original sumiu (ex.: restore parcial): recria a partir da
        # DLQ com o MESMO uuid/seq — o consolidado deduplica pelo uuid.
        evento = EventoSync(
            uuid=item.evento_uuid,
            filial_id=item.filial_id,
            entidade=item.entidade,
            entidade_id=item.entidade_id,
            operacao=item.operacao,
            payload=item.payload,
            seq=item.seq,
            criado_em=item.evento_criado_em or datetime.now(UTC),
            schema_version=item.schema_version or 1,
            correlation_id=item.correlation_id,
        )
        db.add(evento)
    evento.status = "pendente"
    evento.enviado_em = None
    evento.tentativas = 0
    evento.ultimo_erro = None
    evento.proxima_tentativa_em = None
    item.status = "reprocessado"
    item.reprocessado_em = datetime.now(UTC)
    item.reprocessado_por = usuario_id
    _auditar(
        db,
        tipo="sync_dlq_reprocessado",
        correlation_id=item.correlation_id,
        detalhe={
            "dlq_id": item.id,
            "evento_uuid": item.evento_uuid,
            "seq": item.seq,
            "usuario_id": usuario_id,
        },
    )
    filial_service.atualizar_cursor(db, filial_id=filial_id)
    db.commit()
    return {"id": item.id, "status": item.status, "reenfileirado": True}


def replay_intervalo(
    db: Session,
    *,
    filial_id: int,
    seq_inicio: int,
    seq_fim: int,
    usuario_id: int,
) -> dict:
    """Replay idempotente por intervalo de seq (RF-SY-31..36).

    Reenfileira eventos do intervalo (enviados voltam a pendente — o
    consolidado deduplica pelo uuid; DLQ do intervalo é reprocessada).
    Auditado; repetir o replay não duplica nada no destino.
    """
    if seq_inicio < 1 or seq_fim < seq_inicio:
        raise HTTPException(400, "Intervalo de seq inválido.")
    gravacao = tenants.filial_de_gravacao(db, filial_id)
    eventos = (
        db.query(EventoSync)
        .filter(
            EventoSync.filial_id == gravacao,
            EventoSync.seq >= seq_inicio,
            EventoSync.seq <= seq_fim,
        )
        .order_by(EventoSync.seq)
        .all()
    )
    for evento in eventos:
        evento.status = "pendente"
        evento.enviado_em = None
        evento.tentativas = 0
        evento.ultimo_erro = None
        evento.proxima_tentativa_em = None
    itens_dlq = (
        db.query(SyncDeadLetter)
        .filter(
            SyncDeadLetter.filial_id == gravacao,
            SyncDeadLetter.seq >= seq_inicio,
            SyncDeadLetter.seq <= seq_fim,
            SyncDeadLetter.status == "pendente",
        )
        .all()
    )
    for item in itens_dlq:
        item.status = "reprocessado"
        item.reprocessado_em = datetime.now(UTC)
        item.reprocessado_por = usuario_id
    _auditar(
        db,
        tipo="sync_replay_intervalo",
        detalhe={
            "filial_id": gravacao,
            "seq_inicio": seq_inicio,
            "seq_fim": seq_fim,
            "eventos": len(eventos),
            "dlq": len(itens_dlq),
            "usuario_id": usuario_id,
        },
    )
    filial_service.atualizar_cursor(db, filial_id=filial_id)
    db.commit()
    return {
        "seq_inicio": seq_inicio,
        "seq_fim": seq_fim,
        "reenfileirados": len(eventos),
        "dlq_reprocessados": len(itens_dlq),
    }


def enviar_lote(
    db: Session,
    *,
    filial_id: int,
    eventos: list[EventoSync],
    conexao=None,
) -> dict:
    """Envia um lote com retry/DLQ POR EVENTO (AUD-05).

    Cada INSERT roda sob SAVEPOINT no destino: um evento venenoso
    (permanente) vai para a DLQ sem derrubar os vizinhos do lote, e
    falha transitória agenda a próxima tentativa com backoff
    1/2/5/15/30/60 min. Falha de conexão/transação inteira aplica a
    mesma classificação a todos os eventos do lote. `conexao` é
    injetável nos testes (psycopg compatível).
    """
    if not eventos:
        return {"enviados": 0, "erro": None, "retry": 0, "dlq": 0}
    url = _url_destino(filial_id)
    dono = conexao is None
    try:
        conn = conexao or _conectar(url)
    except Exception as exc:
        if not eh_falha_rede(exc):
            raise  # auth/config: comportamento anterior, não mascarar como rede
        logger.warning("Sync sem conexão com o consolidado: %s", type(exc).__name__)
        aguardando = 0
        for ev in eventos:
            if (
                _registrar_falha(db, filial_id=filial_id, evento=ev, exc=exc)
                == "aguardando_conexao"
            ):
                aguardando += 1
        db.commit()
        return {
            "enviados": 0,
            "erro": "Sem conexão com o consolidado; eventos aguardando a rede voltar.",
            "retry": 0,
            "dlq": 0,
            "aguardando_conexao": aguardando,
        }
    aceitos: list[str] = []
    falhas: list[tuple[EventoSync, Exception]] = []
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
                params = (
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
                    )
                    if tem_empresa
                    else (
                        ev.uuid,
                        filial_id,
                        ev.entidade,
                        ev.entidade_id,
                        ev.operacao,
                        payload_json,
                        ev.seq,
                        ev.criado_em,
                    )
                )
                try:
                    cur.execute("SAVEPOINT sync_evento", ())
                    cur.execute(_INSERT_COM_EMPRESA if tem_empresa else _INSERT, params)
                    cur.execute("RELEASE SAVEPOINT sync_evento", ())
                    aceitos.append(ev.uuid)
                except Exception as exc_evento:  # noqa: BLE001
                    try:
                        cur.execute("ROLLBACK TO SAVEPOINT sync_evento", ())
                        cur.execute("RELEASE SAVEPOINT sync_evento", ())
                    except Exception:  # noqa: BLE001 - conexão morta: lote todo
                        raise exc_evento from None
                    falhas.append((ev, exc_evento))
        conn.commit()
    except Exception as exc:  # psycopg/rede, não expor senha
        if dono:
            conn.rollback()
        # Causa raiz (rede/psycopg) com stack no log; a UI recebe só o tipo.
        logger.exception("Falha no envio de eventos ao banco de consolidação")
        erro = f"Falha no envio: {type(exc).__name__}."
        # Transação do destino não confirmou: nenhum aceito é marcado e
        # todos os eventos do lote recebem retry/DLQ pela classificação.
        aceitos = []
        ja = {id(ev) for ev, _ in falhas}
        falhas += [(ev, exc) for ev in eventos if id(ev) not in ja]
    finally:
        if dono:
            conn.close()

    retry = dlq = aguardando = 0
    for ev, exc_falha in falhas:
        resultado_falha = _registrar_falha(
            db, filial_id=filial_id, evento=ev, exc=exc_falha
        )
        if resultado_falha == "dlq":
            dlq += 1
        elif resultado_falha == "aguardando_conexao":
            aguardando += 1
        else:
            retry += 1
    if falhas:
        filial_service.atualizar_cursor(db, filial_id=filial_id)
        db.commit()
    if aceitos:
        filial_service.marcar_enviados(db, filial_id=filial_id, uuids=aceitos)
    if aguardando and not retry and not dlq:
        # Só rede: não é falha do evento, é espera — sem alarmar como DLQ.
        erro = "Sem conexão com o consolidado; eventos aguardando a rede voltar."
    elif falhas and erro is None:
        erro = f"{len(falhas)} evento(s) com falha ({dlq} para DLQ)."
    return {
        "enviados": len(aceitos),
        "erro": erro,
        "retry": retry,
        "dlq": dlq,
        "aguardando_conexao": aguardando,
    }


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
        "retry": resultado.get("retry", 0),
        "dlq": resultado.get("dlq", 0),
        "aguardando_conexao": resultado.get("aguardando_conexao", 0),
    }


def backoff(falhas: int) -> float:
    """Segundos até a próxima tentativa, com jitter ±%."""
    valores = [
        int(v) for v in settings.sync_backoff_segundos.split(",") if v.strip().isdigit()
    ] or [60, 120, 300, 900, 1800, 3600]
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
