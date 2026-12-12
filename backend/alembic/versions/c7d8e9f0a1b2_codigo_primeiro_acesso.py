"""Código de posse do primeiro acesso (P1): hash + expiração em `usuario`.

Revision ID: c7d8e9f0a1b2
Revises: b6c7d8e9f0a1
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c7d8e9f0a1b2"
down_revision: str | Sequence[str] | None = "b6c7d8e9f0a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "usuario",
        sa.Column("codigo_primeiro_acesso_hash", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "usuario",
        sa.Column(
            "codigo_primeiro_acesso_expira_em",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("usuario", "codigo_primeiro_acesso_expira_em")
    op.drop_column("usuario", "codigo_primeiro_acesso_hash")
