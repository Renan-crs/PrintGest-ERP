"""Routers de usuários do sistema — gestão restrita a ADMIN (RBAC §5)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import false as sa_false
from sqlalchemy import or_
from sqlalchemy.sql.elements import ColumnElement

from app.core.security import hash_password
from app.deps import RANK, DbDep, FilialDep, UsuarioDep, require_nivel
from app.models.core import Filial, Usuario
from app.models.enums import NivelAcesso
from app.schemas import ItemResponse, ListaResponse
from app.schemas.common import MetaPaginacao
from app.schemas.usuarios import UsuarioCreate, UsuarioOut, UsuarioUpdate
from app.services import tenants
from app.services.auth_service import preparar_codigo_primeiro_acesso, revogar_sessoes
from app.services.crud import atualizar, criar, desativar
from app.services.funcionario_service import (
    aplicar_estado_ativo,
    sincronizar_para_funcionario,
)

router = APIRouter(
    prefix="/usuarios",
    tags=["usuários"],
    dependencies=[Depends(require_nivel(NivelAcesso.ADMIN))],
)


def _escopo(db: DbDep, usuario: Usuario | None = None):
    """Usuários do INQUILINO desta instalação (legado: todos).

    * inquilino com filiais → usuários dessas filiais;
    * o **gestor/matriz** (`filial_id` NULO) não pertence a nenhuma filial:
      entra **apenas o próprio usuário autenticado** (é o gestor desta
      instalação). Contar gestores no banco inteiro faria o gestor do
      próprio inquilino SUMIR da gestão em multi-tenant (cada empresa tem o
      seu) — e o gestor de outra empresa nunca entra no recorte;
    * inquilino SEM filiais (CNPJ configurado, empresa sem filial) → só o
      próprio gestor — sem filtro, a listagem devolveria os usuários de
      todas as empresas do banco compartilhado (vazamento);
    * sem CNPJ (single-tenant legado) → todos (comportamento antigo).
    """
    consulta = db.query(Usuario)
    if not tenants.inquilino_configurado():
        return consulta
    # Anotado explicitamente: `in_()` devolve `BinaryExpression` e `==`
    # devolve `ColumnElement` — sem a anotação o mypy infere o tipo do
    # primeiro `append` e rejeita o segundo.
    condicoes: list[ColumnElement[bool]] = []
    filiais = tenants.filiais_do_tenant(db)
    if filiais:
        condicoes.append(Usuario.filial_id.in_(filiais))
    if usuario is not None and usuario.filial_id is None:
        condicoes.append(Usuario.id == usuario.id)
    if not condicoes:
        return consulta.filter(sa_false())
    return consulta.filter(or_(*condicoes))


def _buscar_no_escopo(
    db: DbDep, item_id: int, usuario: Usuario | None = None
) -> Usuario:
    """Busca por id dentro do inquilino; 404 se não pertencer a ele."""
    alvo = _escopo(db, usuario).filter(Usuario.id == item_id).first()
    if alvo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuário não encontrado.",
        )
    return alvo


def _garantir_nao_auto_lockout(
    db: DbDep, usuario_atual: Usuario, item_id: int, body: UsuarioUpdate
) -> None:
    """Impede que um admin desative/rebaixe a si mesmo e lock-out o sistema.

    P13 (RBAC) e P16 (anti-lockout): o usuário autenticado não pode remover o
    próprio acesso — seja desativando, excluindo ou rebaixando o próprio nível.
    """
    if item_id != usuario_atual.id:
        return
    alvo = db.get(Usuario, item_id) or usuario_atual
    dados = body.model_dump(exclude_unset=True)
    if dados.get("ativo") is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Você não pode desativar o próprio usuário.",
        )
    novo_nivel = dados.get("nivel_acesso")
    if novo_nivel is not None and RANK[novo_nivel] < RANK[alvo.nivel_acesso]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Você não pode rebaixar o próprio nível de acesso.",
        )


@router.get("")
def lista(
    db: DbDep,
    usuario: UsuarioDep,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ListaResponse[UsuarioOut]:
    query = _escopo(db, usuario)
    termo = (q or "").strip()
    if termo:
        query = query.filter(
            or_(
                Usuario.nome.ilike(f"%{termo}%"),
                Usuario.login.ilike(f"%{termo}%"),
                Usuario.email.ilike(f"%{termo}%"),
            )
        )
    total = query.count()
    limite = min(max(limit, 1), 200)
    desloc = max(offset, 0)
    itens = query.order_by(Usuario.id.desc()).limit(limite).offset(desloc).all()
    return ListaResponse(
        data=[UsuarioOut.model_validate(u) for u in itens],
        meta=MetaPaginacao(total=total, limit=limite, offset=desloc),
    )


@router.get("/{item_id}")
def detalhe(item_id: int, db: DbDep, usuario: UsuarioDep) -> ItemResponse[UsuarioOut]:
    return ItemResponse(
        data=UsuarioOut.model_validate(_buscar_no_escopo(db, item_id, usuario))
    )


@router.post("")
def criar_usuario(
    body: UsuarioCreate, db: DbDep, filial: FilialDep
) -> ItemResponse[UsuarioOut]:
    dados = body.model_dump()
    senha = dados.pop("senha")
    dados["senha_hash"] = hash_password(senha)
    # Multi-tenant: o usuário nasce NA filial do inquilino — o corpo do
    # request não escolhe filial (mesma regra da factory de cadastros).
    # O gestor da matriz (`filial_id` nulo) cria o usuário na MATRIZ do
    # próprio inquilino: usuário sem filial não pertence a nenhuma empresa e
    # não apareceria na gestão de usuários. Sem matriz do inquilino, a
    # gravação é recusada (409) em vez de cair na filial de outra empresa.
    dados["filial_id"] = tenants.filial_de_gravacao(db, filial)
    filial_gravacao = db.get(Filial, dados["filial_id"])
    dados["empresa_id"] = filial_gravacao.empresa_id if filial_gravacao else None
    return ItemResponse(data=UsuarioOut.model_validate(criar(db, Usuario, dados)))


@router.put("/{item_id}")
def atualizar_usuario(
    item_id: int,
    body: UsuarioUpdate,
    db: DbDep,
    usuario: UsuarioDep,
    authorization: Annotated[str | None, Header()] = None,
) -> ItemResponse[UsuarioOut]:
    _garantir_nao_auto_lockout(db, usuario, item_id, body)
    alvo = _buscar_no_escopo(db, item_id, usuario)  # 404 se fora do inquilino
    dados = body.model_dump(exclude_unset=True)
    # Trocar de filial moveria o usuário para outro inquilino — proibido.
    dados.pop("filial_id", None)
    # Nome/e-mail são a mesma pessoa nas duas telas: espelha no funcionário.
    sincronizar_para_funcionario(db, alvo, dados)
    # Ativar/desativar a conta ativa/desativa o funcionário vinculado (e vice-versa).
    if "ativo" in dados:
        aplicar_estado_ativo(db, usuario=alvo, ativo=bool(dados.get("ativo")))
    redefine_senha = "senha" in dados
    if redefine_senha:
        dados["senha_hash"] = hash_password(dados.pop("senha"))
        # A4: redefinir a senha também resolve o estado de acesso — limpa as
        # tentativas falhas, o bloqueio temporário e a exigência de primeiro
        # acesso (senão o usuário continuaria 423/407 após a nova senha).
        dados["falhas_login"] = 0
        dados["bloqueado_em"] = None
        dados["primeiro_acesso"] = False
        dados["codigo_primeiro_acesso_hash"] = None
        dados["codigo_primeiro_acesso_expira_em"] = None
    # O registro JÁ validado no escopo acima é entregue ao crud: o gestor
    # (`filial_id` NULO) não é localizável por `IN (filiais do tenant)`.
    atualizado = atualizar(db, Usuario, item_id, dados, item=alvo)
    if redefine_senha:
        # P13/P16: encerra as demais sessões do alvo, preservando a que executou
        # a operação (um admin resetando a própria senha não perde o acesso).
        token_atual = (authorization or "").removeprefix("Bearer ").strip() or None
        revogar_sessoes(db, item_id, preservar_token=token_atual)
    return ItemResponse(data=UsuarioOut.model_validate(atualizado))


@router.post("/{item_id}/desbloquear")
def desbloquear_usuario(
    item_id: int, db: DbDep, usuario: UsuarioDep
) -> ItemResponse[UsuarioOut]:
    """A11: desbloqueia um usuário após excesso de tentativas falhas.

    Limpa apenas o estado de lockout (`falhas_login`/`bloqueado_em`); senha e
    primeiro acesso permanecem intactos. Restrito a ADMIN pelo router.
    """
    alvo = _buscar_no_escopo(db, item_id, usuario)  # 404 se fora do inquilino
    alvo.falhas_login = 0
    alvo.bloqueado_em = None
    db.commit()
    db.refresh(alvo)
    return ItemResponse(data=UsuarioOut.model_validate(alvo))


@router.post("/{item_id}/gerar-codigo-primeiro-acesso")
def gerar_codigo_primeiro_acesso(
    item_id: int, db: DbDep, usuario: UsuarioDep
) -> ItemResponse[dict]:
    """Emite (ou rotaciona) o código de posse de quem está em 1º acesso.

    Fecha a janela legada: conta pré-P1 sem código passa a exigi-lo. O
    código claro volta UMA vez nesta resposta para o admin entregar ao
    usuário; no banco fica só o hash (7 dias).
    """
    alvo = _buscar_no_escopo(db, item_id, usuario)  # 404 se fora do inquilino
    if not alvo.primeiro_acesso:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Usuário não está em primeiro acesso.",
        )
    codigo = preparar_codigo_primeiro_acesso(alvo)
    db.commit()
    return ItemResponse(
        data={
            "codigo": codigo,
            "expira_em": alvo.codigo_primeiro_acesso_expira_em,
        }
    )


@router.delete("/{item_id}", status_code=204)
def remover(item_id: int, db: DbDep, usuario: UsuarioDep) -> None:
    if item_id == usuario.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Você não pode excluir o próprio usuário.",
        )
    alvo = _buscar_no_escopo(db, item_id, usuario)  # 404 se fora do inquilino
    # Ciclo único: excluir a conta também desativa o funcionário vinculado e
    # encerra as sessões (o commit é o de `desativar`, na mesma transação).
    aplicar_estado_ativo(db, usuario=alvo, ativo=False)
    desativar(db, Usuario, item_id, item=alvo)
