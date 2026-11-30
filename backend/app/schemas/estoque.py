"""Schemas Pydantic do módulo Estoque — consulta, kardex, movimentação manual e reposição."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.models.enums import OrigemMov, TipoMovEstoque
from app.schemas.common import ORMModel

# Filtros granulares da consulta (refinamento do módulo Estoque).
StatusEstoqueFiltro = Literal["critico", "atencao", "normal"]


class EstoqueLinhaOut(ORMModel):
    produto_id: int
    codigo: str
    nome: str
    categoria_id: int | None = None
    categoria_nome: str | None = None
    unidade: str
    dimensoes: str | None = None
    e_bobina: bool
    preco_custo: Decimal
    preco_venda: Decimal
    estoque_minimo: Decimal
    saldo: Decimal
    reservado: Decimal
    disponivel: Decimal
    valor_estoque: Decimal
    status: str
    ativo: bool


class EstoqueResumoOut(BaseModel):
    total_itens: int
    itens_ativos: int
    valor_total: Decimal
    total_bobinas: int
    abaixo_minimo: int
    # Refinamento: quebra por severidade e saldo disponível (saldo − reservado).
    # Defaults preservam consumidores antigos que constroem o schema direto.
    atencao: int = 0
    normal: int = 0
    disponivel_total: Decimal = Decimal(0)


class MovimentarIn(BaseModel):
    produto_id: int
    tipo: TipoMovEstoque
    quantidade: Decimal = Field(
        gt=0, description="Qtde > 0; em Ajuste, é o novo saldo físico."
    )
    # Inventário rotativo: ajuste SEMPRE exige motivo (rastreabilidade).
    # A UI oferece um domínio fechado (MotivoAjuste); a API aceita texto livre
    # para compatibilidade com integrações, mas nunca vazio no ajuste.
    motivo: str | None = Field(default=None, max_length=255)
    documento_id: int | None = None

    @model_validator(mode="after")
    def _exigir_motivo_no_ajuste(self):
        if self.tipo == TipoMovEstoque.AJUSTE and not (self.motivo or "").strip():
            raise ValueError(
                "Ajuste de inventário exige motivo (perda, quebra, acerto ou contagem)."
            )
        return self


class CompletudeOut(ORMModel):
    """Produto controlado com campos essenciais faltando (completude leve)."""

    produto_id: int
    codigo: str
    nome: str
    faltando: list[str]


# ----------------------------------------------------------- reserva de estoque


class ReservaIn(BaseModel):
    produto_id: int
    quantidade: Decimal = Field(gt=0)
    # Rastreabilidade opcional (O.S./pedido que originou a reserva).
    documento_id: int | None = None


class ReservaOut(BaseModel):
    produto_id: int
    saldo: Decimal
    reservado: Decimal
    disponivel: Decimal


class PedidoRecebimentoItemIn(BaseModel):
    item_id: int
    quantidade: Decimal = Field(gt=0)


class PedidoRecebimentoIn(BaseModel):
    itens: list[PedidoRecebimentoItemIn] = Field(min_length=1)


class PedidoRecebimentoOut(BaseModel):
    pedido_id: int
    numero: int
    status: str
    itens_recebidos: int
    valor_total_recebido: Decimal


class KardexOut(ORMModel):
    id: int
    produto_id: int
    tipo: TipoMovEstoque
    origem: OrigemMov
    documento_id: int | None
    quantidade: Decimal
    saldo_anterior: Decimal
    saldo_posterior: Decimal
    custo_unitario: Decimal
    motivo: str | None
    operador_nome: str | None
    criado_em: datetime


class MovimentacaoOut(BaseModel):
    movimento: KardexOut
    saldo: Decimal


class ReposicaoOut(ORMModel):
    produto_id: int
    codigo: str
    nome: str
    categoria_nome: str | None = None
    fornecedor_nome: str | None = None
    saldo: Decimal
    estoque_minimo: Decimal
    giro_diario: Decimal
    autonomia_dias: Decimal | None
    sugestao: Decimal
    custo_est: Decimal
    status: str


# ------------------------------------------------------- transferência (§5.6)


class TransferenciaIn(BaseModel):
    filial_destino_id: int
    produto_id: int
    quantidade: Decimal = Field(gt=0)
    observacoes: str | None = Field(default=None, max_length=500)


class TransferenciaOut(ORMModel):
    id: int
    numero: str
    filial_origem_id: int
    filial_destino_id: int
    produto_id: int
    quantidade: Decimal
    estado: str
    observacoes: str | None = None
    enviado_em: datetime
    recebido_em: datetime | None = None
    cancelado_em: datetime | None = None
    # Nomes resolvidos pelo serviço — a tela não precisa busca-los depois.
    produto_nome: str | None = None
    filial_origem_nome: str | None = None
    filial_destino_nome: str | None = None


class FilialOpcaoOut(ORMModel):
    """Opção de filial para o seletor de transferência (sem dados fiscais)."""

    id: int
    nome: str
    papel: str | None = None


# -------------------------------------------- pedido de compra via reposição


class PedidoReposicaoItemIn(BaseModel):
    produto_id: int
    quantidade: Decimal = Field(gt=0, description="Quantidade a pedir (sugestão).")


class PedidoReposicaoIn(BaseModel):
    itens: list[PedidoReposicaoItemIn] = Field(min_length=1)
    fornecedor_id: int | None = None
    observacoes: str | None = Field(default=None, max_length=500)


class PedidoReposicaoOut(BaseModel):
    pedido_id: int
    numero: int
    itens: int
    valor_total: Decimal
