"""Consolidação de leitura no Neon (PRD v3.3 §5.3/§5.6).

- **Mestres**: a MATRIZ publica produto/fornecedor no outbox; o trigger do Neon
  mantém `consolidado.mestre` com versão. A filial **desce** por `versao >
  cursor` e aplica no banco local (RF-SY-05). Respeita snapshot de orçamentos
  já emitidos — os mestres não alteram registros antigos.
- **Conflitos de clientes**: duplicatas por CPF/CNPJ entre filiais vão para
  uma fila lida do Neon; a Gerente da matriz resolve (RF-FL-04).
- **Relatórios consolidados**: faturamento/margem por filial lidos da view
  `consolidado.vw_vendas`, com rótulo de defasagem (§5.6).

Toda leitura usa o role da filial (RLS) e o cofre `cofre_sync`. Nenhuma
credencial aparece em log/resposta.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

logger = logging.getLogger(__name__)

import psycopg
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core import cofre_sync
from app.models.cadastros import Cliente, Fornecedor, Produto
from app.models.consolidacao import SyncEstado
from app.services import filial_service, tenants
from app.services.sync_service import avisar_role_owner, validar_url_consolidado

_MESTRES = ("mestre:produto", "mestre:fornecedor")


def _conectar(filial_id: int, empresa_id: int | None = None):
    url = cofre_sync.url(filial_id)
    if not url:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Consolidação não configurada para esta filial.",
        )
    if "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    try:
        validar_url_consolidado(url)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Consolidação indisponível (configuração TLS inválida).",
        ) from exc
    conn = psycopg.connect(url, connect_timeout=10)
    avisar_role_owner(conn)
    if filial_id is not None or empresa_id is not None:
        # Leituras também sobem sob a RLS (sessão, não transação: a conexão
        # é dedicada a esta operação).
        with conn.cursor() as cur:
            if filial_id is not None:
                cur.execute(
                    "SELECT set_config('app.filial_id', %s, false)", (str(filial_id),)
                )
            if empresa_id is not None:
                cur.execute(
                    "SELECT set_config('app.empresa_id', %s, false)",
                    (str(empresa_id),),
                )
    return conn


def _cursor(db: Session, filial_id: int, entidade: str) -> int:
    linha = (
        db.query(SyncEstado)
        .filter(
            tenants.criterio_filial(db, SyncEstado.filial_id, filial_id),
            SyncEstado.entidade == entidade,
        )
        .first()
    )
    return int(linha.ultima_versao) if linha else 0


def _salvar_cursor(db: Session, filial_id: int, entidade: str, versao: int) -> None:
    linha = (
        db.query(SyncEstado)
        .filter(
            tenants.criterio_filial(db, SyncEstado.filial_id, filial_id),
            SyncEstado.entidade == entidade,
        )
        .first()
    )
    if linha is None:
        linha = SyncEstado(
            filial_id=tenants.filial_de_gravacao(db, filial_id),
            entidade=entidade,
            ultima_versao=versao,
        )
        db.add(linha)
    else:
        linha.ultima_versao = max(int(linha.ultima_versao), versao)
    linha.ultimo_aplicado_em = datetime.now(UTC)
    db.commit()


# ------------------------------------------------------------------ mestres


def publicar_mestre(
    db: Session, *, filial_id: int, entidade: str, chave: str, payload: dict
) -> dict:
    """Publica um cadastro mestre no outbox (chamado pela MATRIZ)."""
    if entidade not in _MESTRES:
        raise HTTPException(400, f"Entidade mestre desconhecida: {entidade}")
    ev = filial_service.registrar_evento(
        db,
        filial_id=filial_id,
        entidade=entidade,
        entidade_id=None,
        operacao="Mestre",
        payload={"chave": chave, **payload},
    )
    db.commit()
    db.refresh(ev)
    return {"uuid": ev.uuid, "entidade": entidade, "seq": ev.seq}


def descer_mestres(db: Session, *, filial_id: int, conexao=None) -> dict:
    """Aplica mestres com versão maior que o cursor local (RF-SY-05)."""
    dono = conexao is None
    conn = conexao or _conectar(filial_id, tenants.empresa_id_do_tenant(db))
    aplicados: dict[str, int] = {}
    erros: list[str] = []
    try:
        with conn.cursor() as cur:
            for entidade in _MESTRES:
                cursor = _cursor(db, filial_id, entidade)
                empresa_id = tenants.empresa_id_do_tenant(db)
                sql_mestre = (
                    "SELECT versao, payload FROM consolidado.mestre "
                    "WHERE entidade = %s AND versao > %s"
                )
                params_mestre: list = [entidade, cursor]
                if empresa_id is not None:
                    # Linhas legadas sem empresa_id entram (reaplicar o
                    # script preenche as novas); as identificadas são do tenant.
                    sql_mestre += " AND (empresa_id IS NULL OR empresa_id = %s)"
                    params_mestre.append(empresa_id)
                cur.execute(sql_mestre + " ORDER BY versao", tuple(params_mestre))
                linhas = cur.fetchall()
                maior = cursor
                modelo = Produto if entidade == "mestre:produto" else Fornecedor
                m = cast(Any, modelo)  # união de classes SQLAlchemy não é inferível
                for versao, payload in linhas:
                    dados = (
                        payload if isinstance(payload, dict) else json.loads(payload)
                    )
                    chave = str(dados.get("chave") or "").strip()
                    if not chave:
                        continue
                    coluna_chave = m.codigo if modelo is Produto else m.cpf_cnpj
                    existente = (
                        db.query(modelo)
                        .filter(
                            tenants.criterio_filial(db, m.filial_id, filial_id),
                            coluna_chave == chave,
                        )
                        .first()
                    )
                    if existente is None:
                        novo = m(filial_id=tenants.filial_de_gravacao(db, filial_id))
                        setattr(
                            novo,
                            "codigo" if modelo is Produto else "cpf_cnpj",
                            chave,
                        )
                        if modelo is Produto:
                            novo.nome = dados.get("nome") or chave
                            novo.tipo_produto = dados.get("tipo_produto", "produto")
                            if dados.get("preco_venda") is not None:
                                novo.preco_venda = Decimal(str(dados["preco_venda"]))
                        else:
                            novo.nome_razao = dados.get("nome") or chave
                        db.add(novo)
                    else:
                        if dados.get("nome"):
                            alvo = cast(Any, existente)
                            if modelo is Produto:
                                alvo.nome = dados["nome"]
                            else:
                                alvo.nome_razao = dados["nome"]
                    maior = max(maior, int(versao))
                if maior > cursor:
                    db.commit()
                    _salvar_cursor(db, filial_id, entidade, maior)
                    aplicados[entidade] = maior - cursor
    except Exception as exc:
        if dono:
            conn.rollback()
        logger.exception("Falha na descida de mestres (filial=%s)", filial_id)
        # Só o tipo: str(exc) de psycopg carrega host/usuário/banco na resposta.
        erros.append(f"Falha na descida: {type(exc).__name__}.")
    finally:
        if dono:
            conn.close()
    return {"aplicados": aplicados, "erros": erros, "ok": not erros}


# ----------------------------------------------------------------- conflitos


def conflitos(db: Session, *, filial_id: int, conexao=None, limit: int = 50) -> dict:
    """Duplicatas de cliente por documento entre filiais (RF-FL-04)."""
    dono = conexao is None
    conn = conexao or _conectar(filial_id, tenants.empresa_id_do_tenant(db))
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT payload->>'cpf_cnpj' AS documento, "
                "array_agg(DISTINCT filial_id) AS filiais, "
                "count(DISTINCT filial_id) AS qtd "
                "FROM consolidado.evento_sync "
                "WHERE entidade = 'cliente' "
                "AND NULLIF(payload->>'cpf_cnpj','') IS NOT NULL "
                "GROUP BY 1 HAVING count(DISTINCT filial_id) > 1 "
                "ORDER BY qtd DESC, documento LIMIT %s",
                (limit,),
            )
            linhas = cur.fetchall()
    except Exception as exc:
        if dono:
            conn.rollback()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Falha ao consultar conflitos: {type(exc).__name__}.",
        ) from exc
    finally:
        if dono:
            conn.close()
    return {
        "total": len(linhas),
        "itens": [
            {"documento": d, "filiais": list(f or []), "quantidade": int(q)}
            for d, f, q in linhas
        ],
    }


def resolver_conflito(
    db: Session,
    *,
    filial_id: int,
    documento: str,
    filial_escolhida: int,
    uuid_escolhido: str,
    usuario_id: int,
    conexao=None,
) -> dict:
    """Registra a decisão da Gerente da matriz no Neon."""
    dono = conexao is None
    conn = conexao or _conectar(filial_id, tenants.empresa_id_do_tenant(db))
    try:
        with conn.cursor() as cur:
            # Busca o payload do cliente escolhido no outbox consolidado:
            # a filial que perdeu o conflito vai "descer" esse registro.
            cur.execute(
                "SELECT payload FROM consolidado.evento_sync "
                "WHERE uuid = %s AND entidade = 'cliente' ORDER BY seq DESC LIMIT 1",
                (uuid_escolhido,),
            )
            linha = cur.fetchone()
            escolhido = linha[0] if linha else {}
            if isinstance(escolhido, str):
                escolhido = json.loads(escolhido)
            cur.execute(
                "INSERT INTO consolidado.cliente_conflito_resolucao "
                "(documento, filial_escolhida, uuid_escolhido, resolvido_por, payload) "
                "VALUES (%s,%s,%s,%s,%s::jsonb) "
                "ON CONFLICT (documento) DO UPDATE SET "
                "filial_escolhida=EXCLUDED.filial_escolhida, "
                "uuid_escolhido=EXCLUDED.uuid_escolhido, "
                "resolvido_por=EXCLUDED.resolvido_por, "
                "payload=EXCLUDED.payload, resolvido_em=now()",
                (
                    documento,
                    filial_escolhida,
                    uuid_escolhido,
                    usuario_id,
                    json.dumps(escolhido, ensure_ascii=False),
                ),
            )
        conn.commit()
        return {
            "ok": True,
            "documento": documento,
            "payload_disponivel": bool(escolhido),
        }
    except Exception as exc:
        if dono:
            conn.rollback()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Falha ao resolver conflito: {type(exc).__name__}.",
        ) from exc
    finally:
        if dono:
            conn.close()


def descer_resolucoes(db: Session, *, filial_id: int, conexao=None) -> dict:
    """Aplica resoluções de conflito vindas do Neon (RF-FL-04).

    A filial que **não** foi escolhida inativa (soft delete — nunca apaga) seu
    cliente duplicado e passa a usar o registro escolhido, criado a partir do
    payload auditado. Idempotente via `sinc_estado` (`resolucao:<documento>`).
    """
    dono = conexao is None
    conn = conexao or _conectar(filial_id, tenants.empresa_id_do_tenant(db))
    criados = 0
    inativados = 0
    ja_aplicados: list[str] = []
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT documento, filial_escolhida, uuid_escolhido, payload "
                "FROM consolidado.cliente_conflito_resolucao "
                "WHERE filial_escolhida <> %s ORDER BY resolvido_em",
                (filial_id,),
            )
            resolucoes = cur.fetchall()
        for documento, escolhida, uuid_escolhido, payload in resolucoes:
            chave = f"resolucao:{documento}"
            cursor = _cursor(db, filial_id, chave)
            if cursor >= 1:
                ja_aplicados.append(str(documento))
                continue
            dados = (
                payload if isinstance(payload, dict) else json.loads(payload or "{}")
            )
            nome = str(
                dados.get("nome_razao") or dados.get("nome") or "Cliente consolidado"
            )[:200]
            tipo = str(dados.get("tipo_pessoa") or "pf").lower()
            # Cria o registro escolhido nesta filial (se ainda não houver ativo
            # com o mesmo documento e nome). Nunca apaga nada.
            existente = (
                db.query(Cliente)
                .filter(
                    tenants.criterio_filial(db, Cliente.filial_id, filial_id),
                    Cliente.cpf_cnpj == documento,
                    Cliente.ativo.is_(True),
                )
                .first()
            )
            nota = (
                f"Cliente unificado por resolução de conflito "
                f"(filial {escolhida}, uuid {uuid_escolhido})."
            )[:2000]
            if existente is None:
                escolhido_local = Cliente(
                    filial_id=tenants.filial_de_gravacao(db, filial_id),
                    nome_razao=nome,
                    cpf_cnpj=str(documento)[:18],
                    tipo_pessoa=tipo,
                    ativo=True,
                    observacoes=nota,
                )
                db.add(escolhido_local)
                criados += 1
            else:
                # Já há cliente local com o documento: ele assume os dados do
                # escolhido (o registro sobrevive, não é apagado).
                if existente.nome_razao != nome:
                    existente.nome_razao = nome
                existente.observacoes = nota
                escolhido_local = existente
            # Inativa as OUTRAS duplicatas locais do mesmo documento.
            duplicatas = (
                db.query(Cliente)
                .filter(
                    tenants.criterio_filial(db, Cliente.filial_id, filial_id),
                    Cliente.cpf_cnpj == documento,
                    Cliente.ativo.is_(True),
                )
                .all()
            )
            for item in duplicatas:
                if item is not escolhido_local and item.id != escolhido_local.id:
                    item.ativo = False
                    inativados += 1
            db.commit()
            _salvar_cursor(db, filial_id, chave, 1)
    except Exception as exc:
        db.rollback()
        logger.exception("Falha ao descer resoluções (filial=%s)", filial_id)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Falha ao descer resoluções: {type(exc).__name__}.",
        ) from exc
    finally:
        if dono:
            conn.close()
    return {
        "ok": True,
        "criados": criados,
        "inativados": inativados,
        "ja_aplicados": ja_aplicados,
    }


# ---------------------------------------------------------------- relatórios


def relatorio_vendas(
    db: Session,
    *,
    filial_id: int,
    de: str | None = None,
    ate: str | None = None,
    conexao=None,
) -> dict:
    """Faturamento por filial via `consolidado.vw_vendas` (§5.6)."""
    dono = conexao is None
    conn = conexao or _conectar(filial_id, tenants.empresa_id_do_tenant(db))
    sql = (
        "SELECT filial_id, count(*) AS qtd, "
        "coalesce(sum(valor_total),0) AS total "
        "FROM consolidado.vw_vendas WHERE 1=1"
    )
    params: list = []
    if de:
        sql += " AND data_venda >= %s"
        params.append(de)
    if ate:
        sql += " AND data_venda <= %s"
        params.append(ate)
    sql += " GROUP BY filial_id ORDER BY filial_id"
    try:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            linhas = cur.fetchall()
            cur.execute("SELECT max(criado_em) FROM consolidado.vw_vendas")
            defasagem = cur.fetchone()[0]
    except Exception as exc:
        if dono:
            conn.rollback()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Falha no relatório consolidado: {type(exc).__name__}.",
        ) from exc
    finally:
        if dono:
            conn.close()
    return {
        "por_filial": [
            {
                "filial_id": int(f),
                "quantidade": int(q),
                "total": str(t),
            }
            for f, q, t in linhas
        ],
        "ultima_atualizacao": (
            defasagem.isoformat()
            if hasattr(defasagem, "isoformat")
            else (str(defasagem) if defasagem else None)
        ),
        "total_geral": str(sum(Decimal(str(t)) for _, _, t in linhas)),
        "observacao": "Dados do Neon — podem apresentar defasagem.",
    }
