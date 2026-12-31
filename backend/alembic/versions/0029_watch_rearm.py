"""Reopened watches wait for new evidence instead of repeating the old match."""
import sqlalchemy as sa

from alembic import op

revision = "0029_watch_rearm"
down_revision = "0028_thread_configuration"
branch_labels = depends_on = None


def upgrade():
    op.add_column("follow_ups", sa.Column("reopened_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM follow_ups WHERE reopened_at IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Cannot discard the evidence boundary of reopened watches")
    op.drop_column("follow_ups", "reopened_at")
