"""Schemas Pydantic da Venda de Balcão (PDV) — PRD v2.0 §2.2 fluxo Balcão.

Esquemas de entrada (`VendaCreate`/`VendaItemIn`) e saída (`VendaOut`/
`VendaItemOut`). Valores monetários como `Decimal`; a saída agrega nomes de
cliente/vendedor/operador e os itens da venda.
"""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.core.fuso import hoje_local
from app.models.enums import FormaPagamento, StatusVenda
from app.schemas.common import ORMModel
from app.schemas.precificacao import RegraPrecoIn


class VendaItemIn(BaseModel):
    produto_id: int | None = Field(default=None)
    descricao_avulsa: str | None = Field(default=None, max_length=255)
    quantidade: Decimal = Field(default=Decimal(1), gt=0)
    valor_unitario: Decimal = Field(default=Decimal(0), ge=0)
    desconto: Decimal = Field(default=Decimal(0), ge=0)
    # V0: quando enviada, o servidor calcula unitário/total com o motor de
    # variações. Ausente = comportamento legado (valor_unitario do cliente).
    regra_preco: RegraPrecoIn | None = Field(default=None)


class PagamentoVendaIn(BaseModel):
    """Uma forma de pagamento dentro de uma venda (split payment)."""

    forma_pagamento: FormaPagamento
    valor: Decimal = Field(gt=0)
    parcelas: int = Field(default=1, ge=1)
    valor_recebido: Decimal | None = Field(default=None, ge=0)
    troco: Decimal | None = Field(default=None, ge=0)


class PagamentoVendaOut(ORMModel):
    id: int
    seq: int
    forma_pagamento: FormaPagamento
    valor: Decimal
    parcelas: int
    valor_recebido: Decimal | None = None
    troco: Decimal | None = None


class VendaCreate(BaseModel):
    cliente_id: int | None = None
    # Nome informado no PDV para cliente não cadastrado (consumidor identificado).
    cliente_nome_avulso: str | None = Field(default=None, max_length=160)
    vendedor_id: int | None = None
    # Dia LOCAL da gráfica (fuso), não o do servidor: em UTC a venda da
    # noite caía no dia seguinte e sumia do "vendas de hoje" do dashboard.
    data_venda: date = Field(default_factory=hoje_local)
    desconto: Decimal = Field(default=Decimal(0), ge=0)
    forma_pagamento: FormaPagamento
    parcelas: int = Field(default=1, ge=1)
    # Valor entregue pelo cliente (dinheiro) e troco calculado/registrado.
    valor_recebido: Decimal | None = Field(default=None, ge=0)
    troco: Decimal | None = Field(default=None, ge=0)
    observacoes: str | None = None
    # Confirmação do recebimento antecipado (exigido pelo cliente, quando houver).
    pagamento_confirmado: bool = False
    itens: list[VendaItemIn] = Field(min_length=1)
    # Split payment: quando informado, a soma dos valores deve fechar com o
    # total da venda. Ausente = vendas legadas com uma única forma.
    pagamentos: list[PagamentoVendaIn] | None = None


class VendaItemOut(ORMModel):
    id: int
    seq: int
    produto_id: int | None = None
    descricao_avulsa: str | None = None
    quantidade: Decimal
    valor_unitario: Decimal
    desconto: Decimal
    valor_total: Decimal
    # Transiente: devolvida só na resposta que calculou; não é coluna do banco.
    explicacao: list[str] = Field(default_factory=list)
    # V1: regra vigente usada (RF-VR-21).
    regra_aplicada: dict | None = None


class VendaCancelIn(BaseModel):
    motivo: str | None = Field(default=None, max_length=500)


class VendaResumoForma(BaseModel):
    forma_pagamento: str
    quantidade: int
    total: Decimal


class VendaResumoOut(BaseModel):
    quantidade: int
    total: Decimal
    por_forma: list[VendaResumoForma] = Field(default_factory=list)


class LancamentoVendaOut(BaseModel):
    """Lançamento financeiro vinculado à venda (conta_receber), somente leitura."""

    id: int
    descricao: str
    valor: Decimal
    valor_pago: Decimal
    status: str
    data_pagamento: date | None = None
    usuario_baixa_id: int | None = None
    usuario_baixa_nome: str | None = None
    criado_em: datetime


class VendaOut(ORMModel):
    id: int
    filial_id: int
    numero: int
    status: StatusVenda
    cliente_id: int | None = None
    cliente_nome: str | None = None
    cliente_nome_avulso: str | None = None
    vendedor_id: int | None = None
    vendedor_nome: str | None = None
    operador_caixa: int | None = None
    operador_caixa_nome: str | None = None
    data_venda: date
    valor_itens: Decimal
    desconto: Decimal
    valor_total: Decimal
    forma_pagamento: FormaPagamento
    parcelas: int
    valor_recebido: Decimal | None = None
    troco: Decimal | None = None
    caixa_id: int | None = None
    documento_fiscal_id: int | None = None
    observacoes: str | None = None
    motivo_cancelamento: str | None = None
    cancelado_em: datetime | None = None
    cancelado_por: int | None = None
    criado_por: int | None = None
    created_at: datetime
    updated_at: datetime
    itens: list[VendaItemOut] = Field(default_factory=list)
    pagamentos: list[PagamentoVendaOut] = Field(default_factory=list)
    # Rastreabilidade derivada de conta_receber (sem coluna nova, sem escrita).
    valor_sinal: Decimal | None = None
    saldo: Decimal | None = None
    lancamentos: list[LancamentoVendaOut] = Field(default_factory=list)
