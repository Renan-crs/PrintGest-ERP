"""Filiais e outbox de sincronização (PRD v3.3 §5).

A licença é por servidor: `filial.instalacao_id` e `filial.papel` são gravados
na ativação (o papel vem do RedGest — RF-FL-07). Toda escrita relevante gera
um `evento_sync` na mesma transação da chamada (RF-SY-01); `uuid` é a chave de
idempotência e `seq` ordena a fila por filial.

NOTA DE ESCOPO: a consolidação real (Sync Agent → Neon com RLS) depende de
infraestrutura/credenciais por filial e é a próxima fase. Aqui entregamos a
fundação — outbox persistente, fila consultável e metadados de instalação.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import cnpj as cnpj_util
from app.models.core import Filial
from app.models.plataforma import EventoSync, SyncDeadLetter, SyncEstadoFilial
from app.services import tenants

PAPEL_MATRIZ = "MATRIZ"
PAPEL_FILIAL = "FILIAL"

logger = logging.getLogger(__name__)

# P1 whitelist: só estes campos de cada entidade podem sair no payload ao
# Neon (o consolidado é outro banco/projeto — segredo nenhum trafega nele).
# Entidade fora da lista grava payload vazio; campo fora da lista é removido.
CAMPOS_SINC = {
    "cliente": {"id", "nome_razao", "cpf_cnpj", "tipo_pessoa"},
    "mestre:produto": {
        "chave",
        "id",
        "nome",
        "tipo_produto",
        "preco_venda",
        "uuid",
        "operacao",
        "gerado_por",
    },
    "mestre:fornecedor": {"chave", "id", "nome", "nome_razao", "preco_venda"},
    "venda_balcao": {
        "numero",
        "valor_total",
        "forma_pagamento",
        "data_venda",
        "status",
        "motivo_cancelamento",
    },
    "filial": {"nome", "ativa", "instalacao_id", "empresa_id"},
}


def payload_sincronizavel(entidade: str, payload: dict | None) -> dict:
    """Whitelist aplicada na gravação E, de novo, no upload (linhas legadas
    pré-whitelist não podem vazar campo fora da lista para o Neon)."""
    permitidos = CAMPOS_SINC.get(entidade)
    if permitidos is None:
        logger.warning(
            "Evento de sync de entidade desconhecida '%s' gravado sem payload.",
            entidade,
        )
        return {}
    filtrado = {k: v for k, v in (payload or {}).items() if k in permitidos}
    if len(filtrado) != len(payload or {}):
        logger.warning(
            "Payload do evento '%s' teve campos fora da whitelist removidos.",
            entidade,
        )
    return filtrado


def _tipo_de_estabelecimento(filial: Filial) -> dict:
    """Receita (CNPJ) — NÃO confundir com `papel` (instalação)."""
    cnpj = filial.cnpj or (filial.empresa.cnpj if filial.empresa else "")
    classificacao = cnpj_util.classificar_estabelecimento(cnpj or "")
    return {
        "tipo_estabelecimento": classificacao.tipo,
        "fonte_tipo_estabelecimento": classificacao.fonte,
    }


def _filial(db: Session, filial_id: int) -> Filial:
    filial = db.get(Filial, filial_id)
    if filial is None:
        raise HTTPException(404, "Filial não encontrada.")
    return filial


def listar(db: Session, *, filial_id: int | None) -> list[dict]:
    """Filiais do MESMO inquilino (nunca de outra empresa).

    A instalação serve UM inquilino: com CNPJ configurado, a lista é a das
    filiais da empresa desse CNPJ — mesmo que o usuário venha de outra filial.
    Sem CNPJ (single-tenant legado), é a lista da empresa da filial atual.

    Gestor/matriz (`filial_id` NULO): a referência é a MATRIZ do próprio
    inquilino (sem matriz, a lista fica vazia — nunca a de outra empresa).
    """
    if tenants.inquilino_configurado():
        empresa_id = tenants.empresa_id_do_tenant(db)
        if empresa_id is None:
            return []
        atual_id = (
            filial_id if filial_id is not None else tenants.filial_matriz_do_tenant(db)
        )
    else:
        atual_id = tenants.filial_de_gravacao(db, filial_id)
        if atual_id is None:
            return []
        empresa_id = _filial(db, atual_id).empresa_id
    linhas = (
        db.query(Filial)
        .filter(Filial.empresa_id == empresa_id)
        .order_by(Filial.id)
        .all()
    )
    return [
        {
            "id": f.id,
            "empresa_id": f.empresa_id,
            "nome": f.nome,
            "cnpj": f.cnpj,
            "instalacao_id": f.instalacao_id,
            "papel": f.papel,
            "ativa": f.ativa,
            "criada_em": f.created_at,
            "_local": f.id == atual_id,
            **_tipo_de_estabelecimento(f),
        }
        for f in linhas
    ]


def atualizar(db: Session, *, filial_id: int, dados: dict, usuario_id: int) -> dict:
    filial = _filial(db, filial_id)
    if "papel" in dados and dados["papel"] is not None:
        papel = str(dados["papel"]).strip().upper()
        if papel not in (PAPEL_MATRIZ, PAPEL_FILIAL):
            raise HTTPException(400, "papel deve ser MATRIZ ou FILIAL.")
        # PAPEL DA INSTALAÇÃO (não é o tipo de estabelecimento da Receita):
        # o servidor que guarda os mestres não pode ser rebaixado e a empresa
        # não pode ter duas matrizes. O CNPJ NÃO participa desta decisão.
        if filial.papel == PAPEL_MATRIZ and papel == PAPEL_FILIAL:
            raise HTTPException(400, "A matriz não pode ser rebaixada a filial.")
        if papel == PAPEL_MATRIZ and filial.papel != PAPEL_MATRIZ:
            outra_matriz = (
                db.query(Filial)
                .filter(
                    Filial.empresa_id == filial.empresa_id,
                    Filial.papel == PAPEL_MATRIZ,
                    Filial.id != filial.id,
                )
                .first()
            )
            if outra_matriz is not None:
                raise HTTPException(400, "Já existe uma matriz nesta empresa.")
        dados["papel"] = papel
    for chave, valor in dados.items():
        if valor is not None:
            setattr(filial, chave, valor)
    registrar_evento(
        db,
        filial_id=filial_id,
        entidade="filial",
        entidade_id=filial.id,
        operacao="ATUALIZAR",
        payload={k: v for k, v in dados.items() if k != "papel"},
    )
    db.commit()
    db.refresh(filial)
    return {
        "id": filial.id,
        "empresa_id": filial.empresa_id,
        "nome": filial.nome,
        "cnpj": filial.cnpj,
        "instalacao_id": filial.instalacao_id,
        "papel": filial.papel,
        "ativa": filial.ativa,
        "criada_em": filial.created_at,
        **_tipo_de_estabelecimento(filial),
    }


def vincular_instalacao(
    db: Session, *, filial_id: int, instalacao_id: str, papel: str
) -> None:
    """Usado pela ativação (RF-FL-08) — semeldição via API aberta."""
    filial = _filial(db, filial_id)
    filial.instalacao_id = instalacao_id
    filial.papel = papel
    db.commit()


def _estado_filial(db: Session, filial_id: int, *, travar: bool = False):
    """Linha contador/cursor da filial, semeada do max(seq) existente.

    Com `travar=True`, SELECT ... FOR UPDATE serializa emissões
    concorrentes na linha (AUD-05/RF-SY-10) — o max(seq)+1 antigo tinha
    corrida e gerava seq duplicado sob concorrência.
    """
    consulta = db.query(SyncEstadoFilial).filter(
        SyncEstadoFilial.filial_id == filial_id
    )
    if travar:
        consulta = consulta.with_for_update()
    estado = consulta.first()
    if estado is not None:
        return estado
    atual = (
        db.query(func.coalesce(func.max(EventoSync.seq), 0))
        .filter(EventoSync.filial_id == filial_id)
        .scalar()
    )
    estado = SyncEstadoFilial(
        filial_id=filial_id,
        ultimo_seq_emitido=int(atual or 0),
        cursor_seq=0,
    )
    try:
        with db.begin_nested():
            db.add(estado)
            db.flush()
    except IntegrityError:
        # Outra transação semeou primeiro: relê travando a linha dela.
        consulta = db.query(SyncEstadoFilial).filter(
            SyncEstadoFilial.filial_id == filial_id
        )
        if travar:
            consulta = consulta.with_for_update()
        estado = consulta.first()
    return estado


def _proximo_seq(db: Session, filial_id: int) -> int:
    estado = _estado_filial(db, filial_id, travar=True)
    estado.ultimo_seq_emitido = int(estado.ultimo_seq_emitido or 0) + 1
    estado.atualizado_em = datetime.now(UTC)
    db.flush()
    return int(estado.ultimo_seq_emitido)


def atualizar_cursor(db: Session, *, filial_id: int) -> dict:
    """Avança o cursor sobre seqs confirmados e registra lacuna (RF-SY-13).

    Cursor = maior seq tal que todos os anteriores estão `enviado`.
    Seq ausente ou evento em DLQ bloqueia o avanço e a lacuna fica
    gravada/visível; pendente comum apenas aguarda envio (não é lacuna).
    Não faz commit — a transação é do chamador.
    """
    # SessionLocal é autoflush=False: sem flush, o populate_existing
    # abaixo recarregaria o evento do banco e apagaria status/tentativas
    # recém-gravados na mesma transação (ex.: ida para DLQ).
    db.flush()
    filial_id = tenants.filial_de_gravacao(db, filial_id) or filial_id
    estado = _estado_filial(db, filial_id, travar=True)
    cursor = int(estado.cursor_seq or 0)
    while True:
        proximo = (
            db.query(EventoSync)
            .execution_options(populate_existing=True)
            .filter(EventoSync.filial_id == filial_id, EventoSync.seq == cursor + 1)
            .first()
        )
        if proximo is None or proximo.status != "enviado":
            break
        cursor += 1
    estado.cursor_seq = cursor
    maior = (
        db.query(func.coalesce(func.max(EventoSync.seq), 0))
        .filter(EventoSync.filial_id == filial_id)
        .scalar()
    )
    maior = int(maior or 0)
    lacuna_inicio: int | None = None
    lacuna_fim: int | None = None
    if maior > cursor:
        seguinte = (
            db.query(EventoSync)
            .execution_options(populate_existing=True)
            .filter(EventoSync.filial_id == filial_id, EventoSync.seq > cursor)
            .order_by(EventoSync.seq)
            .first()
        )
        if seguinte is not None and seguinte.seq > cursor + 1:
            lacuna_inicio, lacuna_fim = cursor + 1, int(seguinte.seq) - 1
        elif seguinte is not None and seguinte.status == "dlq":
            lacuna_inicio = lacuna_fim = int(seguinte.seq)
    estado.lacuna_inicio = lacuna_inicio
    estado.lacuna_fim = lacuna_fim
    estado.atualizado_em = datetime.now(UTC)
    db.flush()
    return {
        "cursor_seq": cursor,
        "ultimo_seq_emitido": int(estado.ultimo_seq_emitido or 0),
        "lacuna_inicio": lacuna_inicio,
        "lacuna_fim": lacuna_fim,
    }


def registrar_evento(
    db: Session,
    *,
    filial_id: int,
    entidade: str,
    entidade_id: int | None,
    operacao: str,
    payload: dict | None = None,
    uuid: str | None = None,
    correlation_id: str | None = None,
) -> EventoSync:
    """Enfileira um evento (sem commit) — a transação é do chamador.

    Idempotente: repetir o mesmo `uuid` devolve o evento já existente
    (RF-SY-02: entrega pelo menos uma vez, aplicação idempotente).
    """
    chave = uuid or str(uuid4())
    existente = db.query(EventoSync).filter(EventoSync.uuid == chave).first()
    if existente is not None:
        return existente
    gravacao = tenants.filial_de_gravacao(db, filial_id) or filial_id
    evento = EventoSync(
        uuid=chave,
        filial_id=gravacao,
        entidade=entidade,
        entidade_id=entidade_id,
        operacao=operacao,
        payload=payload_sincronizavel(entidade, payload),
        # Seq alocado na filial de GRAVAÇÃO (antes era na pedida, que pode
        # divergir no tenant) com lock no contador — sem corrida.
        seq=_proximo_seq(db, gravacao),
        criado_em=datetime.now(UTC),
        schema_version=1,
        tentativas=0,
        status="pendente",
        correlation_id=(correlation_id or str(uuid4()))[:64],
    )
    db.add(evento)
    return evento


def eventos(
    db: Session,
    *,
    filial_id: int,
    pendentes: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[EventoSync], int]:
    query = db.query(EventoSync).filter(
        tenants.criterio_filial(db, EventoSync.filial_id, filial_id)
    )
    if pendentes is True:
        # Pendente enviável: status pendente e retry vencido (AUD-05).
        agora = datetime.now(UTC)
        query = query.filter(
            EventoSync.status == "pendente",
            EventoSync.enviado_em.is_(None),
            or_(
                EventoSync.proxima_tentativa_em.is_(None),
                EventoSync.proxima_tentativa_em <= agora,
            ),
        )
    elif pendentes is False:
        query = query.filter(EventoSync.enviado_em.isnot(None))
    total = query.count()
    linhas = (
        query.order_by(EventoSync.seq, EventoSync.id).limit(limit).offset(offset).all()
    )
    return linhas, total


def marcar_enviados(db: Session, *, filial_id: int, uuids: list[str]) -> int:
    if not uuids:
        return 0
    agora = datetime.now(UTC)
    n = (
        db.query(EventoSync)
        .filter(
            tenants.criterio_filial(db, EventoSync.filial_id, filial_id),
            EventoSync.uuid.in_(uuids),
            EventoSync.enviado_em.is_(None),
        )
        .update(
            {
                EventoSync.enviado_em: agora,
                EventoSync.status: "enviado",
                EventoSync.ultimo_erro: None,
                EventoSync.proxima_tentativa_em: None,
            },
            synchronize_session=False,
        )
    )
    atualizar_cursor(db, filial_id=filial_id)
    db.commit()
    return n


def defasagem(db: Session, *, filial_id: int) -> dict:
    """Resumo do sync p/ painel de saúde (AUD-05): agregado, sem payload."""
    gravacao = tenants.filial_de_gravacao(db, filial_id)
    ultimo = (
        db.query(func.max(EventoSync.enviado_em))
        .filter(tenants.criterio_filial(db, EventoSync.filial_id, filial_id))
        .scalar()
    )
    pendentes = (
        db.query(func.count(EventoSync.id))
        .filter(
            tenants.criterio_filial(db, EventoSync.filial_id, filial_id),
            EventoSync.status == "pendente",
            EventoSync.enviado_em.is_(None),
        )
        .scalar()
        or 0
    )
    dlq = (
        db.query(func.count(SyncDeadLetter.id))
        .filter(
            SyncDeadLetter.filial_id == gravacao,
            SyncDeadLetter.status == "pendente",
        )
        .scalar()
        or 0
    )
    aguardando_conexao = (
        db.query(func.count(EventoSync.id))
        .filter(
            tenants.criterio_filial(db, EventoSync.filial_id, filial_id),
            EventoSync.status == "pendente",
            EventoSync.ultimo_erro.like("rede: %"),
        )
        .scalar()
        or 0
    )
    ultimo_erro = (
        db.query(EventoSync.ultimo_erro)
        .filter(
            tenants.criterio_filial(db, EventoSync.filial_id, filial_id),
            EventoSync.ultimo_erro.isnot(None),
        )
        .order_by(EventoSync.seq.desc())
        .first()
    )
    estado = (
        db.query(SyncEstadoFilial)
        .filter(SyncEstadoFilial.filial_id == gravacao)
        .first()
    )
    return {
        "ultimo_envio": ultimo,
        "pendentes": int(pendentes),
        "aguardando_conexao": int(aguardando_conexao),
        "dlq": int(dlq),
        "cursor_seq": int(estado.cursor_seq or 0) if estado else 0,
        "ultimo_seq_emitido": (int(estado.ultimo_seq_emitido or 0) if estado else 0),
        "lacuna_inicio": estado.lacuna_inicio if estado else None,
        "lacuna_fim": estado.lacuna_fim if estado else None,
        "ultimo_erro": ultimo_erro[0] if ultimo_erro else None,
    }
