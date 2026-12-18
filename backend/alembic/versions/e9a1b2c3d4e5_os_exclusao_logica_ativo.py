"""Exclusão lógica de OS/orçamento: `ordem_servico.ativo` (0.6.32).

O DELETE da API passa a desativar (ativo=false) em vez de cancelar: a OS
some de lista/detalhe/edição e volta com `restaurar` (suporte). Coluna NOT
NULL com default true — registros existentes nascem visíveis.

Revision ID: e9a1b2c3d4e5
Revises: d8e9f0a1b2c3
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e9a1b2c3d4e5"
down_revision: str | Sequence[str] | None = "d8e9f0a1b2c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ordem_servico",
        sa.Column(
            "ativo",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "agendamento",
        sa.Column(
            "ativo",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )


def downgrade() -> None:
    op.drop_column("agendamento", "ativo")
    op.drop_column("ordem_servico", "ativo")
