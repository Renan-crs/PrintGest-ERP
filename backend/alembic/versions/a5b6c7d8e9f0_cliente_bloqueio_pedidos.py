"""Bloqueio operacional de novos pedidos por cliente

Revision ID: a5b6c7d8e9f0
Revises: f2a4b8c9d0e1
Create Date: 2026-11-28

MIGRATION ADITIVA: acrescenta `cliente.bloqueio_pedidos` (BOOLEAN NOT NULL,
default false). Nenhum cliente existente é marcado automaticamente e nenhum
dado é alterado/apagado. Aplicação em produção somente com autorização e
backup prévio.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "a5b6c7d8e9f0"
down_revision = "f2a4b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cliente",
        sa.Column(
            "bloqueio_pedidos",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("cliente", "bloqueio_pedidos")
