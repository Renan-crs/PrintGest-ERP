"""Testes unitários de domínio: cadastro, O.S., vendas e financeiro.

Nenhum teste deste módulo abre sessão SQLAlchemy, faz HTTP ou depende de
PostgreSQL. As funções exercidas são puras (cálculo, validação e formatação),
com os tipos reais dos serviços (dataclasses e schemas Pydantic).
"""

from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.models.cadastros import Cliente
from app.models.enums import FormaPagamento
from app.models.movimento import OrdemServicoItem, VendaBalcaoItem
from app.schemas.movimento import OsItemIn
from app.schemas.precificacao import RegraPrecoIn
from app.schemas.venda import PagamentoVendaIn, VendaCreate, VendaItemIn
from app.services import (
    adiantamento_service,
    config_service,
    estoque_service,
    financeiro_service,
    os_service,
    precificacao,
    variacao_service,
    venda_service,
)
from app.services.precificacao_documento import resolver_preco_linha
from app.services.precificacao_variacao import (
    MODO_PROGRESSIVA,
    TIPO_ACRESCIMO_FIXO,
    TIPO_MULTIPLICADOR,
    FaixaInvalidaError,
    FaixaPreco,
    Modificador,
    PrecoNaoCadastradoError,
    RegraPreco,
    calcular_linha,
    ratear_desconto,
    selecionar_faixa,
    selecionar_regra,
    validar_faixas,
)


# ============================================================================
# Cadastro
# ============================================================================


class TestSlugVariacao:
    """Testes para variacao_service._slug (cadastro de variações)."""

    def test_slug_remove_caracteres_especiais_e_maiuscula(self):
        """O slug mantém apenas alfanuméricos e converte para maiúsculas."""
        assert variacao_service._slug(" Papelaria A4! ") == "PAPELARI"

    def test_slug_remove_acentos(self):
        """Caracteres acentuados não entram no slug."""
        assert variacao_service._slug("Água") == "GUA"

    def test_slug_none_retorna_vazio(self):
        """Valor ausente gera slug vazio."""
        assert variacao_service._slug(None) == ""


class TestReajustePreco:
    """Testes para os helpers puros de reajuste de preço (config_service)."""

    def test_novo_preco_percentual(self):
        """Reajuste percentual incide sobre o preço atual."""
        resultado = config_service._novo_preco(
            Decimal("100.00"), "percentual", Decimal("10")
        )
        assert resultado == Decimal("110.00")

    def test_novo_preco_valor_fixo_negativo_limita_zero(self):
        """Preço resultante nunca é negativo."""
        resultado = config_service._novo_preco(
            Decimal("100.00"), "valor_fixo", Decimal("-150")
        )
        assert resultado == Decimal("0.00")

    def test_novo_preco_arredonda_duplas_casas(self):
        """O resultado é quantizado com ROUND_HALF_UP em duas casas."""
        resultado = config_service._novo_preco(
            Decimal("99.99"), "percentual", Decimal("10")
        )
        assert resultado == Decimal("109.99")

    def test_validar_categoria_sem_id_lanca_400(self):
        """Reajuste por categoria exige categoria informada."""
        with pytest.raises(HTTPException) as exc:
            config_service._validar("categoria", None)
        assert exc.value.status_code == 400

    def test_validar_todos_sem_categoria_passa(self):
        """Reajuste para todos não exige categoria."""
        assert config_service._validar("todos", None) is None

    def test_rotulo_criterio(self):
        """O rótulo segue o formato gravado no histórico."""
        assert config_service._rotulo_criterio("categoria", 7) == "categoria:7"
        assert config_service._rotulo_criterio("todos", None) == "todos"


class TestStatusEstoque:
    """Testes para os helpers puros de estoque (cadastro de produtos)."""

    def test_status_critico(self):
        """Saldo abaixo do mínimo é crítico."""
        assert estoque_service._status(Decimal("5"), Decimal("10")) == "critico"

    def test_status_atencao(self):
        """Saldo entre o mínimo e 1,5× o mínimo é atenção."""
        assert estoque_service._status(Decimal("12"), Decimal("10")) == "atencao"

    def test_status_normal(self):
        """Saldo acima de 1,5× o mínimo é normal."""
        assert estoque_service._status(Decimal("20"), Decimal("10")) == "normal"
        assert estoque_service._status(Decimal("0"), Decimal("0")) == "normal"

    def test_quantidade_e_dinheiro_arredondam_separadamente(self):
        """Quantidade usa 3 casas e valor usa 2 casas."""
        assert estoque_service._q(Decimal("1.2345")) == Decimal("1.235")
        assert estoque_service._money(Decimal("1.005")) == Decimal("1.01")


# ============================================================================
# Ordem de Serviço / Orçamento
# ============================================================================


class TestTotaisOrdemServico:
    """Testes para os_service._totais e helpers de arredondamento."""

    def test_totais_soma_itens_e_subtrai_desconto(self):
        """O total é a soma dos itens menos o desconto."""
        itens = [
            OrdemServicoItem(valor_total=Decimal("100.00")),
            OrdemServicoItem(valor_total=Decimal("50.00")),
        ]
        bruto, liquido = os_service._totais(itens, Decimal("10.00"))
        assert bruto == Decimal("150.00")
        assert liquido == Decimal("140.00")

    def test_totais_rejeita_desconto_maior_que_itens(self):
        """Desconto acima do valor dos itens é 400."""
        itens = [OrdemServicoItem(valor_total=Decimal("10.00"))]
        with pytest.raises(HTTPException) as exc:
            os_service._totais(itens, Decimal("10.01"))
        assert exc.value.status_code == 400

    def test_totais_sem_itens(self):
        """Lista vazia resulta em zero."""
        assert os_service._totais([], Decimal("0")) == (
            Decimal("0.00"),
            Decimal("0.00"),
        )

    def test_arredondamento_os_half_up(self):
        """_q usa ROUND_HALF_UP (não banker's rounding)."""
        assert os_service._q(Decimal("1.005")) == Decimal("1.01")

    def test_erro_integridade_os_e_conflito(self):
        """Violação de integridade é devolvida como 409."""
        assert os_service._erro_integridade().status_code == 409


class TestMontarItemOrdemServico:
    """Testes para os_service._montar_item (sem banco)."""

    def test_item_proprio_valor_manual(self):
        """Sem regra, o valor_unitario do payload é preservado."""
        payload = OsItemIn(
            produto_id=1,
            quantidade=Decimal("3"),
            valor_unitario=Decimal("10.00"),
            desconto=Decimal("2.00"),
        )
        item = os_service._montar_item(payload, seq=2)
        assert item.seq == 2
        assert item.valor_unitario == Decimal("10.00")
        assert item.valor_total == Decimal("28.00")
        assert item.tipo.value == "proprio"

    def test_item_com_regra_de_preco_sobrescreve_valor_enviado(self):
        """Com regra, o motor calcula o unitário e o total."""
        payload = OsItemIn(
            produto_id=1,
            quantidade=Decimal("2"),
            valor_unitario=Decimal("999.00"),
            desconto=Decimal("1.00"),
            regra_preco=RegraPrecoIn(preco_base=Decimal("10.00")),
        )
        item = os_service._montar_item(payload, seq=1)
        assert item.valor_unitario == Decimal("10.00")
        assert item.valor_total == Decimal("19.00")
        assert item._explicacao


# ============================================================================
# Vendas (PDV)
# ============================================================================


class TestTotaisVenda:
    """Testes para venda_service._totais."""

    def test_totais_soma_itens_e_subtrai_desconto(self):
        """Total líquido = soma dos itens - desconto."""
        itens = [
            VendaBalcaoItem(valor_total=Decimal("30.00")),
            VendaBalcaoItem(valor_total=Decimal("20.00")),
        ]
        bruto, liquido = venda_service._totais(itens, Decimal("5.00"))
        assert bruto == Decimal("50.00")
        assert liquido == Decimal("45.00")

    def test_totais_rejeita_desconto_maior_que_itens(self):
        """Desconto acima do total dos itens é 400."""
        itens = [VendaBalcaoItem(valor_total=Decimal("10.00"))]
        with pytest.raises(HTTPException) as exc:
            venda_service._totais(itens, Decimal("11.00"))
        assert exc.value.status_code == 400


class TestValidarPagamentosVenda:
    """Testes para venda_service._validar_pagamentos (split payment)."""

    @staticmethod
    def _venda(pagamentos):
        return VendaCreate(
            forma_pagamento=FormaPagamento.DINHEIRO,
            itens=[
                VendaItemIn(
                    produto_id=1,
                    quantidade=Decimal("1"),
                    valor_unitario=Decimal("50.00"),
                )
            ],
            pagamentos=pagamentos,
        )

    def test_sem_pagamentos_retorna_lista_vazia(self):
        """Venda legada sem split não exige validação."""
        assert venda_service._validar_pagamentos(self._venda(None), Decimal("50.00")) == []

    def test_split_fecha_com_total(self):
        """Formas de pagamento são devolvidas quando somam o total."""
        pagamentos = [
            PagamentoVendaIn(
                forma_pagamento=FormaPagamento.DINHEIRO, valor=Decimal("30.00")
            ),
            PagamentoVendaIn(forma_pagamento=FormaPagamento.PIX, valor=Decimal("20.00")),
        ]
        resultado = venda_service._validar_pagamentos(
            self._venda(pagamentos), Decimal("50.00")
        )
        assert resultado == pagamentos

    def test_split_divergente_lanca_400(self):
        """Soma diferente do total da venda é 400."""
        pagamentos = [
            PagamentoVendaIn(
                forma_pagamento=FormaPagamento.DINHEIRO, valor=Decimal("30.00")
            )
        ]
        with pytest.raises(HTTPException) as exc:
            venda_service._validar_pagamentos(self._venda(pagamentos), Decimal("50.00"))
        assert exc.value.status_code == 400

    def test_limite_de_dez_formas(self):
        """Mais de 10 formas de pagamento são recusadas."""
        pagamentos = [
            PagamentoVendaIn(
                forma_pagamento=FormaPagamento.DINHEIRO, valor=Decimal("1.00")
            )
            for _ in range(11)
        ]
        with pytest.raises(HTTPException) as exc:
            venda_service._validar_pagamentos(self._venda(pagamentos), Decimal("11.00"))
        assert exc.value.status_code == 400


class TestMontarItemVenda:
    """Testes para venda_service._montar_item (sem banco)."""

    def test_item_legado(self):
        """Sem regra, o preço enviado pelo PDV é usado."""
        payload = VendaItemIn(
            produto_id=1,
            quantidade=Decimal("3"),
            valor_unitario=Decimal("10.00"),
            desconto=Decimal("1.00"),
        )
        item = venda_service._montar_item(payload, seq=1)
        assert item.seq == 1
        assert item.valor_unitario == Decimal("10.00")
        assert item.valor_total == Decimal("29.00")

    def test_item_com_regra_de_preco(self):
        """Com regra, o unitário é o calculado pelo motor."""
        payload = VendaItemIn(
            produto_id=1,
            quantidade=Decimal("2"),
            valor_unitario=Decimal("1.00"),
            desconto=Decimal("5.00"),
            regra_preco=RegraPrecoIn(preco_base=Decimal("50.00")),
        )
        item = venda_service._montar_item(payload, seq=1)
        assert item.valor_unitario == Decimal("50.00")
        assert item.valor_total == Decimal("95.00")


# ============================================================================
# Financeiro
# ============================================================================


class TestExigenciaAdiantamento:
    """Testes para adiantamento_service.exigencia e formatação."""

    def test_cliente_sem_exigencia(self):
        """Cliente sem adiantamento/sinal não exige nada."""
        cliente = Cliente(
            nome_razao="Cliente Teste",
            pagamento_adiantado=False,
            sinal=False,
            sinal_pct=Decimal("50"),
        )
        assert adiantamento_service.exigencia(cliente, Decimal("100.00")) is None

    def test_cliente_ausente(self):
        """Venda avulsa não tem regra de adiantamento."""
        assert adiantamento_service.exigencia(None, Decimal("100.00")) is None

    def test_pagamento_adiantado_exige_total(self):
        """Adiantamento integral exige o valor total do documento."""
        cliente = Cliente(
            nome_razao="Cliente Teste",
            pagamento_adiantado=True,
            sinal=False,
            sinal_pct=Decimal("50"),
        )
        rotulo, valor = adiantamento_service.exigencia(cliente, "200")
        assert rotulo == "pagamento adiantado (total)"
        assert valor == Decimal("200.00")

    def test_sinal_percentual(self):
        """Sinal calcula o percentual do total e formata rótulo limpo."""
        cliente = Cliente(
            nome_razao="Cliente Teste",
            pagamento_adiantado=False,
            sinal=True,
            sinal_pct=Decimal("30.00"),
        )
        rotulo, valor = adiantamento_service.exigencia(cliente, Decimal("200.00"))
        assert rotulo == "sinal de 30%"
        assert valor == Decimal("60.00")

    def test_formatacao_brl_e_percentual(self):
        """Formatação usa vírgula decimal e remove zeros à direita."""
        assert adiantamento_service._brl(Decimal("1234.5")) == "R$ 1234,50"
        assert adiantamento_service._fmt_pct(Decimal("30.00")) == "30"
        assert adiantamento_service._fmt_pct(Decimal("12.50")) == "12,5"


class TestArredondamentoFinanceiro:
    """Testes para financeiro_service._q."""

    def test_q_half_up_e_aceita_string(self):
        """Arredonda para 2 casas com ROUND_HALF_UP."""
        assert financeiro_service._q("1.005") == Decimal("1.01")

    def test_q_none_retorna_zero(self):
        """Valor ausente vira zero."""
        assert financeiro_service._q(None) == Decimal("0.00")


# ============================================================================
# Motor de preço compartilhado (O.S. e vendas)
# ============================================================================


class TestMotorPrecificacao:
    """Testes para cálculo puro de CP/VO e snapshot de item terceirizado."""

    def test_calcular_cp_padrao(self):
        """CP = VF × (1 + acréscimo%), arredondado ao final."""
        assert precificacao.calcular_cp(
            Decimal("87.35"), Decimal("130")
        ) == Decimal("200.91")

    def test_calcular_vo_sobre_cp_arredondado(self):
        """VO usa o CP já arredondado (fórmula normativa sequencial)."""
        cp = precificacao.calcular_cp(Decimal("0.05"), Decimal("130"))
        assert cp == Decimal("0.12")
        assert precificacao.calcular_vo(cp, Decimal("6")) == Decimal("0.13")

    def test_snapshot_vf_total_nao_recalcula_por_unitario(self):
        """VF total preserva o VO total, derivando o unitário por divisão."""
        snap = precificacao.snapshot_item_terceirizado(
            Decimal("35.00"),
            Decimal("130"),
            Decimal("6"),
            quantidade=24,
            vf_tipo="total",
        )
        assert snap["cp"] == "80.50"
        assert snap["vo"] == "85.33"
        assert snap["vo_unitario"] == "3.5554"
        assert snap["vo_total"] == "85.33"

    def test_validacoes_de_percentual_e_vf(self):
        """Percentuais e VF negativos são rejeitados."""
        with pytest.raises(ValueError):
            precificacao._pct_valido(Decimal("-1"), "acréscimo")
        with pytest.raises(ValueError):
            precificacao._vf_valido(Decimal("-0.01"))
        with pytest.raises(ValueError):
            precificacao._vf_tipo_valido("desconhecido")


class TestMotorFaixas:
    """Testes para as funções puras de faixas de preço."""

    @staticmethod
    def _faixas():
        return (
            FaixaPreco(1, 99, Decimal("10.00")),
            FaixaPreco(100, 200, Decimal("8.00")),
        )

    def test_validar_faixas_contínuas_retorna_none(self):
        """Faixas válidas não retornam valor (nem lançam exceção)."""
        assert validar_faixas(self._faixas()) is None

    def test_validar_faixas_primeira_deve_começar_em_um(self):
        """A primeira faixa sempre começa em 1."""
        with pytest.raises(FaixaInvalidaError):
            validar_faixas([FaixaPreco(2, 99, Decimal("10.00"))])

    def test_validar_faixas_descontínuas(self):
        """Não pode haver buraco entre faixas."""
        with pytest.raises(FaixaInvalidaError):
            validar_faixas(
                [
                    FaixaPreco(1, 9, Decimal("10.00")),
                    FaixaPreco(11, 20, Decimal("8.00")),
                ]
            )

    def test_selecionar_faixa(self):
        """A faixa correta é escolhida pela quantidade."""
        faixas = self._faixas()
        assert selecionar_faixa(faixas, 5) == faixas[0]
        assert selecionar_faixa(faixas, 150) == faixas[1]
        assert selecionar_faixa(faixas, 500) is None

    def test_calcular_linha_com_faixa_e_modificadores(self):
        """O campo correto do resultado é `total`."""
        regra = RegraPreco(
            preco_base=Decimal("10.00"),
            faixas=self._faixas(),
            modificadores=(
                Modificador(TIPO_MULTIPLICADOR, Decimal("2")),
                Modificador(TIPO_ACRESCIMO_FIXO, Decimal("5.00"), "Entrega"),
            ),
        )
        linha = calcular_linha(regra, 10)
        assert linha.preco_unitario == Decimal("20.0000")
        assert linha.valor_itens == Decimal("200.00")
        assert linha.acrescimos_fixos == Decimal("5.00")
        assert linha.total == Decimal("205.00")
        assert linha.faixa == regra.faixas[0]
        assert linha.explicacao

    def test_calcular_linha_mínimo_e_progressiva(self):
        """Mínimo por linha e modo progressivo são aplicados."""
        regra_minimo = RegraPreco(
            preco_base=Decimal("10.00"),
            faixas=self._faixas(),
            minimo=Decimal("300.00"),
        )
        linha = calcular_linha(regra_minimo, 10)
        assert linha.total == Decimal("300.00")
        assert linha.minimo_aplicado == Decimal("200.00")

        regra_progressiva = RegraPreco(
            preco_base=Decimal("10.00"),
            faixas=(
                FaixaPreco(1, 10, Decimal("10.00")),
                FaixaPreco(11, 20, Decimal("8.00")),
            ),
            modo_faixa=MODO_PROGRESSIVA,
        )
        progressiva = calcular_linha(regra_progressiva, 15)
        assert progressiva.total == Decimal("140.00")
        assert progressiva.preco_unitario == Decimal("9.3333")

    def test_calcular_linha_sem_preco_cadastrado(self):
        """Preço zero é erro explícito, nunca total zero silencioso."""
        with pytest.raises(PrecoNaoCadastradoError):
            calcular_linha(RegraPreco(preco_base=Decimal("0")), 1)

    def test_ratear_desconto_residuo_na_ultima_linha(self):
        """O resíduo do arredondamento fica na última linha."""
        rateios = ratear_desconto(
            [Decimal("10.00"), Decimal("10.00"), Decimal("10.00")],
            Decimal("0.01"),
        )
        assert rateios == [Decimal("0.00"), Decimal("0.00"), Decimal("0.01")]
        assert sum(rateios) == Decimal("0.01")

    def test_ratear_desconto_valida_entrada(self):
        """Lista vazia, desconto negativo ou maior que o total são erros."""
        with pytest.raises(ValueError):
            ratear_desconto([], Decimal("1"))
        with pytest.raises(ValueError):
            ratear_desconto([Decimal("10.00")], Decimal("-1"))
        with pytest.raises(ValueError):
            ratear_desconto([Decimal("10.00")], Decimal("11"))

    def test_selecionar_regra_precedencia(self):
        """A primeira regra não nula define a origem."""
        regra_filial = RegraPreco(preco_base=Decimal("20.00"))
        origem, regra = selecionar_regra(
            [
                ("tabela_cliente", None),
                ("tabela_filial", regra_filial),
                ("tabela_padrao", RegraPreco(preco_base=Decimal("10.00"))),
            ]
        )
        assert origem == "tabela_filial"
        assert regra is regra_filial
        with pytest.raises(PrecoNaoCadastradoError):
            selecionar_regra([("tabela_cliente", None)])


class TestResolverPrecoLinha:
    """Testes para precificacao_documento.resolver_preco_linha (sem banco)."""

    def test_sem_regra_usar_valor_enviado(self):
        """Sem regra, mantém o comportamento legado."""
        unitario, total, explicacao = resolver_preco_linha(
            valor_unitario=Decimal("10.00"),
            quantidade=Decimal("3"),
            desconto=Decimal("2.00"),
            regra=None,
        )
        assert unitario == Decimal("10.00")
        assert total == Decimal("28.00")
        assert explicacao == []

    def test_com_regra_retorna_explicacao(self):
        """Com regra, o total vem do motor e a explicação é devolvida."""
        unitario, total, explicacao = resolver_preco_linha(
            valor_unitario=Decimal("1.00"),
            quantidade=Decimal("2"),
            desconto=Decimal("5.00"),
            regra=RegraPrecoIn(preco_base=Decimal("50.00")),
        )
        assert unitario == Decimal("50.00")
        assert total == Decimal("95.00")
        assert any("Preço base" in texto for texto in explicacao)

    def test_quantidade_fracionaria_com_regra_e_422(self):
        """Regra por faixa exige quantidade inteira."""
        with pytest.raises(HTTPException) as exc:
            resolver_preco_linha(
                valor_unitario=Decimal("10.00"),
                quantidade=Decimal("1.5"),
                desconto=Decimal("0"),
                regra=RegraPrecoIn(preco_base=Decimal("50.00")),
            )
        assert exc.value.status_code == 422
