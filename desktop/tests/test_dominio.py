"""Regras de domínio puras — regressões dos F821 que viravam NameError."""

from decimal import Decimal

from printgest.core.dominio.pagamento import validar_condicao_pagamento
from printgest.core.dominio.precificacao import (
    calcular_preco_com_margem,
    simular_reajuste,
)


def test_parcelamento_acima_de_12_e_limitado():
    erros = validar_condicao_pagamento("parcelado", "pix", 13, None, None)
    assert "Máximo de 12 parcelas." in erros


def test_parcelamento_sem_quantidade_nao_levanta():
    erros = validar_condicao_pagamento("parcelado", "pix", None, None, None)
    assert erros == ["Parcelamento requer 2 ou mais parcelas."]


def test_preco_com_margem_usa_custo():
    assert float(calcular_preco_com_margem(100, 30)) == 142.86


def test_simular_reajuste_preenche_totais():
    resultado = simular_reajuste(
        [{"produto_id": 1, "preco_venda": 100}], "percentual", 10
    )
    assert resultado["afetados"] == 1
    assert Decimal(str(resultado["valor_total_antes"])) == Decimal("100")
    assert Decimal(str(resultado["valor_total_depois"])) == Decimal("110")
    assert Decimal(str(resultado["diferenca_total"])) == Decimal("10")
