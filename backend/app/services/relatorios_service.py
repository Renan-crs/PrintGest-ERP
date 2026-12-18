"""Agregações da tela de Relatórios (gerencial, somente leitura).

Todas respeitam o escopo de filial/inquilino (`tenants.criterio_filial`) e o
período por `dias` retroativos a partir de hoje. Vendas canceladas ficam fora
dos rankings; OS/orçamentos cancelados/convertidos ficam fora de serviços.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.fuso import hoje_local
from app.models.cadastros import Cliente, Produto
from app.models.enums import StatusOs, StatusVenda, TipoOs
from app.models.movimento import OrdemServico, OrdemServicoItem, VendaBalcao
from app.services import tenants

_STATUS_OS_FORA = (StatusOs.CANCELADO, StatusOs.CONVERTIDO)


def _inicio(dias: int) -> date:
    return hoje_local() - timedelta(days=max(1, dias) - 1)


def _receita_por_dia(
    db: Session, filial_id: int | None, inicio: date, fim: date
) -> dict[date, Decimal]:
    """Definição ÚNICA de venda (U2): balcão OK + OS firmadas.

    Balcão entra por `data_venda` com status OK; OS entra por
    `data_emissao` (coluna Date) só quando `tipo=os` e status não é
    cancelado/convertido — orçamento convertido conta uma vez, como OS.
    Dashboard e Relatórios somam exatamente isto.
    """
    por_dia: dict[date, Decimal] = {}
    for dia, valor in (
        db.query(
            VendaBalcao.data_venda,
            func.coalesce(func.sum(VendaBalcao.valor_total), 0),
        )
        .filter(
            tenants.criterio_filial(db, VendaBalcao.filial_id, filial_id),
            VendaBalcao.status == StatusVenda.OK,
            VendaBalcao.data_venda >= inicio,
            VendaBalcao.data_venda <= fim,
        )
        .group_by(VendaBalcao.data_venda)
    ):
        if dia is not None:
            por_dia[dia] = por_dia.get(dia, Decimal(0)) + Decimal(str(valor or 0))
    for dia, valor in (
        db.query(
            OrdemServico.data_emissao,
            func.coalesce(func.sum(OrdemServico.valor_total), 0),
        )
        .filter(
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
            # Excluída (exclusão lógica, 0.6.32) não entra em relatório.
            OrdemServico.ativo.is_(True),
            OrdemServico.tipo == TipoOs.OS,
            ~OrdemServico.status.in_(_STATUS_OS_FORA),
            OrdemServico.data_emissao >= inicio,
            OrdemServico.data_emissao <= fim,
        )
        .group_by(OrdemServico.data_emissao)
    ):
        if dia is not None:
            por_dia[dia] = por_dia.get(dia, Decimal(0)) + Decimal(str(valor or 0))
    return por_dia


def _clientes_agregados(db: Session, *, filial_id: int | None, dias: int) -> list[dict]:
    """Ranking completo (balcão OK + OS firmadas) mesclado por cliente."""
    inicio = _inicio(dias)
    mapa: dict[tuple, dict] = {}

    def _somar(cliente_id, nome, avulso, qtd, valor, ultima) -> None:
        chave = ("id", cliente_id) if cliente_id else ("avulso", nome or avulso or "")
        entrada = mapa.setdefault(
            chave,
            {
                "cliente_id": cliente_id,
                "nome": nome or avulso or "—",
                "compras": 0,
                "valor_total": Decimal(0),
                "ultima_compra": None,
            },
        )
        entrada["compras"] += int(qtd or 0)
        entrada["valor_total"] += Decimal(str(valor or 0))
        if ultima is not None and (
            entrada["ultima_compra"] is None or ultima > entrada["ultima_compra"]
        ):
            entrada["ultima_compra"] = ultima

    for linha in (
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
            VendaBalcao.data_venda >= inicio,
        )
        .group_by(
            VendaBalcao.cliente_id,
            Cliente.nome_razao,
            VendaBalcao.cliente_nome_avulso,
        )
    ):
        _somar(*linha)
    for linha in (
        db.query(
            OrdemServico.cliente_id,
            Cliente.nome_razao,
            OrdemServico.cliente_nome_avulso,
            func.count(OrdemServico.id),
            func.coalesce(func.sum(OrdemServico.valor_total), 0),
            func.max(OrdemServico.data_emissao),
        )
        .outerjoin(Cliente, OrdemServico.cliente_id == Cliente.id)
        .filter(
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
            # Excluída (exclusão lógica, 0.6.32) não entra em relatório.
            OrdemServico.ativo.is_(True),
            OrdemServico.tipo == TipoOs.OS,
            ~OrdemServico.status.in_(_STATUS_OS_FORA),
            OrdemServico.data_emissao >= inicio,
        )
        .group_by(
            OrdemServico.cliente_id,
            Cliente.nome_razao,
            OrdemServico.cliente_nome_avulso,
        )
    ):
        _somar(*linha)
    return sorted(
        mapa.values(), key=lambda e: (-e["valor_total"], e["nome"].casefold())
    )


def clientes_mais_compram(
    db: Session,
    *,
    filial_id: int | None,
    dias: int = 90,
    limite: int = 20,
    offset: int = 0,
) -> list[dict]:
    """Página do ranking (balcão OK + OS firmadas, mesma definição de venda)."""
    agregados = _clientes_agregados(db, filial_id=filial_id, dias=dias)
    inicio = max(0, offset)
    return agregados[inicio : inicio + max(1, limite)]


def clientes_pagina(
    db: Session,
    *,
    filial_id: int | None,
    dias: int = 90,
    limite: int = 20,
    offset: int = 0,
) -> tuple[list[dict], int]:
    agregados = _clientes_agregados(db, filial_id=filial_id, dias=dias)
    inicio = max(0, offset)
    return agregados[inicio : inicio + max(1, limite)], len(agregados)


def _query_servicos(db: Session, filial_id: int | None, dias: int):
    return (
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
            # Excluída (exclusão lógica, 0.6.32) não entra em relatório.
            OrdemServico.ativo.is_(True),
            ~OrdemServico.status.in_([StatusOs.CANCELADO, StatusOs.CONVERTIDO]),
            OrdemServico.data_emissao >= _inicio(dias),
        )
        .group_by(
            OrdemServicoItem.produto_id,
            Produto.nome,
            OrdemServicoItem.descricao_avulsa,
        )
        .order_by(func.count(OrdemServicoItem.id).desc())
    )


def _linha_servico(linha) -> dict:
    produto_id, nome, descricao, qtd, receita, ocorrencias = linha
    return {
        "produto_id": produto_id,
        "nome": nome or descricao or "—",
        "quantidade": Decimal(str(qtd or 0)),
        "receita": Decimal(str(receita or 0)),
        "ocorrencias": int(ocorrencias or 0),
    }


def servicos_mais_executados(
    db: Session,
    *,
    filial_id: int | None,
    dias: int = 90,
    limite: int = 20,
    offset: int = 0,
) -> list[dict]:
    """Frequência/receita por produto ou descrição avulsa nos itens de OS."""
    linhas = (
        _query_servicos(db, filial_id, dias)
        .limit(max(1, limite))
        .offset(max(0, offset))
        .all()
    )
    return [_linha_servico(linha) for linha in linhas]


def servicos_pagina(
    db: Session,
    *,
    filial_id: int | None,
    dias: int = 90,
    limite: int = 20,
    offset: int = 0,
) -> tuple[list[dict], int]:
    consulta = _query_servicos(db, filial_id, dias)
    total = db.query(func.count()).select_from(consulta.subquery()).scalar() or 0
    linhas = consulta.limit(max(1, limite)).offset(max(0, offset)).all()
    return [_linha_servico(linha) for linha in linhas], int(total)


def aniversariantes(
    db: Session, *, filial_id: int | None, mes: int | None = None
) -> list[dict]:
    """Clientes com aniversário no mês (idade que completam no ano corrente)."""
    hoje = hoje_local()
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


def _chave_bucket(dia: date, agrupamento: str) -> date:
    if agrupamento == "semana":
        return dia - timedelta(days=dia.weekday())
    if agrupamento == "mes":
        return date(dia.year, dia.month, 1)
    return dia


def _buckets_no_intervalo(de: date, ate: date, agrupamento: str) -> list[date]:
    atual = _chave_bucket(de, agrupamento)
    fim = _chave_bucket(ate, agrupamento)
    saida: list[date] = []
    while atual <= fim:
        saida.append(atual)
        if agrupamento == "dia":
            atual += timedelta(days=1)
        elif agrupamento == "semana":
            atual += timedelta(days=7)
        else:
            atual = (
                date(atual.year + 1, 1, 1)
                if atual.month == 12
                else date(atual.year, atual.month + 1, 1)
            )
    return saida


def vendas_periodo(
    db: Session,
    *,
    filial_id: int | None,
    de: date,
    ate: date,
    comparar: bool = False,
) -> dict:
    """Série de receita (definição única) com agrupamento por extensão.

    Até 62 dias: por dia; até 366: por semana (segunda); acima: por mês.
    Compara com o período imediatamente anterior de mesma duração.
    """
    if ate < de:
        raise HTTPException(400, "Período inválido: data final anterior à inicial.")
    dias = (ate - de).days + 1
    if dias > 3660:
        raise HTTPException(400, "Período máximo de 10 anos.")
    agrupamento = "dia" if dias <= 62 else "semana" if dias <= 366 else "mes"
    por_dia = _receita_por_dia(db, filial_id, de, ate)
    por_bucket: dict[date, Decimal] = {}
    for dia, valor in por_dia.items():
        chave = _chave_bucket(dia, agrupamento)
        por_bucket[chave] = por_bucket.get(chave, Decimal(0)) + valor
    serie = [
        {"periodo_inicio": chave, "valor": por_bucket.get(chave, Decimal(0))}
        for chave in _buckets_no_intervalo(de, ate, agrupamento)
    ]
    total_anterior = None
    if comparar:
        de2 = de - timedelta(days=dias)
        ate2 = de - timedelta(days=1)
        total_anterior = sum(
            _receita_por_dia(db, filial_id, de2, ate2).values(), Decimal(0)
        )
    return {
        "de": de,
        "ate": ate,
        "agrupamento": agrupamento,
        "serie": serie,
        "total_atual": sum(por_bucket.values(), Decimal(0)),
        "total_anterior": total_anterior,
    }


def vendas_do_dia(db: Session, *, filial_id: int | None, dia: date) -> dict:
    """Detalhe de um dia: balcão OK + OS firmadas, valor decrescente."""
    itens: list[dict] = []
    for venda in (
        db.query(VendaBalcao)
        .outerjoin(Cliente, VendaBalcao.cliente_id == Cliente.id)
        .filter(
            tenants.criterio_filial(db, VendaBalcao.filial_id, filial_id),
            VendaBalcao.status == StatusVenda.OK,
            VendaBalcao.data_venda == dia,
        )
        .all()
    ):
        cliente = db.get(Cliente, venda.cliente_id) if venda.cliente_id else None
        itens.append(
            {
                "origem": "balcao",
                "id": venda.id,
                "descricao": f"Venda de balcão #{venda.numero}",
                "cliente": (cliente.nome_razao if cliente else None)
                or venda.cliente_nome_avulso,
                "valor": Decimal(str(venda.valor_total or 0)),
            }
        )
    for os_obj in (
        db.query(OrdemServico)
        .outerjoin(Cliente, OrdemServico.cliente_id == Cliente.id)
        .filter(
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
            # Excluída (exclusão lógica, 0.6.32) não entra em relatório.
            OrdemServico.ativo.is_(True),
            OrdemServico.tipo == TipoOs.OS,
            ~OrdemServico.status.in_(_STATUS_OS_FORA),
            OrdemServico.data_emissao == dia,
        )
        .all()
    ):
        cliente = db.get(Cliente, os_obj.cliente_id) if os_obj.cliente_id else None
        itens.append(
            {
                "origem": "os",
                "id": os_obj.id,
                "descricao": f"O.S. #{os_obj.numero}",
                "cliente": (cliente.nome_razao if cliente else None)
                or os_obj.cliente_nome_avulso,
                "valor": Decimal(str(os_obj.valor_total or 0)),
            }
        )
    itens.sort(key=lambda i: -i["valor"])
    return {
        "data": dia,
        "itens": itens,
        "total": sum((i["valor"] for i in itens), Decimal(0)),
    }
