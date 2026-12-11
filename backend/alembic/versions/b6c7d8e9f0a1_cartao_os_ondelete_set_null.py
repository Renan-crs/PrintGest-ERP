"""FKs do módulo Projetos com ON DELETE SET NULL (RN2)

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
Create Date: 2026-12-11

O cartão espelhado da OS (RN2) referencia `ordem_servico` e usuários
(criador/responsável/atividade) sem cascade: apagar a OS ou purgar um usuário
ficava bloqueado pela FK. Com SET NULL o cartão vira avulso/desvinculado em
vez de impedir a exclusão — nenhum dado de cartão é apagado. FKs não-nuláveis
(membro PK, autor de comentário) permanecem RESTRICT de propósito.
"""

from __future__ import annotations

from alembic import op

revision = "b6c7d8e9f0a1"
down_revision = "a5b6c7d8e9f0"
branch_labels = None
depends_on = None

# (tabela, constraint, tabela referenciada, colunas locais, colunas referenciadas)
_FKS = [
    (
        "cartao",
        "cartao_ordem_servico_id_fkey",
        "ordem_servico",
        ["ordem_servico_id"],
        ["id"],
    ),
    (
        "cartao",
        "cartao_criado_por_fkey",
        "usuario",
        ["criado_por"],
        ["id"],
    ),
    (
        "cartao",
        "cartao_ultimo_responsavel_id_fkey",
        "usuario",
        ["ultimo_responsavel_id"],
        ["id"],
    ),
    (
        "quadro_lista",
        "quadro_lista_usuario_dono_id_fkey",
        "usuario",
        ["usuario_dono_id"],
        ["id"],
    ),
    (
        "cartao_membro",
        "cartao_membro_adicionado_por_fkey",
        "usuario",
        ["adicionado_por"],
        ["id"],
    ),
    (
        "cartao_checklist_item",
        "cartao_checklist_item_responsavel_id_fkey",
        "usuario",
        ["responsavel_id"],
        ["id"],
    ),
    (
        "cartao_atividade",
        "cartao_atividade_usuario_id_fkey",
        "usuario",
        ["usuario_id"],
        ["id"],
    ),
]


def upgrade() -> None:
    for tabela, constraint, ref, colunas, ref_colunas in _FKS:
        op.drop_constraint(constraint, tabela, type_="foreignkey")
        op.create_foreign_key(
            constraint, tabela, ref, colunas, ref_colunas, ondelete="SET NULL"
        )


def downgrade() -> None:
    for tabela, constraint, ref, colunas, ref_colunas in _FKS:
        op.drop_constraint(constraint, tabela, type_="foreignkey")
        op.create_foreign_key(constraint, tabela, ref, colunas, ref_colunas)
