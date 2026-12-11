"""Agregações da tela de Relatórios (gerencial, somente leitura).

Todas respeitam o escopo de filial/inquilino (`tenants.criterio_filial`) e o
período por `dias` retroativos a partir de hoje. Vendas canceladas ficam fora
dos rankings; OS/orçamentos cancelados/convertidos ficam fora de serviços.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.cadastros import Cliente, Produto
from app.models.enums import StatusOs, StatusVenda
from app.models.movimento import OrdemServico, OrdemServicoItem, VendaBalcao
from app.services import tenants


def _inicio(dias: int) -> date:
    return date.today() - timedelta(days=max(1, dias) - 1)


def clientes_mais_compram(
    db: Session, *, filial_id: int | None, dias: int = 90, limite: int = 20
) -> list[dict]:
    """Ranking de clientes por valor/compras no período (venda de balcão OK)."""
    linhas = (
        db.query(
            VendaBalcao.cliente_id,
            Cliente.nome_razao,
            VendaBalcao.cliente_nome_avulso,
            func.count(VendaBalcao.id),
            func.coalesce(func.sum(VendaBalcao.valor_total), 0),
            func.max(VendaBalcao.data_venda),
        )
        .outerjoin(Cliente, VendaBalcao.cliente_id == Cliente.id)
        .filter(
            tenants.criterio_filial(db, VendaBalcao.filial_id, filial_id),
            VendaBalcao.status == StatusVenda.OK,
            VendaBalcao.data_venda >= _inicio(dias),
        )
        .group_by(
            VendaBalcao.cliente_id,
            Cliente.nome_razao,
            VendaBalcao.cliente_nome_avulso,
        )
        .order_by(func.coalesce(func.sum(VendaBalcao.valor_total), 0).desc())
        .limit(max(1, limite))
        .all()
    )
    return [
        {
            "cliente_id": cliente_id,
            "nome": nome or avulso or "—",
            "compras": int(qtd or 0),
            "valor_total": Decimal(str(valor or 0)),
            "ultima_compra": ultima,
        }
        for cliente_id, nome, avulso, qtd, valor, ultima in linhas
    ]


def servicos_mais_executados(
    db: Session, *, filial_id: int | None, dias: int = 90, limite: int = 20
) -> list[dict]:
    """Frequência/receita por produto ou descrição avulsa nos itens de OS."""
    linhas = (
        db.query(
            OrdemServicoItem.produto_id,
            Produto.nome,
            OrdemServicoItem.descricao_avulsa,
            func.coalesce(func.sum(OrdemServicoItem.quantidade), 0),
            func.coalesce(func.sum(OrdemServicoItem.valor_total), 0),
            func.count(OrdemServicoItem.id),
        )
        .join(OrdemServico, OrdemServicoItem.ordem_servico_id == OrdemServico.id)
        .outerjoin(Produto, OrdemServicoItem.produto_id == Produto.id)
        .filter(
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
            ~OrdemServico.status.in_([StatusOs.CANCELADO, StatusOs.CONVERTIDO]),
            OrdemServico.data_emissao >= _inicio(dias),
        )
        .group_by(
            OrdemServicoItem.produto_id,
            Produto.nome,
            OrdemServicoItem.descricao_avulsa,
        )
        .order_by(func.count(OrdemServicoItem.id).desc())
        .limit(max(1, limite))
        .all()
    )
    return [
        {
            "produto_id": produto_id,
            "nome": nome or descricao or "—",
            "quantidade": Decimal(str(qtd or 0)),
            "receita": Decimal(str(receita or 0)),
            "ocorrencias": int(ocorrencias or 0),
        }
        for produto_id, nome, descricao, qtd, receita, ocorrencias in linhas
    ]


def aniversariantes(
    db: Session, *, filial_id: int | None, mes: int | None = None
) -> list[dict]:
    """Clientes com aniversário no mês (idade que completam no ano corrente)."""
    hoje = date.today()
    alvo = mes or hoje.month
    linhas = (
        db.query(Cliente)
        .filter(
            tenants.criterio_filial(db, Cliente.filial_id, filial_id),
            Cliente.ativo.is_(True),
            Cliente.data_nascimento.isnot(None),
            func.extract("month", Cliente.data_nascimento) == alvo,
        )
        .order_by(
            func.extract("day", Cliente.data_nascimento).asc(), Cliente.nome_razao.asc()
        )
        .all()
    )
    resultado: list[dict] = []
    for c in linhas:
        nasc = c.data_nascimento
        if nasc is None:
            continue
        resultado.append(
            {
                "cliente_id": c.id,
                "nome": c.nome_razao,
                "dia": nasc.day,
                "data_nascimento": nasc,
                "idade_no_aniversario": hoje.year - nasc.year,
                "telefone": c.telefone,
                "celular": c.celular,
                "email": c.email,
            }
        )
    return resultado
