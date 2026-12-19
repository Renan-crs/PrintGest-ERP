"""Serviço do Dashboard — agregações reais da Tela Inicial.

Recupera, para a filial do usuário:
  - Vendas de balcão do dia (quantidade e valor) e do dia anterior — status `ok`.
  - O.S. abertas/prontas e projetos (O.S. tipo `os` em produção e atrasadas).
  - Para níveis operacionais (>= OPERADOR): itens de estoque abaixo do mínimo
    (reutilizando `estoque_service.resumo`) e as entregas do dia (O.S. com
    prazo <= hoje).
  - Para níveis gerenciais (>= GERENTE): a receber (vence hoje / atrasado,
    saldo em aberto de `conta_receber`), o faturamento previsto (contas a
    receber com vencimento no período) e a série de vendas dos últimos `dias`
    dias (dias sem movimento entram zerados — sem inventar números).
"""

from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.fuso import hoje_local
from app.deps import RANK
from app.models.core import Filial
from app.models.enums import (
    ModeloFiscal,
    NivelAcesso,
    StatusConta,
    StatusFiscal,
    StatusOs,
    StatusVenda,
    TipoLinkPublico,
    TipoOs,
)
from app.models.financeiro import ContaPagar, ContaReceber
from app.models.fiscal import DocumentoFiscal
from app.models.movimento import LinkPublico, OrdemServico, VendaBalcao
from app.schemas.dashboard import (
    DashboardEntregaOut,
    DashboardPendenciasOut,
    DashboardResumoOut,
    DashboardVendaDiaOut,
)
from app.services import (
    estoque_service,
    financeiro_service,
    relatorios_service,
    tenants,
)

_NAO_ENTREGUE = (StatusOs.ENTREGUE, StatusOs.CANCELADO, StatusOs.CONVERTIDO)


def _money(v: Decimal) -> Decimal:
    return Decimal(v or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _contar_os(db: Session, filial_id: int, status: StatusOs) -> int:
    return (
        db.query(func.count(OrdemServico.id))
        .filter(
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
            # Excluída (exclusão lógica, 0.6.32) não entra nos KPIs.
            OrdemServico.ativo.is_(True),
            OrdemServico.tipo == TipoOs.OS,
            OrdemServico.status == status,
        )
        .scalar()
        or 0
    )


def _contar_orcamentos_aguardando_aprovacao(db: Session, filial_id: int) -> int:
    """Orçamentos (tipo `orcamento`) com prova enviada aguardando decisão."""
    return (
        db.query(func.count(OrdemServico.id))
        .filter(
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
            # Excluída (exclusão lógica, 0.6.32) não entra nos KPIs.
            OrdemServico.ativo.is_(True),
            OrdemServico.tipo == TipoOs.ORCAMENTO,
            OrdemServico.status == StatusOs.AGUARDANDO_APROVACAO,
        )
        .scalar()
        or 0
    )


def _artes_aguardando_cliente(db: Session, filial_id: int, agora: datetime) -> int:
    """Links de prova enviados ao cliente, ainda válidos e não decididos."""
    return (
        db.query(func.count(LinkPublico.id))
        .join(OrdemServico, LinkPublico.os_id == OrdemServico.id)
        .filter(
            tenants.criterio_filial(db, LinkPublico.filial_id, filial_id),
            # OS excluída (exclusão lógica, 0.6.32) não conta como arte pendente.
            OrdemServico.ativo.is_(True),
            LinkPublico.tipo == TipoLinkPublico.PROVA,
            LinkPublico.usado.is_(False),
            LinkPublico.expira_em > agora,
        )
        .scalar()
        or 0
    )


def _somar_saldo_pagar(
    db: Session, filial_id: int, *, no_dia: date | None = None
) -> Decimal:
    filtros = [
        tenants.criterio_filial(db, ContaPagar.filial_id, filial_id),
        ContaPagar.status == StatusConta.ABERTA,
    ]
    if no_dia is not None:
        filtros.append(ContaPagar.vencimento == no_dia)
    saldo = (
        db.query(
            func.coalesce(
                func.sum(ContaPagar.valor - func.coalesce(ContaPagar.valor_pago, 0)),
                0,
            )
        )
        .filter(*filtros)
        .scalar()
        or 0
    )
    return _money(saldo)


def _nfce_rejeitadas(db: Session, filial_id: int) -> int:
    return (
        db.query(func.count(DocumentoFiscal.id))
        .filter(
            tenants.criterio_filial(db, DocumentoFiscal.filial_id, filial_id),
            DocumentoFiscal.modelo == ModeloFiscal.NFCE,
            DocumentoFiscal.status == StatusFiscal.REJEITADO,
        )
        .scalar()
        or 0
    )


def _contar_os_atrasadas(db: Session, filial_id: int, hoje: date) -> int:
    return (
        db.query(func.count(OrdemServico.id))
        .filter(
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
            # Excluída (exclusão lógica, 0.6.32) não entra nos KPIs.
            OrdemServico.ativo.is_(True),
            OrdemServico.tipo == TipoOs.OS,
            OrdemServico.data_previsao_entrega.is_not(None),
            OrdemServico.data_previsao_entrega < hoje,
            OrdemServico.status.not_in(_NAO_ENTREGUE),
        )
        .scalar()
        or 0
    )


def _vendas_no_dia(db: Session, filial_id: int, dia: date) -> tuple[int, Decimal]:
    # Definição ÚNICA de venda (relatorios_service._receita_por_dia):
    # balcão OK + OS firmadas (tipo os, não canceladas/convertidas).
    qtd_balcao = (
        db.query(func.count(VendaBalcao.id))
        .filter(
            tenants.criterio_filial(db, VendaBalcao.filial_id, filial_id),
            VendaBalcao.status == StatusVenda.OK,
            VendaBalcao.data_venda == dia,
        )
        .scalar()
        or 0
    )
    qtd_os = (
        db.query(func.count(OrdemServico.id))
        .filter(
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
            # Excluída (exclusão lógica, 0.6.32) não entra nos KPIs.
            OrdemServico.ativo.is_(True),
            OrdemServico.tipo == TipoOs.OS,
            ~OrdemServico.status.in_([StatusOs.CANCELADO, StatusOs.CONVERTIDO]),
            OrdemServico.data_emissao == dia,
        )
        .scalar()
        or 0
    )
    valor = relatorios_service._receita_por_dia(db, filial_id, dia, dia).get(
        dia, Decimal(0)
    )
    return int(qtd_balcao or 0) + int(qtd_os or 0), _money(valor)


def _vendas_ultimos_dias(
    db: Session, filial_id: int, hoje: date, dias: int = 7
) -> list[DashboardVendaDiaOut]:
    inicio = hoje - timedelta(days=dias - 1)
    por_dia = relatorios_service._receita_por_dia(db, filial_id, inicio, hoje)
    serie: list[DashboardVendaDiaOut] = []
    for i in range(dias):
        dia = inicio + timedelta(days=i)
        serie.append(DashboardVendaDiaOut(data=dia, valor=_money(por_dia.get(dia, 0))))
    return serie


def _somar_saldo_receber(
    db: Session,
    filial_id: int,
    *,
    antes_de: date | None = None,
    no_dia: date | None = None,
) -> Decimal:
    """Saldo em aberto (valor − pago) das contas a receber ativas.

    Filtra por `vencimento == no_dia` (vence hoje) ou `vencimento < antes_de`
    (atrasado). Sem filtro, soma todo o saldo em aberto da filial.
    """
    filtros = [
        tenants.criterio_filial(db, ContaReceber.filial_id, filial_id),
        ContaReceber.status == StatusConta.ABERTA,
    ]
    if no_dia is not None:
        filtros.append(ContaReceber.vencimento == no_dia)
    elif antes_de is not None:
        filtros.append(ContaReceber.vencimento < antes_de)
    saldo = (
        db.query(
            func.coalesce(
                func.sum(
                    ContaReceber.valor - func.coalesce(ContaReceber.valor_pago, 0)
                ),
                0,
            )
        )
        .filter(*filtros)
        .scalar()
        or 0
    )
    return _money(saldo)


def _previsto_por_dia(
    db: Session, filial_id: int, hoje: date, dias: int
) -> list[DashboardVendaDiaOut]:
    fim = hoje + timedelta(days=dias - 1)
    por_dia: dict[date, Decimal] = {}
    for vencimento, valor in (
        db.query(
            ContaReceber.vencimento,
            func.coalesce(
                func.sum(
                    ContaReceber.valor - func.coalesce(ContaReceber.valor_pago, 0)
                ),
                0,
            ),
        )
        .filter(
            tenants.criterio_filial(db, ContaReceber.filial_id, filial_id),
            ContaReceber.status == StatusConta.ABERTA,
            ContaReceber.vencimento >= hoje,
            ContaReceber.vencimento <= fim,
        )
        .group_by(ContaReceber.vencimento)
        .all()
    ):
        por_dia[vencimento] = valor
    serie: list[DashboardVendaDiaOut] = []
    for i in range(dias):
        dia = hoje + timedelta(days=i)
        serie.append(DashboardVendaDiaOut(data=dia, valor=_money(por_dia.get(dia, 0))))
    return serie


def _entregas_do_dia(
    db: Session, filial_id: int, hoje: date, limite: int = 15
) -> list[DashboardEntregaOut]:
    abertas = (
        db.query(OrdemServico)
        .options(joinedload(OrdemServico.cliente), selectinload(OrdemServico.itens))
        .filter(
            tenants.criterio_filial(db, OrdemServico.filial_id, filial_id),
            # Excluída (exclusão lógica, 0.6.32) não entra nos KPIs.
            OrdemServico.ativo.is_(True),
            OrdemServico.tipo == TipoOs.OS,
            OrdemServico.data_previsao_entrega.is_not(None),
            OrdemServico.data_previsao_entrega <= hoje,
            OrdemServico.status.not_in(_NAO_ENTREGUE),
        )
        .order_by(OrdemServico.data_previsao_entrega.asc())
        .limit(limite)
        .all()
    )
    entregas: list[DashboardEntregaOut] = []
    for os_ in abertas:
        primeiro_item = os_.itens[0] if os_.itens else None
        entregas.append(
            DashboardEntregaOut(
                os_id=os_.id,
                numero=os_.numero,
                cliente_nome=os_.cliente.nome_razao if os_.cliente else None,
                servico=primeiro_item.descricao_avulsa if primeiro_item else None,
                prazo=os_.data_previsao_entrega,
                status=os_.status.value,
                atrasada=os_.data_previsao_entrega < hoje,
            )
        )
    return entregas


def resumo(
    db: Session,
    *,
    filial_id: int,
    nivel: NivelAcesso,
    dias: int = 7,
    usuario_id: int | None = None,
) -> DashboardResumoOut:
    filial = db.get(Filial, filial_id)
    hoje = hoje_local()
    ontem = hoje - timedelta(days=1)

    vendas_hoje_qtd, vendas_hoje_valor = _vendas_no_dia(db, filial_id, hoje)
    vendas_ontem_qtd, vendas_ontem_valor = _vendas_no_dia(db, filial_id, ontem)

    operacional = RANK.get(nivel, 0) >= RANK[NivelAcesso.OPERADOR]
    gerencial = RANK.get(nivel, 0) >= RANK[NivelAcesso.GERENTE]

    # "O que preciso fazer agora": pendências acionáveis do fluxo (revisão de
    # telas da home). O caixa é o do operador logado (não há caixa "da filial").
    pendencias = None
    if operacional:
        caixa = (
            financeiro_service.caixa_aberto(
                db, filial_id=filial_id, usuario_id=usuario_id
            )
            if usuario_id
            else None
        )
        pendencias = DashboardPendenciasOut(
            orcamentos_aguardando_aprovacao=_contar_orcamentos_aguardando_aprovacao(
                db, filial_id
            ),
            artes_aguardando_cliente=_artes_aguardando_cliente(
                db, filial_id, datetime.now(UTC)
            ),
            os_prontas_retirada=_contar_os(db, filial_id, StatusOs.PRONTA),
            contas_pagar_hoje=(
                _somar_saldo_pagar(db, filial_id, no_dia=hoje) if gerencial else None
            ),
            nfce_rejeitadas=(_nfce_rejeitadas(db, filial_id) if gerencial else None),
            caixa_aberto=caixa is not None,
            caixa_saldo=(
                financeiro_service.caixa_out(db, caixa)["saldo_atual"]
                if caixa is not None
                else None
            ),
        )

    return DashboardResumoOut(
        filial_nome=filial.nome if filial else None,
        vendas_hoje_qtd=vendas_hoje_qtd,
        vendas_hoje_valor=vendas_hoje_valor,
        vendas_ontem_qtd=vendas_ontem_qtd,
        vendas_ontem_valor=vendas_ontem_valor,
        os_abertas=_contar_os(db, filial_id, StatusOs.ABERTO),
        os_prontas=_contar_os(db, filial_id, StatusOs.PRONTA),
        # operacional (>= OPERADOR)
        projetos_em_producao=_contar_os(db, filial_id, StatusOs.PRODUCAO)
        if operacional
        else None,
        projetos_atrasados=_contar_os_atrasadas(db, filial_id, hoje)
        if operacional
        else None,
        estoque_abaixo_minimo=(
            estoque_service.resumo(db, filial_id).abaixo_minimo if operacional else None
        ),
        entregas_hoje=_entregas_do_dia(db, filial_id, hoje) if operacional else None,
        pendencias=pendencias,
        # gerencial (>= GERENTE)
        a_receber_vence_hoje=_somar_saldo_receber(db, filial_id, no_dia=hoje)
        if gerencial
        else None,
        a_receber_atrasado=_somar_saldo_receber(db, filial_id, antes_de=hoje)
        if gerencial
        else None,
        a_pagar_vence_hoje=_somar_saldo_pagar(db, filial_id, no_dia=hoje)
        if gerencial
        else None,
        faturamento_previsto=_previsto_por_dia(db, filial_id, hoje, dias)
        if gerencial
        else None,
        vendas_7_dias=_vendas_ultimos_dias(db, filial_id, hoje, dias)
        if gerencial
        else None,
    )
