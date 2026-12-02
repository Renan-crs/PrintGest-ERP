"""Inquilino (tenant) da instalação no banco compartilhado.

O projeto Neon do PrintGest é ÚNICO e atende várias gráficas. O inquilino que
esta instalação (daemon) serve é a `empresa` do CNPJ — nesta ordem:

1. `PRINTGEST_EMPRESA_CNPJ` no `.env` (explícito; dev/instalador);
2. o CNPJ gravado no cofre local da máquina na primeira ativação
   (`cofre_maquina`, o mesmo arquivo de recuperação da licença) — é o que
   faz o **instalador universal** funcionar: o CNPJ é informado na tela de
   ativação do aplicativo (como a chave de produto do Office), não no
   instalador;
3. sem nenhum dos dois, modo single-tenant legado (dev/demo): todas as
   funções devolvem "sem escopo" e o comportamento é o de antes.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import true
from sqlalchemy.orm import Session

from app.core import cnpj as cnpj_util
from app.core import cofre_maquina
from app.core.config import settings
from app.models.core import Empresa, Filial, Usuario

logger = logging.getLogger(__name__)


def cnpj_do_tenant() -> str:
    """CNPJ do inquilino ('' = single-tenant legado).

    Ordem: `.env` → cofre local da máquina (1ª ativação) → legado.
    """
    cnpj = cnpj_util.normalizar(settings.empresa_cnpj)
    if cnpj:
        return cnpj
    material = cofre_maquina.ler()
    return cnpj_util.normalizar(material.get("cnpj")) if material else ""


def _id_do_cnpj(db: Session, cnpj: str) -> int | None:
    return db.query(Empresa.id).filter(Empresa.cnpj == cnpj).scalar()


def empresa_id_do_tenant(db: Session) -> int | None:
    """`empresa.id` do inquilino; `None` quando sem inquilino configurado."""
    cnpj = cnpj_do_tenant()
    if not cnpj:
        return None
    return _id_do_cnpj(db, cnpj)


def filiais_do_tenant(db: Session) -> list[int]:
    """Ids das filiais do inquilino (`[]` no modo legado)."""
    empresa_id = empresa_id_do_tenant(db)
    if empresa_id is None:
        return []
    return [
        id_
        for (id_,) in db.query(Filial.id).filter(Filial.empresa_id == empresa_id).all()
    ]


def escopo_filiais(db: Session, filial_id: int | None) -> list[int] | None:
    """Filiais visíveis ao usuário — `None` significa "sem escopo".

    * `filial_id` informado → somente aquela filial;
    * `filial_id` nulo (usuário da **matriz**/gestor) → **todas as filiais do
      próprio inquilino** — nunca de outra empresa;
    * inquilino sem filiais → lista vazia (não vê dado nenhum);
    * sem inquilino configurado (single-tenant legado) → `None` (sem escopo).
    """
    if filial_id is not None:
        return [filial_id]
    cnpj = cnpj_do_tenant()
    if not cnpj:
        return None
    return [
        id_
        for (id_,) in db.query(Filial.id)
        .join(Empresa, Filial.empresa_id == Empresa.id)
        .filter(Empresa.cnpj == cnpj)
        .order_by(Filial.id)
        .all()
    ]


def filial_matriz_do_tenant(db: Session) -> int | None:
    """Filial MATRIZ do inquilino — destino das escritas do gestor/matriz.

    A matriz é a filial com `papel='MATRIZ'`; quando o papel não foi definido
    (só a ativação do RedGest o grava), cai na PRIMEIRA filial do inquilino —
    que é a que o bootstrap cria como "Matriz".

    `None` quando não há inquilino configurado (single-tenant legado).
    """
    cnpj = cnpj_do_tenant()
    if not cnpj:
        return None
    filiais = (
        db.query(Filial.id, Filial.papel)
        .join(Empresa, Filial.empresa_id == Empresa.id)
        .filter(Empresa.cnpj == cnpj)
        .order_by(Filial.id)
        .all()
    )
    if not filiais:
        return None
    for id_, papel in filiais:
        if str(papel or "").strip().upper() == "MATRIZ":
            return id_
    return filiais[0][0]


def primeira_filial(db: Session) -> int | None:
    """Id da primeira filial do banco (modo single-tenant legado)."""
    return db.query(Filial.id).order_by(Filial.id).first()


def filial_de_gravacao(db: Session, filial_id: int | None) -> int | None:
    """Filial onde GRAVAR: a do usuário ou a MATRIZ do próprio inquilino.

    Usuário da matriz/gestor (`filial_id` NULO) grava na matriz do inquilino:
    registro com filial NULO não pertence a nenhuma empresa (some das listas e
    da fila de consolidação).
    """
    if filial_id is not None:
        return filial_id
    return filial_matriz_do_tenant(db) or primeira_filial(db)


def criterio_filial(db: Session, coluna: Any, filial_id: int | None) -> Any:
    """Critério SQL de escopo por filial/inquilino.

    * `filial_id` informado → `coluna == filial_id` (comportamento de sempre);
    * `filial_id` NULO (gestor/matriz) → `coluna IN (filiais do SEU inquilino)`
      — `coluna == NULL` nunca casaria e devolveria vazio;
    * sem inquilino (single-tenant legado) → sem filtro.
    """
    if filial_id is not None:
        return coluna == filial_id
    escopo = escopo_filiais(db, filial_id)
    if escopo is None:
        return true()
    return coluna.in_(escopo)


def usuario_por_login(db: Session, login: str) -> Usuario | None:
    """Busca o usuário DENTRO do inquilino (mesmo login em gráficas distintas).

    O **gestor/matriz** (`filial_id` NULO) não pertence a nenhuma filial — logo
    não é atribuível a um inquilino pelo vínculo da filial. Ele entra como o
    gestor desta instalação (é quem enxerga o inquilino inteiro), mas só
    quando é ÚNICO com aquele login: login ambíguo entre empresas seria uma
    fuga entre inquilinos.

    No modo legado, busca global — o `usuario.login` era globalmente único nas
    bases antigas.
    """
    consulta = db.query(Usuario).filter(Usuario.login == login)
    filiais = filiais_do_tenant(db)
    if not filiais:
        return consulta.order_by(Usuario.id).first()
    do_inquilino = (
        consulta.filter(Usuario.filial_id.in_(filiais)).order_by(Usuario.id).first()
    )
    if do_inquilino is not None:
        return do_inquilino
    gestores = (
        consulta.filter(Usuario.filial_id.is_(None)).order_by(Usuario.id).all()
    )
    if len(gestores) == 1:
        return gestores[0]
    if len(gestores) > 1:
        logger.warning(
            "Login '%s' com %d gestores (filial NULO) — ambíguo entre "
            "inquilinos; login recusado.",
            login,
            len(gestores),
        )
    return None
