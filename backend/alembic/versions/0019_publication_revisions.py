"""Bind private correction drafts to an expected shared insight revision."""
import sqlalchemy as sa
from alembic import op

revision = "0019_publication_revisions"
down_revision = "0018_publication"
branch_labels = depends_on = None


def upgrade():
    op.add_column("insight_drafts", sa.Column("supersedes_id", sa.String(), nullable=True))
    op.add_column("insight_drafts", sa.Column("expected_insight_revision", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_draft_supersedes_workspace", "insight_drafts", "insights", ["workspace_id", "supersedes_id"], ["workspace_id", "id"])


def downgrade():
    if op.get_bind().execute(sa.text("select 1 from insight_drafts where supersedes_id is not null limit 1")).first():
        raise RuntimeError("Cannot discard publication revision bindings")
    op.drop_constraint("fk_draft_supersedes_workspace", "insight_drafts", type_="foreignkey")
    op.drop_column("insight_drafts", "expected_insight_revision")
    op.drop_column("insight_drafts", "supersedes_id")
