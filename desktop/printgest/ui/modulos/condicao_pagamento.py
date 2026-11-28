"""Mixin da condição de pagamento antecipado do cliente (O.S. e Venda Balcão).

O cliente pode ser marcado com `pagamento_adiantado` (100% do total) **ou**
`sinal` (`sinal_pct%` do total) — nunca os dois. Quando qualquer uma dessas
condições existe, criar O.S./venda exige confirmar o recebimento.

Centraliza o cache de flags por cliente, o rótulo dinâmico do check-box e o
gate de validação. A subclasse precisa criar, em `_secoes()`, `self._cliente`
(`CampoCombo`) e `self._pagamento_confirmado` (`CampoCheck`).
"""

from __future__ import annotations

from printgest.core import catalogos
from printgest.ui.formulario import formatar_percentual


class CondicaoPagamentoCliente:
    """Fonte única da regra de confirmação de pagamento para a UI."""

    # Primeira opção do combo de clientes (ex.: venda balcão usa "Consumidor
    # final"); O.S. deixa vazio porque o cliente é obrigatório.
    CLIENTE_OPCAO_PADRAO: tuple | None = None

    def _iniciar_condicao_pagamento(self) -> None:
        self._cliente_flags: dict = {}
        self._bloqueio_avisado_para = None

    def _carregar_clientes_flags(self) -> None:
        catalogos.carregar(
            "clientes",
            # Router de cadastros exige OPERADOR e limita a 200; o espelho de
            # leitura /v1/pdv/clientes atende CAIXA (PDV) e OPERADOR (O.S.).
            lambda: self._api.listar("pdv/clientes", limit=1000),
            on_ok=self._clientes_flags_recebidos,
        )

    def _clientes_flags_recebidos(self, saida: dict) -> None:
        dados = saida.get("data", [])
        self._cliente_flags = {
            r["id"]: (
                bool(r.get("pagamento_adiantado")),
                bool(r.get("sinal")),
                r.get("sinal_pct"),
                bool(r.get("bloqueio_pedidos")),
            )
            for r in dados
        }
        opcoes = [(r["id"], r["nome_razao"]) for r in dados]
        if self.CLIENTE_OPCAO_PADRAO is not None:
            opcoes.insert(0, self.CLIENTE_OPCAO_PADRAO)
        self._cliente.alterar_opcoes(opcoes)
        self._cliente_mudou()

    def _cliente_bloqueado(self) -> bool:
        """True quando o cliente selecionado está bloqueado no cadastro."""
        flags = self._cliente_flags.get(
            self._cliente.valor(), (False, False, None, False)
        )
        return bool(flags[3]) if len(flags) > 3 else False

    def _cliente_mudou(self) -> None:
        adiantado, sinal, pct = self._cliente_flags.get(
            self._cliente.valor(), (False, False, None, False)
        )[:3]
        if adiantado:
            texto = "Pagamento já recebido — adiantamento (total)"
        elif sinal:
            texto = f"Pagamento já recebido — sinal de {formatar_percentual(pct)}%"
        else:
            texto = "Pagamento já recebido"
        self._pagamento_confirmado.widget.setText(texto)

    def _exigencia_pendente(self) -> str | None:
        """Rótulo curto da condição não confirmada, ou `None` quando liberado."""
        adiantado, sinal, _pct = self._cliente_flags.get(
            self._cliente.valor(), (False, False, None, False)
        )[:3]
        if (adiantado or sinal) and not self._pagamento_confirmado.valor():
            return "pagamento adiantado (total)" if adiantado else "sinal"
        return None

    def _exigencia_do_cliente(self, cliente_id) -> str | None:
        """Rótulo descritivo da condição de um cliente, ou `None` se não houver."""
        adiantado, sinal, pct = self._cliente_flags.get(
            cliente_id, (False, False, None, False)
        )[:3]
        if adiantado:
            return "pagamento adiantado (total)"
        if sinal:
            return f"sinal de {formatar_percentual(pct)}%"
        return None
