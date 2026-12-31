"""Private insight drafts, selected review snapshots and shared attribution."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0018_publication"
down_revision = "0017_source_insights"
branch_labels = depends_on = None


def upgrade():
    op.create_unique_constraint("uq_insight_workspace_id", "insights", ["workspace_id", "id"])
    op.create_table("insight_drafts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("visibility", sa.String(), nullable=False),
        sa.Column("owner_id", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("claim", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("insight_type", sa.String(), nullable=False),
        sa.Column("entities", postgresql.JSONB(), nullable=False),
        sa.Column("evidence_ids", postgresql.JSONB(), nullable=False),
        sa.Column("origin_conversation_id", sa.String(), nullable=True),
        sa.Column("origin_message_id", sa.String(), nullable=True),
        sa.Column("verification", postgresql.JSONB(), nullable=True),
        sa.Column("evidence_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("verified_payload_hash", sa.String(), nullable=True),
        sa.Column("config_revision", sa.Integer(), nullable=True),
        sa.Column("published_insight_id", sa.String(), nullable=True),
        sa.Column("publication_key", sa.String(), nullable=True),
        sa.Column("allow_evidence_sharing", sa.Boolean(), nullable=False),
        sa.Column("reviewed_by", sa.String(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.CheckConstraint("visibility = 'private' and owner_id is not null", name="ck_insight_draft_private"),
        sa.CheckConstraint("status in ('draft', 'submitted', 'published')", name="ck_insight_draft_status"),
        sa.UniqueConstraint("workspace_id", "owner_id", "publication_key", name="uq_insight_draft_publication_key"),
        sa.ForeignKeyConstraint(["workspace_id", "published_insight_id"], ["insights.workspace_id", "insights.id"], name="fk_draft_published_workspace"))
    op.create_index("ix_insight_drafts_workspace_id", "insight_drafts", ["workspace_id"])
    op.create_index("ix_insight_drafts_owner_id", "insight_drafts", ["owner_id"])
    op.create_table("insight_publishers",
        sa.Column("insight_id", sa.String(), primary_key=True),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("reviewed_by", sa.String(), nullable=True),
        sa.Column("origin_type", sa.String(), nullable=False),
        sa.Column("config_revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id", "insight_id"], ["insights.workspace_id", "insights.id"], name="fk_publisher_insight_workspace"))
    op.create_index("ix_insight_publishers_workspace_id", "insight_publishers", ["workspace_id"])


def downgrade():
    if op.get_bind().execute(sa.text("select 1 from insight_drafts limit 1")).first():
        raise RuntimeError("Cannot discard private publication history during downgrade")
    op.drop_table("insight_publishers")
    op.drop_table("insight_drafts")
    op.drop_constraint("uq_insight_workspace_id", "insights", type_="unique")
