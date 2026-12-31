"""evals/ops: ops_heartbeats (local dead-man), compliance_tombstones (GDPR purge)

Revision ID: 0007
Revises: 0005_pipeline
Create Date: 2026-11-15
"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007"
down_revision: str | None = "0005_pipeline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.create_table(
        "ops_heartbeats",
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("beat_at", TS, nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("source"),
    )
    op.create_table(
        "compliance_tombstones",
        sa.Column("hash", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("purged_id", sa.String(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("hash"),
    )
    op.create_index(op.f("ix_compliance_tombstones_purged_id"), "compliance_tombstones", ["purged_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_compliance_tombstones_purged_id"), table_name="compliance_tombstones")
    op.drop_table("compliance_tombstones")
    op.drop_table("ops_heartbeats")
