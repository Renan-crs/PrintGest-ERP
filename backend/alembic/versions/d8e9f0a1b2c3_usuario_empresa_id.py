"""Vínculo de empresa do usuário (gestor): `usuario.empresa_id`.

Backfill apenas das contas com filial (empresa da filial). Gestores
legados (filial nula) ficam nulos e seguem a regra transitória de
unicidade em `tenants.usuario_por_login` até o próximo cadastro/reset,
que grava a empresa do tenant.

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d8e9f0a1b2c3"
down_revision: str | Sequence[str] | None = "c7d8e9f0a1b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "usuario",
        sa.Column("empresa_id", sa.BigInteger(), nullable=True),
    )
    op.create_foreign_key(
        "fk_usuario_empresa",
        "usuario",
        "empresa",
        ["empresa_id"],
        ["id"],
    )
    op.execute(
        "UPDATE usuario u SET empresa_id = f.empresa_id "
        "FROM filial f WHERE f.id = u.filial_id AND u.empresa_id IS NULL"
    )


def downgrade() -> None:
    op.drop_constraint("fk_usuario_empresa", "usuario", type_="foreignkey")
    op.drop_column("usuario", "empresa_id")
