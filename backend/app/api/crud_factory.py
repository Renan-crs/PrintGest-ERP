"""Fábrica de rotas CRUD — evita repetição entre as telas de cadastro.

Padrão por endpoint:
  GET    /v1/<entidade>       lista paginada com busca rápida (?q=, limit, offset)
  GET    /v1/<entidade>/{id}  detalhe
  POST   /v1/<entidade>       criar
  PUT    /v1/<entidade>/{id}  atualizar
  DELETE /v1/<entidade>/{id}  desativar (soft delete)

Payloads são validados pelos schemas Pydantic de Create/Update antes de persistir.
RBAC: o menor nível informado é exigido em todas as rotas do router (via Depends).
"""

from collections.abc import Callable
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.deps import RANK, DbDep, FilialDep, UsuarioDep
from app.models.enums import NivelAcesso
from app.schemas import ItemResponse, ListaResponse
from app.schemas.common import MetaPaginacao
from app.services import tenants
from app.services.crud import (
    atualizar,
    buscar_por_id,
    criar,
    desativar,
    listar,
    restaurar,
)

ModelT = TypeVar("ModelT")
CreateT = TypeVar("CreateT", bound=BaseModel)
UpdateT = TypeVar("UpdateT", bound=BaseModel)
OutT = TypeVar("OutT", bound=BaseModel)


def _normalizar(
    db: Session, filial_id: int | None, dados: dict[str, Any]
) -> dict[str, Any]:
    """Cadastros pertencem à filial efetiva do usuário — o cliente não escolhe a filial.

    Usuário da **matriz**/gestor (`filial_id` nulo) grava na MATRIZ do próprio
    inquilino: registro com filial NULL não pertence a ninguém e sumiria das
    listas da empresa (e da fila de consolidação).

    Sem matriz do inquilino (CNPJ configurado, mas empresa sem filiais), a
    gravação é RECUSADA (409) — o fallback "primeira filial do banco" gravaria
    na filial de outra empresa do banco compartilhado.
    """
    dados["filial_id"] = tenants.filial_de_gravacao(db, filial_id)
    return dados


def criar_router_crud(
    *,
    prefix: str,
    model: type[ModelT],
    schema_in: type[CreateT],
    schema_update: type[UpdateT],
    schema_out: type[OutT],
    campos_busca: list[str],
    campos_filtro: list[str] | None = None,
    tags: list[str],
    nivel_acesso: NivelAcesso = NivelAcesso.OPERADOR,
    ao_desativar: Callable[[Any, ModelT], None] | None = None,
    nivel_preco: NivelAcesso | None = None,
    campos_immutaveis: set[str] | None = None,
    filtro_sql: Callable[[Request], list] | None = None,
) -> APIRouter:
    from app.deps import require_nivel

    router = APIRouter(
        prefix=prefix,
        tags=tags,
        dependencies=[Depends(require_nivel(nivel_acesso))],
    )

    def _out(item: ModelT) -> OutT:
        return schema_out.model_validate(item)

    _CAMPOS_PRECO = {"preco_custo", "preco_venda", "bloqueado_reajuste"}

    def _exigir_nivel_preco(dados: dict, usuario) -> None:
        # Preço é dado sensível: a UI desabilita para OPERADOR, o backend TEM
        # que reforçar (antes a restrição existia só no cliente).
        if nivel_preco is None or not (_CAMPOS_PRECO & set(dados)):
            return
        if RANK.get(usuario.nivel_acesso, 0) < RANK[nivel_preco]:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail="Acesso negado: apenas gerência pode alterar preços.",
            )

    def _registrar_sync(db, item: ModelT, operacao: str) -> None:
        """Emite evento de consolidação na MESMA transação (RF-SY-01).

        Clientes alimentam a fila de conflitos (RF-FL-04); produtos e
        fornecedores são cadastros mestres quando publicados pela matriz.
        """
        from app.models.cadastros import Cliente, Fornecedor, Produto
        from app.services import filial_service

        if isinstance(item, Cliente):
            entidade, payload = (
                "cliente",
                {
                    "id": item.id,
                    "nome_razao": item.nome_razao,
                    "cpf_cnpj": item.cpf_cnpj,
                    "tipo_pessoa": str(item.tipo_pessoa.value),
                },
            )
        elif isinstance(item, (Produto, Fornecedor)):
            from app.models.core import Filial

            # RF-FL-03: cadastros mestres têm origem na MATRIZ. A FILIAL recebe
            # os mestres e não os publica. `papel` nulo = legado/single-tenant
            # (publica como antes) para não quebrar instalações sem ativação.
            filial = db.get(Filial, item.filial_id)
            papel = str(getattr(filial, "papel", None) or "").upper()
            if papel == filial_service.PAPEL_FILIAL:
                return
            entidade = (
                "mestre:produto" if isinstance(item, Produto) else "mestre:fornecedor"
            )
            payload = {
                "chave": item.codigo if isinstance(item, Produto) else item.cpf_cnpj,
                "id": item.id,
                "nome": item.nome if isinstance(item, Produto) else item.nome_razao,
                "preco_venda": str(item.preco_venda)
                if isinstance(item, Produto)
                else None,
            }
        else:
            return
        filial_service.registrar_evento(
            db,
            filial_id=item.filial_id,
            entidade=entidade,
            entidade_id=item.id,
            operacao=operacao,
            payload=payload,
        )

    @router.get("")
    def lista(
        request: Request,
        db: DbDep,
        filial: FilialDep,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
        excluidos: bool | None = None,
    ) -> ListaResponse[OutT]:
        limite = min(max(limit, 1), 200)
        desloc = max(offset, 0)
        # Filtros por campo (ex.: `tipo_pessoa=pj`); só os campos declarados na
        # rota são aceitos — campos desconhecidos são ignorados (whitelist).
        filtros = {}
        for campo in campos_filtro or []:
            valor = request.query_params.get(campo)
            if valor is not None and valor.strip():
                filtros[campo] = valor.strip()
        itens, total = listar(
            db,
            model,
            filial_id=filial,
            q=q,
            campos_busca=campos_busca,
            filtros=filtros,
            limit=limite,
            offset=desloc,
            filtros_sql=filtro_sql(request) if filtro_sql is not None else None,
            # Lixeira de recuperação (0.6.32): excluidos=true lista só os
            # desativados; a UI de suporte exige GERENTE+ (a listagem crua
            # por API direta não expõe segredo algum além do próprio cadastro).
            excluidos=bool(excluidos),
        )
        return ListaResponse(
            data=[_out(i) for i in itens],
            meta=MetaPaginacao(total=total, limit=limite, offset=desloc),
        )

    @router.get("/{item_id}")
    def detalhe(item_id: int, db: DbDep, filial: FilialDep) -> ItemResponse[OutT]:
        return ItemResponse(
            data=_out(buscar_por_id(db, model, item_id, filial_id=filial))
        )

    @router.post("")
    def criar_item(
        body: schema_in,
        db: DbDep,
        filial: FilialDep,  # type: ignore[valid-type]
        usuario: UsuarioDep,
    ) -> ItemResponse[OutT]:
        # `exclude_unset`: os defaults de preço (0) não contam como alteração.
        _exigir_nivel_preco(body.model_dump(exclude_unset=True), usuario)
        return ItemResponse(
            data=_out(
                criar(
                    db,
                    model,
                    _normalizar(db, filial, body.model_dump()),
                    ao_salvar=lambda sess, obj: _registrar_sync(sess, obj, "CRS"),
                )
            )
        )

    @router.put("/{item_id}")
    def atualizar_item(
        item_id: int,
        body: schema_update,
        db: DbDep,
        filial: FilialDep,  # type: ignore[valid-type]
        usuario: UsuarioDep,
    ) -> ItemResponse[OutT]:
        dados = body.model_dump(exclude_unset=True)
        _exigir_nivel_preco(dados, usuario)
        if campos_immutaveis:
            alterados = campos_immutaveis & set(dados)
            if alterados:
                atual = buscar_por_id(db, model, item_id, filial_id=filial)
                divergentes = [
                    campo
                    for campo in alterados
                    if getattr(atual, campo, None) != dados[campo]
                ]
                if divergentes:
                    raise HTTPException(
                        status.HTTP_400_BAD_REQUEST,
                        detail=(
                            "Campos de identidade não podem ser alterados: "
                            + ", ".join(sorted(divergentes))
                        ),
                    )
        if not dados:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Nenhum dado recebido para atualização.",
            )
        return ItemResponse(
            data=_out(
                atualizar(
                    db,
                    model,
                    item_id,
                    dados,
                    filial_id=filial,
                    ao_salvar=lambda sess, obj: _registrar_sync(sess, obj, "UPD"),
                )
            )
        )

    @router.delete("/{item_id}", status_code=204)
    def remover(item_id: int, db: DbDep, filial: FilialDep) -> None:
        # Soft delete também gera evento de sync (RF-SY-01): a matriz/filiais
        # precisam saber que o cadastro foi desativado.
        def _ao_desativar(sess, obj) -> None:
            if ao_desativar is not None:
                ao_desativar(sess, obj)

        desativar(
            db,
            model,
            item_id,
            filial_id=filial,
            ao_salvar=lambda sess, obj: (
                _registrar_sync(sess, obj, "DEL"),
                _ao_desativar(sess, obj),
            ),
        )

    @router.post(
        "/{item_id}/restaurar",
        dependencies=[Depends(require_nivel(NivelAcesso.GERENTE))],
    )
    def restaurar_item(
        item_id: int, db: DbDep, filial: FilialDep
    ) -> ItemResponse[OutT]:
        # Recuperação de exclusão lógica — suporte/gerente (0.6.32). Evento
        # UPD (o registro "volta" nas consultas; DEL já foi emitido na exclusão).
        return ItemResponse(
            data=_out(
                restaurar(
                    db,
                    model,
                    item_id,
                    filial_id=filial,
                    ao_salvar=lambda sess, obj: _registrar_sync(sess, obj, "UPD"),
                )
            )
        )

    return router
