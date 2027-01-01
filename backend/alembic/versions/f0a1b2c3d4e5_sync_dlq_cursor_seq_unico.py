"""Sync com DLQ, cursor e seq único por filial (AUD-05, 0.6.45).

- `evento_sync` ganha schema_version/tentativas/status/ultimo_erro/
  proxima_tentativa_em/correlation_id (RF-SY-08); status das linhas
  antigas é derivado de `enviado_em`.
- Seq duplicado pré-existente (corrida do max(seq)+1) é renumerado de
  forma segura: a primeira ocorrência de cada (filial, seq) mantém o
  seq; as demais recebem seq novo acima do máximo da filial, na ordem
  (seq, criado_em, id), preservando uuid/payload. Nada é apagado.
- Constraint única (filial_id, seq) (RF-SY-10).
- `sync_estado_filial`: contador de seq + cursor confirmado + lacuna,
  semeado com o maior seq de cada filial.
- `sync_dead_letter`: DLQ persistente (RF-SY-22..24).

Revision ID: f0a1b2c3d4e5
Revises: e9a1b2c3d4e5
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f0a1b2c3d4e5"
down_revision: str | Sequence[str] | None = "e9a1b2c3d4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "evento_sync",
        sa.Column(
            "schema_version",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )
    op.add_column(
        "evento_sync",
        sa.Column(
            "tentativas", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "evento_sync",
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default=sa.text("'pendente'"),
        ),
    )
    op.add_column("evento_sync", sa.Column("ultimo_erro", sa.Text()))
    op.add_column(
        "evento_sync",
        sa.Column("proxima_tentativa_em", sa.DateTime(timezone=True)),
    )
    op.add_column("evento_sync", sa.Column("correlation_id", sa.String(64)))
    op.execute("UPDATE evento_sync SET status = 'enviado' WHERE enviado_em IS NOT NULL")

    # Renumera duplicados de (filial_id, seq) preservando a 1ª ocorrência.
    op.execute(
        """
        WITH duplicados AS (
            SELECT id, filial_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY filial_id, seq
                       ORDER BY criado_em, id
                   ) AS ordem,
                   ROW_NUMBER() OVER (
                       PARTITION BY filial_id
                       ORDER BY seq, criado_em, id
                   ) AS posicao
            FROM evento_sync
        ),
        maximos AS (
            SELECT filial_id, MAX(seq) AS maximo
            FROM evento_sync GROUP BY filial_id
        ),
        renumerar AS (
            SELECT d.id,
                   m.maximo + ROW_NUMBER() OVER (
                       PARTITION BY d.filial_id ORDER BY d.posicao
                   ) AS novo_seq
            FROM duplicados d
            JOIN maximos m ON m.filial_id = d.filial_id
            WHERE d.ordem > 1
        )
        UPDATE evento_sync e
        SET seq = r.novo_seq
        FROM renumerar r
        WHERE e.id = r.id
        """
    )
    op.create_unique_constraint(
        "uq_evento_sync_filial_seq", "evento_sync", ["filial_id", "seq"]
    )
    op.create_index(
        "idx_evento_sync_retry",
        "evento_sync",
        ["filial_id", "status", "proxima_tentativa_em", "seq"],
    )

    op.create_table(
        "sync_estado_filial",
        sa.Column(
            "filial_id",
            sa.BigInteger(),
            sa.ForeignKey("filial.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "ultimo_seq_emitido",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "cursor_seq",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("lacuna_inicio", sa.BigInteger()),
        sa.Column("lacuna_fim", sa.BigInteger()),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    # Semeia contador a partir do maior seq já emitido por filial. O
    # cursor nasce 0 e avança no próximo envio confirmado — conservador:
    # nunca afirma confirmação que a migration não pode provar.
    op.execute(
        """
        INSERT INTO sync_estado_filial (filial_id, ultimo_seq_emitido)
        SELECT filial_id, MAX(seq) FROM evento_sync GROUP BY filial_id
        """
    )

    op.create_table(
        "sync_dead_letter",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("evento_uuid", sa.String(36), nullable=False),
        sa.Column(
            "filial_id",
            sa.BigInteger(),
            sa.ForeignKey("filial.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("entidade", sa.String(60), nullable=False),
        sa.Column("entidade_id", sa.BigInteger()),
        sa.Column("operacao", sa.String(20), nullable=False),
        sa.Column("payload", postgresql.JSONB()),
        sa.Column(
            "schema_version",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column("correlation_id", sa.String(64)),
        sa.Column("classificacao", sa.String(30), nullable=False),
        sa.Column("motivo", sa.Text(), nullable=False),
        sa.Column(
            "tentativas", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default=sa.text("'pendente'"),
        ),
        sa.Column("evento_criado_em", sa.DateTime(timezone=True)),
        sa.Column(
            "movido_em",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("reprocessado_em", sa.DateTime(timezone=True)),
        sa.Column(
            "reprocessado_por",
            sa.BigInteger(),
            sa.ForeignKey("usuario.id"),
        ),
        sa.UniqueConstraint("evento_uuid", name="uq_sync_dlq_evento_uuid"),
    )
    op.create_index(
        "idx_sync_dlq_fila",
        "sync_dead_letter",
        ["filial_id", "status", "movido_em"],
    )


def downgrade() -> None:
    op.drop_index("idx_sync_dlq_fila", table_name="sync_dead_letter")
    op.drop_table("sync_dead_letter")
    op.drop_table("sync_estado_filial")
    op.drop_index("idx_evento_sync_retry", table_name="evento_sync")
    op.drop_constraint("uq_evento_sync_filial_seq", "evento_sync", type_="unique")
    op.drop_column("evento_sync", "correlation_id")
    op.drop_column("evento_sync", "proxima_tentativa_em")
    op.drop_column("evento_sync", "ultimo_erro")
    op.drop_column("evento_sync", "status")
    op.drop_column("evento_sync", "tentativas")
    op.drop_column("evento_sync", "schema_version")
