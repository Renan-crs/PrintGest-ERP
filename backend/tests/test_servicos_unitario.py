"""Testes unitários para serviços de precificação e custo - sem dependência de banco de dados."""

from decimal import Decimal

import pytest

from app.services.custo_service import calcular_custo_unitario, calcular_margem_bruta
from app.services.precificacao import calcular_cp, calcular_vo
from app.services.precificacao_variacao import calcular_linha, validar_faixas

# ============================================================================
# Helpers para criar objetos de teste (mocks simples)
# ============================================================================


class _Ficha:
    """Simula FichaConsumo com atributos necessários."""

    def __init__(
        self,
        insumo_id,
        quantidade_por_unidade="0",
        perda_percentual="0",
        custo_processo_unitario="0",
        id=1,
    ):
        self.insumo_id = insumo_id
        self.quantidade_por_unidade = Decimal(str(quantidade_por_unidade))
        self.perda_percentual = Decimal(str(perda_percentual))
        self.custo_processo_unitario = Decimal(str(custo_processo_unitario))
        self.id = id


class _FaixaPreco:
    """Simula FaixaPreco dataclass."""

    def __init__(self, qtd_min, qtd_max=None, preco_unitario="0"):
        self.qtd_min = Decimal(str(qtd_min))
        self.qtd_max = Decimal(str(qtd_max)) if qtd_max is not None else None
        self.preco_unitario = Decimal(str(preco_unitario))


class _RegraPreco:
    """Simula RegraPreco dataclass."""

    def __init__(
        self,
        preco_base,
        faixas=None,
        modificadores=(),
        minimo=None,
        modo_faixa="toda_quantidade",
    ):
        self.preco_base = Decimal(str(preco_base))
        self.faixas = tuple(faixas) if faixas else ()
        self.modificadores = tuple(modificadores) if modificadores else ()
        self.minimo = Decimal(str(minimo)) if minimo is not None else None
        self.modo_faixa = modo_faixa


# ============================================================================
# Testes
# ============================================================================


class TestCalcularCustoUnitario:
    """Testes para calcular_custo_unitario(fichas, custos_dos_insumos)."""

    def test_custo_unitario_simples(self):
        """Custo = quantidade * preco_custo (sem perda)."""
        fichas = [self._Ficha(1, "10", "0", "0")]
        custos = {1: Decimal("100.00")}
        resultado = calcular_custo_unitario(fichas, custos)
        # 10 * 100.00 = 1000.00
        assert resultado[0] == Decimal("1000.00")

    def test_custo_unitario_com_perda(self):
        """Quantidade considera perda percentual."""
        fichas = [self._Ficha(1, "10", "20", "0")]
        custos = {1: Decimal("100.00")}
        resultado = calcular_custo_unitario(fichas, custos)
        # quantidade = 10 * (1 + 0.20) = 12, custo = 12 * 100 = 1200.00
        assert resultado[0] == Decimal("1200.00")

    class _Ficha:
        def __init__(
            self,
            insumo_id,
            quantidade_por_unidade="0",
            perda_percentual="0",
            custo_processo_unitario="0",
        ):
            self.insumo_id = insumo_id
            self.quantidade_por_unidade = Decimal(str(quantidade_por_unidade))
            self.perda_percentual = Decimal(str(perda_percentual))
            self.custo_processo_unitario = Decimal(str(custo_processo_unitario))
            self.id = insumo_id


class TestCalcularMargemBruta:
    """Testes para calcular_margem_bruta(preco_venda, preco_custo)."""

    def test_calcular_margem_bruta_simples(self):
        """Margem = (venda - custo) / venda."""
        resultado = calcular_margem_bruta(Decimal("150.00"), Decimal("100.00"))
        # (150 - 100) / 150 = 50 / 150 = 0.3333
        assert resultado == Decimal("0.3333")

    def test_calcular_margem_bruta_venda_zero(self):
        """Venda zero retorna None."""
        resultado = calcular_margem_bruta(Decimal(0), Decimal("100.00"))
        assert resultado is None

    def test_calcular_margem_bruta_prejuízo(self):
        """Venda menor que custo resulta em margem negativa."""
        resultado = calcular_margem_bruta(Decimal("80.00"), Decimal("100.00"))
        # (80 - 100) / 80 = -0.25
        assert resultado == Decimal("-0.2500")


class TestCalcularCP:
    """Testes para calcular_cp(vf, acrescimo_pct)."""

    def test_calcular_cp_simples(self):
        """CP = VF * (1 + acréscimo/100)."""
        resultado = calcular_cp(Decimal("100.00"), Decimal(10))
        # 100 * (1 + 10/100) = 100 * 1.1 = 110.00
        assert resultado == Decimal("110.00")

    def test_calcular_cp_zero(self):
        """Valor zero retorna zero."""
        resultado = calcular_cp(Decimal(0), Decimal(10))
        assert resultado == Decimal(0)


class TestCalcularVO:
    """Testes para calcular_vo(custo, margem_pct)."""

    def test_calcular_vo_simples(self):
        """VO = CP * (1 + margem/100)."""
        resultado = calcular_vo(Decimal("100.00"), Decimal(20))
        # 100 * (1 + 20/100) = 100 * 1.2 = 120.00
        assert resultado == Decimal("120.00")

    def test_calcular_vo_margem_zero(self):
        """Margem zero retorna o custo."""
        resultado = calcular_vo(Decimal("100.00"), Decimal(0))
        assert resultado == Decimal("100.00")


class TestValidarFaixas:
    """Testes para validar_faixas(faixas: Sequence[FaixaPreco])."""

    class _Faixa:
        def __init__(self, qtd_min, qtd_max=None, preco_unitario="0"):
            self.qtd_min = Decimal(str(qtd_min))
            self.qtd_max = Decimal(str(qtd_max)) if qtd_max is not None else None
            self.preco_unitario = Decimal(str(preco_unitario))

        def contem(self, quantidade: int) -> bool:
            return self.qtd_min <= quantidade and (
                self.qtd_max is None or quantidade <= self.qtd_max
            )

        def rotulo(self):
            return f"{self.qtd_min}-{self.qtd_max or '∞'}"

    def test_faixas_validas(self):
        """Faixas válidas e ordenadas são aceitas."""
        # Primeira faixa começa em 1, segunda começa onde a primeira termina + 1
        faixa1 = self._Faixa(Decimal(1), Decimal(99))
        faixa2 = self._Faixa(Decimal(100), Decimal(200))
        faixas = [faixa1, faixa2]
        # validar_faixas retorna None quando tudo está OK (não lança exceção)
        resultado = validar_faixas(faixas)
        assert resultado is None

    def test_faixas_sobrepostas(self):
        """Faixas sobrepostas geram exceção."""
        faixa1 = self._Faixa(Decimal(1), Decimal(100))
        faixa2 = self._Faixa(Decimal(100), Decimal(200))
        faixas = [faixa1, faixa2]
        from app.services.precificacao_variacao import FaixaInvalidaError

        with pytest.raises(FaixaInvalidaError):
            validar_faixas(faixas)

    def test_faixas_ordenacao(self):
        """Faixas são ordenadas por qtd_min."""
        faixa1 = self._Faixa(Decimal(1), Decimal(100))
        faixa2 = self._Faixa(Decimal(101), Decimal(200))
        faixas = [faixa1, faixa2]
        resultado = validar_faixas(faixas)
        assert resultado is None


class TestCalcularLinha:
    """Testes para calcular_linha(regra, quantidade)."""

    def test_calcular_linha_simples(self):
        """Cálculo de linha de produto."""

        class _Faixa:
            def __init__(self, qtd_min, qtd_max=None, preco_unitario="0"):
                self.qtd_min = Decimal(str(qtd_min))
                self.qtd_max = Decimal(str(qtd_max)) if qtd_max is not None else None
                self.preco_unitario = Decimal(str(preco_unitario))

            def contem(self, quantidade: int) -> bool:
                return self.qtd_min <= quantidade and (
                    self.qtd_max is None or quantidade <= self.qtd_max
                )

            def rotulo(self) -> str:
                return f"{self.qtd_min}-{self.qtd_max or '∞'}"

        faixa = _Faixa(Decimal(1), Decimal(100), Decimal("100.00"))
        regra = type(
            "RegraPreco",
            (),
            {
                "preco_base": Decimal("100.00"),
                "faixas": (faixa,),
                "modificadores": (),
                "minimo": None,
                "modo_faixa": "TODA_A_QUANTIDADE",
            },
        )()
        linha = calcular_linha(regra, Decimal(10))
        assert linha is not None
        assert linha.total == Decimal("1000.00")
