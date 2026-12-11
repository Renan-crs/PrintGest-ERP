"""cartao.ordem_servico_id ON DELETE SET NULL (RN2)

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
Create Date: 2026-12-11

O cartão espelhado da OS (RN2) referencia `ordem_servico` sem cascade: apagar
a OS (limpeza/purga) deixava a FK bloquear. Com SET NULL o cartão vira avulso
em vez de impedir a exclusão — nenhum dado de cartão é apagado.
"""

from __future__ import annotations

from alembic import op

revision = "b6c7d8e9f0a1"
down_revision = "a5b6c7d8e9f0"
branch_labels = None
depends_on = None

_CONSTRAINT = "cartao_ordem_servico_id_fkey"


def upgrade() -> None:
    op.drop_constraint(_CONSTRAINT, "cartao", type_="foreignkey")
    op.create_foreign_key(
        _CONSTRAINT,
        "cartao",
        "ordem_servico",
        ["ordem_servico_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(_CONSTRAINT, "cartao", type_="foreignkey")
    op.create_foreign_key(
        _CONSTRAINT,
        "cartao",
        "ordem_servico",
        ["ordem_servico_id"],
        ["id"],
    )
