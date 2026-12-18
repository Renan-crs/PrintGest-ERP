"""CRUD genérico para as telas de cadastro — listagem com busca rápida e paginação.

Busca textual é sempre aplicada sobre colunas indexadas (ver models), com ILIKE —
padrão exigido pelas listas do sistema (busca rápida por código/nome/documento).
"""

from collections.abc import Callable
from typing import Any, TypeVar

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import Base
from app.services import tenants

ModelT = TypeVar("ModelT", bound=Base)


def _escopo_filial(db: Session, model: type[ModelT], filial_id: int | None) -> Any:
    """Critério de escopo por filial/inquilino (D5: multiprovisão por filial).

    * usuário de filial → apenas a filial dele;
    * usuário da **matriz**/gestor (`filial_id` nulo) → **todas as filiais do
      próprio inquilino** — nunca de outra empresa (o `None` sem filtro
      vazaria dado entre inquilinos);
    * single-tenant legado (sem inquilino) → sem filtro.
    """
    if not hasattr(model, "filial_id"):
        return None
    return tenants.criterio_filial(db, model.filial_id, filial_id)


def _pagina(
    db: Session,
    model: type[ModelT],
    *,
    filial_id: int | None = None,
    excluidos: bool = False,
) -> Any:
    """Query base: registros ativos da filial efetiva (D5: multiprovisão por filial).

    `excluidos=True` (suporte/gerente, 0.6.32): devolve só os excluídos
    (ativo=false) — a "lixeira" de recuperação. Sem o flag, só ativos.
    """
    query = db.query(model)
    escopo = _escopo_filial(db, model, filial_id)
    if escopo is not None:
        query = query.filter(escopo)
    if hasattr(model, "ativo"):
        query = query.filter(model.ativo.is_(not excluidos))
    return query


def listar(
    db: Session,
    model: type[ModelT],
    *,
    filial_id: int | None,
    q: str | None = None,
    campos_busca: list[str] | None = None,
    filtros: dict[str, str] | None = None,
    limit: int = 50,
    offset: int = 0,
    filtros_sql: list | None = None,
    excluidos: bool = False,
) -> tuple[list[ModelT], int]:
    query = _pagina(db, model, filial_id=filial_id, excluidos=excluidos)
    for campo, valor in (filtros or {}).items():
        if hasattr(model, campo):
            query = query.filter(getattr(model, campo) == valor)
    for condicao in filtros_sql or []:
        query = query.filter(condicao)
    termo = (q or "").strip()
    if termo and campos_busca and hasattr(model, "id"):
        ilike = [getattr(model, campo).ilike(f"%{termo}%") for campo in campos_busca]
        query = query.filter(or_(*ilike))
    total = query.count()
    items = query.order_by(model.id.desc()).limit(limit).offset(offset).all()
    return items, total


def buscar_por_id(
    db: Session,
    model: type[ModelT],
    item_id: int,
    *,
    filial_id: int | None = None,
) -> ModelT:
    query = db.query(model).filter(model.id == item_id)
    escopo = _escopo_filial(db, model, filial_id)
    if escopo is not None:
        query = query.filter(escopo)
    item = query.first()
    if not item or (hasattr(item, "ativo") and not item.ativo):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Registro não encontrado.",
        )
    return item


def _erro_integridade(exc: IntegrityError) -> HTTPException:
    """Traduz constraints do banco em mensagens úteis para a API."""
    texto = str(exc)
    if "ck_produto_servico_sem_estoque" in texto:
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Serviços não controlam estoque.",
        )
    if "uq_produto_uuid" in texto:
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="UUID já cadastrado nesta instalação.",
        )
    if "uq_produto_codigo_barras" in texto:
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Código de barras já cadastrado nesta instalação.",
        )
    if "uq_produto_variante_atributos" in texto:
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe uma variante com estes atributos para este produto.",
        )
    if "fk_produto_pai_mesma_filial" in texto:
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="O produto pai deve pertencer à mesma filial.",
        )
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Dados duplicados: já existe um registro com esses valores.",
    )


def criar(
    db: Session,
    model: type[ModelT],
    dados: dict[str, Any],
    ao_salvar: Callable[[Session, ModelT], None] | None = None,
) -> ModelT:
    item = model(**dados)
    db.add(item)
    try:
        db.flush()  # id disponível para o evento na mesma transação
        if ao_salvar is not None:
            ao_salvar(db, item)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _erro_integridade(exc) from exc
    db.refresh(item)
    return item


def atualizar(
    db: Session,
    model: type[ModelT],
    item_id: int,
    dados: dict[str, Any],
    *,
    filial_id: int | None = None,
    ao_salvar: Callable[[Session, ModelT], None] | None = None,
    item: ModelT | None = None,
) -> ModelT:
    """Atualiza o registro.

    `item` permite entregar o registro JÁ validado pelo chamador (escopo
    próprio) — necessário quando o registro não é localizável pelo filtro
    padrão de filial (o **gestor/matriz**, cujo `filial_id` é NULO: `IN (...)`
    nunca casa com NULL).
    """
    if item is None:
        item = buscar_por_id(db, model, item_id, filial_id=filial_id)
    if "filial_id" in dados:
        dados.pop("filial_id")
    for campo, valor in dados.items():
        setattr(item, campo, valor)
    if ao_salvar is not None:
        ao_salvar(db, item)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _erro_integridade(exc) from exc
    db.refresh(item)
    return item


def desativar(
    db: Session,
    model: type[ModelT],
    item_id: int,
    *,
    filial_id: int | None = None,
    ao_salvar: Callable[[Session, ModelT], None] | None = None,
    item: ModelT | None = None,
) -> None:
    """Soft delete: seta `ativo=false` (auditoria preservada — padrão do schema).

    `item` permite entregar o registro já validado pelo chamador (ver
    `atualizar`).
    """
    if item is None:
        item = buscar_por_id(db, model, item_id, filial_id=filial_id)
    if hasattr(item, "ativo"):
        item.ativo = False
    if ao_salvar is not None:
        ao_salvar(db, item)
    db.commit()


def restaurar(
    db: Session,
    model: type[ModelT],
    item_id: int,
    *,
    filial_id: int | None = None,
    ao_salvar: Callable[[Session, ModelT], None] | None = None,
) -> ModelT:
    """Recupera exclusão lógica (0.6.32 — suporte/gerente).

    Inverso exato de `desativar`: só vale para registro EXCLUÍDO
    (ativo=false); ativo → 400. O chamador registra o evento de sync.
    """
    query = db.query(model).filter(model.id == item_id)
    escopo = _escopo_filial(db, model, filial_id)
    if escopo is not None:
        query = query.filter(escopo)
    item = query.first()
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Registro não encontrado.",
        )
    if not hasattr(item, "ativo"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este registro não usa exclusão lógica.",
        )
    if item.ativo:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Registro não está excluído.",
        )
    item.ativo = True
    if ao_salvar is not None:
        ao_salvar(db, item)
    db.commit()
    db.refresh(item)
    return item
