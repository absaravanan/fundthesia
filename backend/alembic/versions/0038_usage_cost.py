"""Usage provenance and workspace cost alert settings."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "0038_usage_cost"
down_revision = "0037_retained_scoring_history"
branch_labels = depends_on = None


def upgrade():
    op.add_column("llm_calls", sa.Column("activity_mode", sa.String(), nullable=True))
    op.create_index("ix_llm_calls_activity_mode", "llm_calls", ["activity_mode"])
    op.add_column("llm_calls", sa.Column("usage_observed", sa.Boolean(), nullable=True))
    op.add_column("llm_calls", sa.Column("price_snapshot", JSONB(), nullable=True))
    op.create_table("usage_settings",
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("alerts_enabled", sa.Boolean(), nullable=False),
        sa.Column("alert_percent", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_usage_settings_workspace_id", "usage_settings", ["workspace_id"])


def downgrade():
    op.drop_table("usage_settings")
    op.drop_column("llm_calls", "price_snapshot")
    op.drop_column("llm_calls", "usage_observed")
    op.drop_index("ix_llm_calls_activity_mode", "llm_calls")
    op.drop_column("llm_calls", "activity_mode")
