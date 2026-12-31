"""dataplane gaps: held-call replay columns, block cache, resolution queue, repair requests

Revision ID: 0008_dataplane
Revises: 0007
Create Date: 2026-11-14
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_dataplane"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("llm_held_calls", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("llm_held_calls", sa.Column("result", postgresql.JSONB(), nullable=True))
    op.add_column("llm_held_calls", sa.Column("error", sa.Text(), nullable=True))

    op.create_table(
        "block_cache",
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column("block", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output", postgresql.JSONB(), nullable=True),
        sa.Column("run_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("hits", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_block_cache_block", "block_cache", ["block"])

    op.create_table(
        "resolution_queue",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("a", sa.String(), nullable=False),
        sa.Column("b", sa.String(), nullable=False),
        sa.Column("probability", sa.Float(), nullable=False, server_default="0"),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("evidence", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("reason", sa.String(), nullable=False, server_default="low_confidence"),
        sa.Column("status", sa.String(), nullable=False, server_default="open"),
        sa.Column("verdict", sa.String(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("decided_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.UniqueConstraint("a", "b", name="uq_resolution_queue_pair"),
    )
    op.create_index("idx_resolution_queue_open", "resolution_queue", ["status", "probability"])

    op.create_table(
        "repair_requests",
        sa.Column("request_id", sa.String(), primary_key=True),
        sa.Column("kind", sa.String(), nullable=False, server_default="channel"),
        sa.Column("ref", sa.String(), nullable=False),
        sa.Column("connection_id", sa.String(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(), nullable=False, server_default="open"),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("resolved_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.create_index("ix_repair_requests_ref", "repair_requests", ["ref"])
    op.create_index("ix_repair_requests_status", "repair_requests", ["status"])


def downgrade() -> None:
    op.drop_table("repair_requests")
    op.drop_table("resolution_queue")
    op.drop_table("block_cache")
    for c in ("error", "result", "attempts"):
        op.drop_column("llm_held_calls", c)
