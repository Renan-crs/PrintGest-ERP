"""Serviços de Configuração (PRD §1.8 / telas_e_fluxos §1.8, §2.6).

- **Empresa / Personalização:** leitura e atualização parcial da tabela
  `empresa` (cadastro fiscal, endereço, contato, logotipo/fundo e impressoras).
- **Reajuste de Preços em Bloco:** o produto ganha uma **prévia** (`simular`) e
  só então um `aplicar` que exige a **senha** do admin, grava a trilha de
  auditoria em `preco_reajuste_historico` e é transacional por requisição.

Produtos com `bloqueado_reajuste` (schema.sql, §8.1) são **pulados**: a prévia os
conta em `bloqueados` e o `aplicar` não os toca.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import cnpj as cnpj_util
from app.core.security import verify_password
from app.models.cadastros import Produto
from app.models.config import PrecoReajusteHistorico
from app.models.core import Empresa, Filial, Usuario
from app.models.fiscal import IbsCbsAliquota
from app.services import tenants

_DUAS_CASAS = Decimal("0.01")
_MAX_ITENS_PREVIA = 500


# --------------------------------------------------------------------- empresa
def empresa_atual(db: Session, *, filial_id: int | None) -> Empresa:
    """Empresa da filial informada — sempre a do **inquilino desta instalação**.

    * filial válida → a empresa dela;
    * filial inexistente (ou gestor/matriz) → a empresa do CNPJ do inquilino;
    * sem CNPJ configurado (single-tenant legado) → a primeira empresa ativa.

    O fallback global (primeira empresa ativa do banco) nunca é usado quando
    há inquilino configurado: no Neon compartilhado ele devolveria o cadastro
    fiscal de OUTRA empresa.
    """
    filial = db.get(Filial, filial_id) if filial_id is not None else None
    empresa = None
    if filial is not None and filial.empresa_id:
        empresa = db.get(Empresa, filial.empresa_id)
    if empresa is None:
        empresa_id = tenants.empresa_id_do_tenant(db)
        if empresa_id is not None:
            empresa = db.get(Empresa, empresa_id)
    if empresa is None and not tenants.inquilino_configurado():
        # Single-tenant legado: primeira empresa ativa (comportamento antigo).
        empresa = (
            db.query(Empresa)
            .filter(Empresa.ativa.is_(True))
            .order_by(Empresa.id.asc())
            .first()
        )
    if empresa is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Empresa não cadastrada.",
        )
    return empresa


# Colunas NOT NULL de `empresa` (schema.sql): um `null` vindo da UI não pode
# apagá-las — o campo é simplesmente ignorado.
_CAMPOS_OBRIGATORIOS = {"razao_social", "cnpj", "ambiente_fiscal", "ativa"}


def atualizar_empresa(db: Session, *, filial_id: int | None, dados: dict) -> Empresa:
    empresa = empresa_atual(db, filial_id=filial_id)
    for chave, valor in dados.items():
        if valor is None and chave in _CAMPOS_OBRIGATORIOS:
            continue
        # CHAR(14): normalização central (sem máscara, com letras quando aplicável).
        if chave == "cnpj" and valor is not None:
            valor = cnpj_util.normalizar(valor)
        setattr(empresa, chave, valor)
    db.commit()
    db.refresh(empresa)
    return empresa


# --------------------------------------------------------------- IBS/CBS (LC 214)
def aliquotas_ibs_cbs(db: Session, *, filial_id: int) -> list:
    empresa = empresa_atual(db, filial_id=filial_id)
    return (
        db.query(IbsCbsAliquota)
        .filter(IbsCbsAliquota.empresa_id == empresa.id)
        .order_by(IbsCbsAliquota.vigencia_inicio.desc(), IbsCbsAliquota.id.desc())
        .all()
    )


def criar_aliquota_ibs_cbs(
    db: Session, *, filial_id: int, dados, usuario_id: int
) -> IbsCbsAliquota:
    """Grava alíquota informada pelo contador — nunca inventa valor padrão."""
    empresa = empresa_atual(db, filial_id=filial_id)
    informadas = (dados.cbs_pct, dados.ibs_uf_pct, dados.ibs_municipio_pct)
    if all(valor is None for valor in informadas):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Informe ao menos uma alíquota (CBS, IBS-UF ou IBS-município).",
        )
    inicio = dados.vigencia_inicio or datetime.now(UTC)
    if dados.vigencia_fim is not None and dados.vigencia_fim <= inicio:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="vigencia_fim deve ser maior que vigencia_inicio.",
        )
    aliquota = IbsCbsAliquota(
        empresa_id=empresa.id,
        cnae=dados.cnae.strip(),
        cbs_pct=dados.cbs_pct,
        ibs_uf_pct=dados.ibs_uf_pct,
        ibs_municipio_pct=dados.ibs_municipio_pct,
        vigencia_inicio=inicio,
        vigencia_fim=dados.vigencia_fim,
        fonte=dados.fonte or "contador",
        observacoes=dados.observacoes,
        usuario_id=usuario_id,
    )
    db.add(aliquota)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe alíquota para este CNAE/vigência.",
        ) from exc
    db.refresh(aliquota)
    return aliquota


def encerrar_aliquota_ibs_cbs(
    db: Session, *, filial_id: int, aliquota_id: int
) -> IbsCbsAliquota:
    empresa = empresa_atual(db, filial_id=filial_id)
    aliquota = (
        db.query(IbsCbsAliquota)
        .filter(
            IbsCbsAliquota.id == aliquota_id,
            IbsCbsAliquota.empresa_id == empresa.id,
        )
        .first()
    )
    if aliquota is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Alíquota não encontrada."
        )
    # Vigência futura: encerrar "agora" deixaria fim < início. Nesse caso o
    # encerramento é imediatamente após o início (a alíquota nunca vigora).
    agora = datetime.now(UTC)
    aliquota.vigencia_fim = (
        agora
        if agora > aliquota.vigencia_inicio
        else aliquota.vigencia_inicio + timedelta(seconds=1)
    )
    db.commit()
    db.refresh(aliquota)
    return aliquota


def aliquota_vigente(
    db: Session, *, empresa_id: int, data: datetime | None = None
) -> IbsCbsAliquota | None:
    """Alíquota vigente na data — usada para exibir/calcular localmente."""
    referencia = data or datetime.now(UTC)
    return (
        db.query(IbsCbsAliquota)
        .filter(
            IbsCbsAliquota.empresa_id == empresa_id,
            IbsCbsAliquota.vigencia_inicio <= referencia,
            or_(
                IbsCbsAliquota.vigencia_fim.is_(None),
                IbsCbsAliquota.vigencia_fim > referencia,
            ),
        )
        .order_by(IbsCbsAliquota.vigencia_inicio.desc(), IbsCbsAliquota.id.desc())
        .first()
    )


# -------------------------------------------------------------------- reajuste
def _rotulo_criterio(criterio: str, categoria_id: int | None) -> str:
    # Formato do schema.sql: 'todos' | 'categoria:<id>'.
    if criterio == "categoria":
        return f"categoria:{categoria_id}"
    return "todos"


def _produtos_da_selecao(
    db: Session, *, filial_id: int, criterio: str, categoria_id: int | None
) -> list[Produto]:
    query = db.query(Produto).filter(
        tenants.criterio_filial(db, Produto.filial_id, filial_id)
    )
    if criterio == "categoria":
        query = query.filter(Produto.categoria_id == categoria_id)
    return query.order_by(Produto.nome.asc(), Produto.id.asc()).all()


def _novo_preco(preco: Decimal, tipo: str, valor: Decimal) -> Decimal:
    if tipo == "percentual":
        novo = preco * (Decimal(1) + valor / Decimal(100))
    else:
        novo = preco + valor
    if novo < 0:
        novo = Decimal(0)
    return novo.quantize(_DUAS_CASAS, rounding=ROUND_HALF_UP)


def _validar(criterio: str, categoria_id: int | None) -> None:
    if criterio == "categoria" and categoria_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selecione a categoria do reajuste.",
        )


def simular(
    db: Session,
    *,
    filial_id: int,
    criterio: str,
    categoria_id: int | None,
    tipo_reajuste: str,
    valor: Decimal,
) -> dict:
    _validar(criterio, categoria_id)
    produtos = _produtos_da_selecao(
        db, filial_id=filial_id, criterio=criterio, categoria_id=categoria_id
    )
    itens: list[dict] = []
    bloqueados = 0
    for produto in produtos:
        if produto.bloqueado_reajuste:
            bloqueados += 1
            continue
        antes = Decimal(produto.preco_venda)
        itens.append(
            {
                "produto_id": produto.id,
                "codigo": produto.codigo,
                "nome": produto.nome,
                "preco_antes": antes,
                "preco_depois": _novo_preco(antes, tipo_reajuste, valor),
            }
        )
    return {
        "total": len(produtos),
        "afetados": len(itens),
        "bloqueados": bloqueados,
        "itens": itens[:_MAX_ITENS_PREVIA],
    }


def aplicar(
    db: Session,
    *,
    filial_id: int,
    usuario: Usuario,
    criterio: str,
    categoria_id: int | None,
    tipo_reajuste: str,
    valor: Decimal,
    senha: str,
) -> dict:
    _validar(criterio, categoria_id)
    # A senha é a do admin autenticado — não trafega nem é comparada em claro.
    if not verify_password(senha, usuario.senha_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Senha incorreta. O reajuste não foi aplicado.",
        )

    produtos = _produtos_da_selecao(
        db, filial_id=filial_id, criterio=criterio, categoria_id=categoria_id
    )
    elegiveis = [p for p in produtos if not p.bloqueado_reajuste]
    if not elegiveis:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nenhum produto elegível para o reajuste.",
        )

    detalhes: list[dict] = []
    for produto in elegiveis:
        antes = Decimal(produto.preco_venda)
        depois = _novo_preco(antes, tipo_reajuste, valor)
        produto.preco_venda = depois
        detalhes.append(
            {
                "produto_id": produto.id,
                "codigo": produto.codigo,
                "nome": produto.nome,
                "preco_antes": str(antes),
                "preco_depois": str(depois),
            }
        )

    historico = PrecoReajusteHistorico(
        filial_id=tenants.filial_de_gravacao(db, filial_id),
        usuario_id=usuario.id,
        tipo_reajuste=tipo_reajuste,
        valor_reajuste=valor,
        criterio=_rotulo_criterio(criterio, categoria_id),
        itens_afetados=len(elegiveis),
        detalhes=detalhes,
    )
    db.add(historico)
    db.commit()
    db.refresh(historico)
    return {
        "historico_id": historico.id,
        "afetados": historico.itens_afetados,
        "executado_em": historico.executado_em,
    }


def listar_historico(
    db: Session, *, filial_id: int, limit: int = 20, offset: int = 0
) -> tuple[list[PrecoReajusteHistorico], int]:
    query = db.query(PrecoReajusteHistorico).filter(
        tenants.criterio_filial(db, PrecoReajusteHistorico.filial_id, filial_id)
    )
    total = query.count()
    itens = (
        query.order_by(
            PrecoReajusteHistorico.executado_em.desc(),
            PrecoReajusteHistorico.id.desc(),
        )
        .limit(limit)
        .offset(offset)
        .all()
    )
    return itens, total
