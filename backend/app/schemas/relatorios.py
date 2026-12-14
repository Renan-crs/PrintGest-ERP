"""Schemas dos relatórios gerenciais (`/v1/relatorios`)."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class ClienteMaisComprouOut(BaseModel):
    cliente_id: int | None = None
    nome: str
    compras: int = 0
    valor_total: Decimal = Decimal(0)
    ultima_compra: date | None = None


class ServicoMaisExecutadoOut(BaseModel):
    produto_id: int | None = None
    nome: str
    quantidade: Decimal = Decimal(0)
    receita: Decimal = Decimal(0)
    ocorrencias: int = 0


class VendaPontoOut(BaseModel):
    periodo_inicio: date
    valor: Decimal = Decimal(0)


class VendaPeriodoOut(BaseModel):
    de: date
    ate: date
    agrupamento: str
    serie: list[VendaPontoOut]
    total_atual: Decimal = Decimal(0)
    total_anterior: Decimal | None = None


class VendaDiaItemOut(BaseModel):
    origem: str
    id: int
    descricao: str
    cliente: str | None = None
    valor: Decimal = Decimal(0)


class VendaDiaOut(BaseModel):
    data: date
    itens: list[VendaDiaItemOut]
    total: Decimal = Decimal(0)


class AniversarianteOut(BaseModel):
    cliente_id: int
    nome: str
    dia: int
    data_nascimento: date
    idade_no_aniversario: int
    telefone: str | None = None
    celular: str | None = None
    email: str | None = None
