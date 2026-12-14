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

from fastapi import HTTPException, status
from sqlalchemy import func, true
from sqlalchemy.orm import Session

from app.core import cnpj as cnpj_util
from app.core import cofre_maquina
from app.core.config import settings
from app.models.core import Empresa, Filial, Usuario

logger = logging.getLogger(__name__)

# Cache do CNPJ lido do cofre local: `(caminho, mtime, cnpj)`.
# `cnpj_do_tenant()` é chamado em praticamente todo filtro de escopo e ler o
# cofre significa decryptar com DPAPI (~5 ms) — sem cache, um painel da
# matriz fazia dezenas de leituras do arquivo. A invalidação é por
# caminho+mtime: arquivo trocado (ativação) ou apagado (desinstalação/
# isolamento de teste) invalida na hora.
_CACHE_COFRE: tuple[str, float, str] | None = None

#: O aviso de "fallback global com N empresas" só sai uma vez por processo.
#: Precisa EXISTIR: sem a definição, o `global` abaixo deixaria o nome sem
#: valor e a leitura levantaria `NameError` em qualquer banco com mais de
#: uma empresa (ou seja, exatamente no multi-tenant).
_FALLBACK_AVISADO = False


def _cnpj_do_cofre() -> str:
    """CNPJ do cofre local da máquina (com cache invalidado por mtime)."""
    global _CACHE_COFRE
    caminho = cofre_maquina.caminho()
    try:
        mtime = caminho.stat().st_mtime
    except OSError:
        mtime = -1.0
    if _CACHE_COFRE is not None and _CACHE_COFRE[:2] == (str(caminho), mtime):
        return _CACHE_COFRE[2]
    material = cofre_maquina.ler()
    cnpj = cnpj_util.normalizar(material.get("cnpj")) if material else ""
    _CACHE_COFRE = (str(caminho), mtime, cnpj)
    return cnpj


def cnpj_do_tenant() -> str:
    """CNPJ do inquilino ('' = single-tenant legado).

    Ordem: `.env` → cofre local da máquina (1ª ativação) → legado.
    """
    cnpj = cnpj_util.normalizar(settings.empresa_cnpj)
    if cnpj:
        return cnpj
    return _cnpj_do_cofre()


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


def filiais_permitidas(db: Session, filial_id: int | None) -> set[int] | None:
    """Filiais que o usuário pode alcançar — `None` significa "sem restrição".

    * usuário de filial → a própria filial;
    * gestor/matriz (`filial_id` NULO) → todas as filiais do SEU inquilino;
    * single-tenant legado (sem CNPJ) → `None` (sem filtro).

    Use em comparações Python (`x.filial_id in ...`): no modo legado, a
    lista seria `[None]` (o `filial_id` cru do gestor) e nenhum registro
    casaria — o filtro zeraria o resultado em vez de não filtrar.
    """
    escopo = escopo_filiais(db, filial_id)
    if escopo is None:
        return None
    return set(escopo)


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
    """Id da primeira filial do banco (modo single-tenant legado).

    **Fallback GLOBAL** — só é seguro quando o banco é de UMA única empresa
    (instalação local/dev). Num banco compartilhado, o CNPJ do inquilino vem
    do `.env` da instalação ou do cofre local (`cnpj_do_tenant`) e este
    fallback nunca é usado; a ativação da licença grava o CNPJ no cofre
    (`cofre_maquina.salvar_tenant`), e sem licença o app fica em modo
    leitura (nenhuma escrita). Ainda assim, se o banco tiver mais de uma
    empresa, o fallback avisa no log — escrever na filial de outra empresa
    seria vazamento entre inquilinos.
    """
    global _FALLBACK_AVISADO
    empresas = db.query(func.count(Empresa.id)).scalar() or 0
    if empresas > 1 and not _FALLBACK_AVISADO:
        _FALLBACK_AVISADO = True
        logger.warning(
            "Fallback de filial GLOBAL em uso com %d empresas no banco — "
            "configure o CNPJ do inquilino (PRINTGEST_EMPRESA_CNPJ ou cofre "
            "local) para não operar na filial de outra empresa.",
            empresas,
        )
    # `.scalar()` (e nao `.first()`) para devolver o INTEIRO do id: `.first()`
    # numa query de uma coluna devolve uma `Row` (ex.: `(1,)`) e nao o inteiro.
    # A Row ia parar como `filial_id` de gravacao/consulta e estourar no bind
    # do parametro. O `LIMIT 1` e obrigatorio: `scalar()` levanta
    # `MultipleResultsFound` quando a query traz mais de uma linha.
    return db.query(Filial.id).order_by(Filial.id).limit(1).scalar()


def banco_remoto_sem_tenant() -> bool:
    """True quando o banco NÃO é loopback e nenhum tenant foi resolvido.

    Nesse estado o daemon cairia no modo legado (busca global de login no
    banco compartilhado — autentica usuário de qualquer gráfica e resolve
    homônimos para a demo). Em produção isso é fail-closed: sem tenant
    resolvido (`.env` → cofre), banco remoto não serve login nem dados.
    `dev`/`test` ficam de fora (demo/testes locais intencionais).
    """
    from urllib.parse import urlsplit

    if (settings.env or "").strip().lower() in {"dev", "test"}:
        return False
    host = (urlsplit(settings.database_url or "").hostname or "").lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return False
    return not cnpj_do_tenant()


def exigir_tenant_para_banco_remoto() -> None:
    """Falha a subida quando banco remoto está sem tenant resolvido (P0)."""
    if banco_remoto_sem_tenant():
        raise RuntimeError(
            "Banco de dados remoto sem inquilino resolvido: defina "
            "PRINTGEST_EMPRESA_CNPJ no .env deste servidor (ou ative a "
            "licença para gravar o CNPJ no cofre local) e reinicie o "
            "PrintGest. Sem isso, o login cairia no modo legado global do "
            "banco compartilhado."
        )


def inquilino_configurado() -> bool:
    """True quando há CNPJ de inquilino configurado (modo multi-tenant)."""
    return bool(cnpj_do_tenant())


def filial_efetiva(db: Session, filial_id: int | None) -> int | None:
    """Filial sobre a qual a operação ATUA — sem levantar erro.

    * usuário de filial → a própria filial;
    * gestor/matriz (`filial_id` NULO) → a MATRIZ do próprio inquilino;
    * single-tenant legado (sem CNPJ) → a primeira filial do banco;
    * inquilino configurado SEM matriz → `None` (não há onde atuar).

    Usada nas operações de **leitura+escrita** (saldo de estoque, consumo):
    o escopo de LISTAGEM do gestor é amplo (todas as filiais do inquilino),
    mas o saldo que se altera é o da filial efetiva — misturar os dois
    desvia o kardex do saldo real.
    """
    if filial_id is not None:
        return filial_id
    matriz = filial_matriz_do_tenant(db)
    if matriz is not None:
        return matriz
    if not inquilino_configurado():
        return primeira_filial(db)
    return None


def filial_de_gravacao(db: Session, filial_id: int | None) -> int | None:
    """Filial onde GRAVAR: a do usuário ou a MATRIZ do próprio inquilino.

    Usuário da matriz/gestor (`filial_id` NULO) grava na matriz do inquilino:
    registro com filial NULO não pertence a nenhuma empresa (some das listas e
    da fila de consolidação).

    Sem CNPJ configurado (single-tenant legado) cai na primeira filial do
    banco. **Com** CNPJ configurado e SEM matriz do inquilino, a escrita é
    recusada: gravá-la na filial de outra empresa seria vazamento de dados.
    """
    if filial_id is not None:
        return filial_id
    matriz = filial_matriz_do_tenant(db)
    if matriz is not None:
        return matriz
    if not inquilino_configurado():
        return primeira_filial(db)
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            "Nenhuma filial da matriz deste inquilino foi encontrada — "
            "verifique o cadastro da empresa antes de gravar."
        ),
    )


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

    No modo legado (sem CNPJ), busca global — o `usuario.login` era globalmente
    único nas bases antigas.

    **Fail-closed**: com CNPJ configurado e o inquilino SEM filiais, NÃO há
    fallback global (devolveria o usuário homônimo de OUTRA empresa do banco
    compartilhado). Só entra o gestor único (`filial_id` NULO).
    """
    consulta = db.query(Usuario).filter(Usuario.login == login)
    if not inquilino_configurado():
        # Single-tenant legado: comportamento antigo (login global).
        return consulta.order_by(Usuario.id).first()
    filiais = filiais_do_tenant(db)
    empresa_tenant = empresa_id_do_tenant(db)
    if not filiais:
        # Inquilino configurado SEM filiais: só o gestor único pode entrar.
        gestores = _gestores_candidatos(db, consulta, empresa_tenant)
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
    do_inquilino = (
        consulta.filter(Usuario.filial_id.in_(filiais)).order_by(Usuario.id).first()
    )
    if do_inquilino is not None:
        return do_inquilino
    gestores = _gestores_candidatos(db, consulta, empresa_tenant)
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


def _gestores_candidatos(db: Session, consulta, empresa_tenant: int | None):
    """Gestores (filial nula) que podem ser DESTE tenant.

    Com vínculo (`empresa_id`): só os da empresa resolvida. Legados sem
    vínculo (`empresa_id` nulo) seguem candidatos transitórios — a regra
    continua sendo "exatamente um", só que agora restrita ao tenant.
    """
    candidatos = consulta.filter(Usuario.filial_id.is_(None))
    if empresa_tenant is not None:
        from sqlalchemy import or_

        candidatos = candidatos.filter(
            or_(Usuario.empresa_id == empresa_tenant, Usuario.empresa_id.is_(None))
        )
    return candidatos.order_by(Usuario.id).all()


def usuario_do_tenant(db: Session, usuario: Usuario) -> bool:
    """O usuário pertence ao inquilino HOJE resolvido desta instalação?

    Usado na revalidação de sessão a cada requisição: trocar o CNPJ em
    runtime (ou um token emitido noutra instalação sobre o mesmo banco)
    não pode manter viva a sessão de outro inquilino. Sem tenant resolvido
    (legado loopback/dev), nada a conferir. Gestor (filial NULA) segue a
    mesma regra do login: único com aquele login no banco.
    """
    if not inquilino_configurado():
        return True
    cnpj = cnpj_do_tenant()
    if usuario.filial_id is not None:
        filial = db.get(Filial, usuario.filial_id)
        if filial is None:
            return False
        empresa = db.get(Empresa, filial.empresa_id)
        return bool(empresa is not None and cnpj_util.normalizar(empresa.cnpj) == cnpj)
    if usuario.empresa_id is not None:
        return usuario.empresa_id == empresa_id_do_tenant(db)
    consulta = db.query(Usuario).filter(Usuario.login == usuario.login)
    return len(_gestores_candidatos(db, consulta, empresa_id_do_tenant(db))) == 1
