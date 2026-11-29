# SPDX-License-Identifier: Apache-2.0
"""Domínio de negócio — regras puras, sem dependência de UI ou framework.

Módulos:
- ordem_servico: regras de OS/Orçamento (status, transições, validações)
- pagamento: condições de pagamento, sinais, parcelas
- precificacao: precificação, margens, reajustes, impostos
"""

from printgest.core.dominio.ordem_servico import (
    FORMA_PAGAMENTO_LABEL,
    FORMAS_PAGAMENTO,
    STATUS_CLASSE,
    STATUS_ORDEM,
    TIPOS_OS,
    StatusOs,
    TipoOs,
    calcular_valor_total,
    ordenar_por_status,
    proximo_status,
    rotulo_proximo_status,
    rotulo_status,
    status_badge_class,
    validar_os_criacao,
    validar_transicao,
    validar_transicao_status,
)
from printgest.core.dominio.pagamento import (
    FORMAS_PAGAMENTO_LABEL,
    TIPOS_CONDICAO_LABEL,
    calcular_parcelas,
    calcular_troco,
    calcular_troco_formatado,
    calcular_valor_sinal,
    validar_condicao_pagamento,
    validar_pagamento_recebido,
)
from printgest.core.dominio.precificacao import (
    aplicar_acrescimo,
    aplicar_desconto,
    aplicar_reajuste,
    calcular_margem,
    calcular_markup,
    calcular_preco_com_margem,
    preco_com_imposto,
    preco_sem_imposto,
    simular_reajuste,
)

__all__ = [
    "FORMAS_PAGAMENTO",
    "FORMAS_PAGAMENTO_LABEL",
    "FORMA_PAGAMENTO_LABEL",
    "STATUS_CLASSE",
    "STATUS_ORDEM",
    "TIPOS_CONDICAO_LABEL",
    "TIPOS_OS",
    # ordem_servico
    "StatusOs",
    "TipoOs",
    "aplicar_acrescimo",
    "aplicar_desconto",
    "aplicar_reajuste",
    "calcular_margem",
    "calcular_markup",
    "calcular_parcelas",
    # precificacao
    "calcular_preco_com_margem",
    "calcular_troco",
    "calcular_troco_formatado",
    "calcular_valor_sinal",
    "calcular_valor_total",
    "ordenar_por_status",
    "preco_com_imposto",
    "preco_sem_imposto",
    "proximo_status",
    "rotulo_proximo_status",
    "rotulo_status",
    "simular_reajuste",
    "status_badge_class",
    # pagamento
    "validar_condicao_pagamento",
    "validar_os_criacao",
    "validar_pagamento_recebido",
    "validar_transicao",
    "validar_transicao_status",
]
