"""Routers CRUD de cadastros — construídos pela fábrica para consistência.

Níveis de acesso (PRD v2.0 §5):
  - Cadastros: OPERADOR+ (operador tem "cadastros e movimento")
  - Usuários/Sistema: ADMIN (configurações de sistema)
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import or_

from app.api.crud_factory import criar_router_crud
from app.deps import DbDep, FilialDep, UsuarioDep, require_nivel
from app.models.cadastros import (
    Cliente,
    Fornecedor,
    Funcionario,
    Produto,
    ProdutoCategoria,
)
from app.models.enums import NivelAcesso
from app.schemas import ItemResponse
from app.schemas.cadastros import (
    CategoriaCreate,
    CategoriaOut,
    CategoriaUpdate,
    ClienteCreate,
    ClienteOut,
    ClienteUpdate,
    FornecedorCreate,
    FornecedorOut,
    FornecedorUpdate,
    FuncionarioCreate,
    FuncionarioOut,
    FuncionarioUpdate,
    GerarVariacoesIn,
    ProdutoCreate,
    ProdutoOut,
    ProdutoUpdate,
)
from app.services import tenants
from app.services.funcionario_service import (
    aplicar_estado_ativo,
    criar_com_usuario,
    sincronizar_para_usuario,
)

# Sem prefixo de grupo: as rotas são `/v1/clientes`, `/v1/produtos`,
# `/v1/funcionarios`... — é o contrato consumido pelo desktop
# (`/v1/{entidade}`), pela matriz de módulos (`gating._ROTAS_MODULOS`) e pela
# suíte. Um prefixo `/cadastros` aqui quebraria todos esses consumidores.
router = APIRouter(
    tags=["cadastros"],
    dependencies=[Depends(require_nivel(NivelAcesso.OPERADOR))],
)


# Clientes via factory
clientes_router = criar_router_crud(
    prefix="/clientes",
    model=Cliente,
    schema_in=ClienteCreate,
    schema_update=ClienteUpdate,
    schema_out=ClienteOut,
    campos_busca=["nome_razao", "cpf_cnpj", "email", "telefone", "celular"],
    campos_filtro=["tipo_pessoa"],
    tags=["cadastros"],
)
router.include_router(clientes_router)


# Fornecedores via factory
fornecedores_router = criar_router_crud(
    prefix="/fornecedores",
    model=Fornecedor,
    schema_in=FornecedorCreate,
    schema_update=FornecedorUpdate,
    schema_out=FornecedorOut,
    campos_busca=["nome_razao", "cpf_cnpj", "email", "telefone", "celular"],
    tags=["cadastros"],
    # Política do menu v2.1: fornecedores são gerenciais (o desktop só exibe
    # o item para GERENTE/ADMIN). Antes o router inteiro exigia só OPERADOR.
    nivel_acesso=NivelAcesso.GERENTE,
)
router.include_router(fornecedores_router)


# ----------------------------------------------------------- funcionários (com login)
# M3 (§3.10): cadastro de funcionário cria usuário com primeiro acesso


@router.get("/funcionarios")
def listar_funcionarios(
    db: DbDep,
    filial: FilialDep,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
    ativo: str | None = None,
) -> dict:
    """Lista com busca por nome/cargo/CPF.

    `ativo` ausente/`true` = somente ativos (combos operacionais);
    `ativo=false` = somente inativos; `ativo=all` = todos (tela de cadastro).
    """
    query = db.query(Funcionario).filter(
        tenants.criterio_filial(db, Funcionario.filial_id, filial)
    )
    if ativo != "all":
        query = query.filter(Funcionario.ativo.is_(ativo != "false"))
    termo = (q or "").strip()
    if termo:
        busca = f"%{termo}%"
        query = query.filter(
            or_(
                Funcionario.nome.ilike(busca),
                Funcionario.cargo.ilike(busca),
                Funcionario.cpf.ilike(busca),
            )
        )
    limite = max(1, int(limit))
    desloc = max(0, int(offset))
    total = query.count()
    items = (
        query.order_by(Funcionario.id.desc()).limit(limite).offset(desloc).all()
    )
    return {
        "data": [FuncionarioOut.model_validate(f) for f in items],
        "meta": {"total": total, "limit": limite, "offset": desloc},
    }


# Criar funcionário também cria a conta de login: só GERENTE+ (a tela continua
# visível ao operador para consulta/edição dos cadastros existentes).
@router.post(
    "/funcionarios", dependencies=[Depends(require_nivel(NivelAcesso.GERENTE))]
)
def criar_funcionario(
    body: FuncionarioCreate,
    db: DbDep,
    filial: FilialDep,
) -> ItemResponse[FuncionarioOut]:
    """Cria funcionário com usuário de login (M3 §3.10 - primeiro acesso)."""
    dados = body.model_dump()
    # Gestor/matriz grava na filial MATRIZ do próprio inquilino.
    dados["filial_id"] = tenants.filial_de_gravacao(db, filial)
    funcionario = criar_com_usuario(db, Funcionario, dados)
    return ItemResponse(data=FuncionarioOut.model_validate(funcionario))


@router.put("/funcionarios/{item_id}")
def atualizar_funcionario(
    item_id: int,
    body: FuncionarioUpdate,
    db: DbDep,
    filial: FilialDep,
) -> ItemResponse[FuncionarioOut]:
    dados = body.model_dump(exclude_unset=True)
    # `login` é imutável e não é coluna de `funcionario` (vive em `usuario`);
    # ignorar aqui evita `setattr` na property somente-leitura.
    dados.pop("login", None)
    # A8: `{}` (ou apenas `login`) deixava `item` sem atribuir e estourava
    # UnboundLocalError → 500. Nada a atualizar é erro do cliente.
    if not dados:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nenhum campo válido para atualizar.",
        )
    item = (
        db.query(Funcionario)
        .filter(
            Funcionario.id == item_id,
            tenants.criterio_filial(db, Funcionario.filial_id, filial),
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Funcionário não encontrado.")
    for campo, valor in dados.items():
        setattr(item, campo, valor)
    # Nome/e-mail são a mesma pessoa nas duas telas: espelha na conta de login.
    sincronizar_para_usuario(db, item, dados)
    # Ativar/desativar aqui ativa/desativa a conta vinculada na mesma transação.
    if "ativo" in dados:
        aplicar_estado_ativo(
            db, funcionario=item, ativo=bool(dados.get("ativo"))
        )
    db.commit()
    db.refresh(item)
    return ItemResponse(data=FuncionarioOut.model_validate(item))


@router.delete("/funcionarios/{item_id}", status_code=204)
def deletar_funcionario(
    item_id: int,
    db: DbDep,
    filial: FilialDep,
) -> None:
    item = (
        db.query(Funcionario)
        .filter(
            Funcionario.id == item_id,
            tenants.criterio_filial(db, Funcionario.filial_id, filial),
        )
        .first()
    )
    if item:
        # A5/A6: ciclo único — desativa funcionário + conta vinculada (ambas as
        # pontas da FK) e encerra as sessões, na mesma transação.
        aplicar_estado_ativo(db, funcionario=item, ativo=False)
        db.commit()


# Categorias via factory
categorias_router = criar_router_crud(
    prefix="/categorias",
    model=ProdutoCategoria,
    schema_in=CategoriaCreate,
    schema_update=CategoriaUpdate,
    schema_out=CategoriaOut,
    campos_busca=["nome"],
    tags=["cadastros"],
)
router.include_router(categorias_router)


def _filtro_produtos(request: Request) -> list:
    """`somente_variantes=true` filtra no banco (paginação correta)."""
    if request.query_params.get("somente_variantes", "").lower() == "true":
        return [Produto.produto_pai_id.is_not(None)]
    return []


# Produtos via factory
produtos_router = criar_router_crud(
    prefix="/produtos",
    model=Produto,
    schema_in=ProdutoCreate,
    schema_update=ProdutoUpdate,
    schema_out=ProdutoOut,
    campos_busca=["codigo", "sku", "uuid", "codigo_barras", "nome"],
    campos_filtro=["tipo"],
    filtro_sql=_filtro_produtos,
    tags=["cadastros"],
    nivel_acesso=NivelAcesso.OPERADOR,
    # Preço é restrito à gerência (a UI desabilita para operador).
    nivel_preco=NivelAcesso.GERENTE,
    # Soft-delete do pai também desativa as variantes filhas (evita órfãs).
    ao_desativar=lambda db, obj: (
        db.query(Produto)
        .filter(Produto.filial_id == obj.filial_id, Produto.produto_pai_id == obj.id)
        .update({"ativo": False})
    ),
    # Identidade da variante/produto é imutável via PUT.
    campos_immutaveis={"sku", "uuid", "produto_pai_id", "tipo"},
)
router.include_router(produtos_router)


@router.post(
    "/produtos/variacoes/gerar",
    response_model=ItemResponse[list[ProdutoOut]],
    status_code=201,
)
def gerar_variacoes(
    payload: GerarVariacoesIn,
    db: DbDep,
    filial: FilialDep,
    usuario: UsuarioDep,
):
    from app.deps import RANK
    from app.services import variacao_service

    # Preço por variante é decisão de gerência (mesma regra do PUT de produto).
    if (
        any(v.preco_venda is not None for v in payload.variacoes)
        and RANK.get(usuario.nivel_acesso, 0) < RANK[NivelAcesso.GERENTE]
    ):
        raise HTTPException(
            status_code=403,
            detail="Acesso negado: apenas gerência pode definir preços.",
        )
    criados = variacao_service.gerar(
        db, filial_id=filial, dados=payload, usuario_id=usuario.id
    )
    return ItemResponse(data=[ProdutoOut.model_validate(p) for p in criados])


@router.post("/produtos/{item_id}/propagar-preco")
def propagar_preco_variantes(
    item_id: int, db: DbDep, filial: FilialDep, usuario: UsuarioDep
):
    """Propaga preço/custo/mínimo do pai às variantes ativas (GERENTE+)."""
    from app.deps import RANK

    if RANK.get(usuario.nivel_acesso, 0) < RANK[NivelAcesso.GERENTE]:
        raise HTTPException(
            status_code=403,
            detail="Acesso negado: apenas gerência pode alterar preços.",
        )
    from app.services import variacao_service

    total = variacao_service.propagar_preco(
        db, filial_id=filial, pai_id=item_id, usuario_id=usuario.id
    )
    return {"data": {"produto_id": item_id, "variantes_atualizadas": total}}


@router.get("/produtos/buscar-sku/{termo}", response_model=ItemResponse[ProdutoOut])
def buscar_sku(termo: str, db: DbDep, filial: FilialDep):
    from app.services import variacao_service

    produto = variacao_service.buscar_por_sku(db, filial_id=filial, termo=termo)
    if produto is None:
        raise HTTPException(404, "Produto/variante não encontrado por SKU.")
    return ItemResponse(data=ProdutoOut.model_validate(produto))


def registrar(api: APIRouter) -> None:
    api.include_router(router)
