"""pipeline governance: alerts.as_of + delivery, corrections.cited_by + detail, products.approved_by

Revision ID: 0005_pipeline
Revises: 0006
Create Date: 2026-11-14
"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005_pipeline"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("alerts", sa.Column("as_of", sa.TIMESTAMP(timezone=True), nullable=True))
    op.create_index(op.f("ix_alerts_as_of"), "alerts", ["as_of"], unique=False)
    op.execute("update alerts set as_of = created_at where as_of is null")
    op.add_column("alerts", sa.Column("delivery", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                                      server_default="{}"))
    op.add_column("corrections", sa.Column("cited_by", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                                           server_default="[]"))
    op.add_column("corrections", sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                                           server_default="{}"))
    op.add_column("products", sa.Column("approved_by", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "approved_by")
    op.drop_column("corrections", "detail")
    op.drop_column("corrections", "cited_by")
    op.drop_column("alerts", "delivery")
    op.drop_index(op.f("ix_alerts_as_of"), table_name="alerts")
    op.drop_column("alerts", "as_of")
