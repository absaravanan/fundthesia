"""Bind persisted graph checkpoints to their original workspace and user."""
import sqlalchemy as sa
from alembic import op

revision = "0014_private_threads"
down_revision = "0013_workspaces"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()
    op.create_table("agent_thread_owners",
        sa.Column("thread_id", sa.String(), primary_key=True),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False))
    op.create_index("ix_agent_thread_owners_workspace_id", "agent_thread_owners", ["workspace_id"])
    op.create_index("ix_agent_thread_owners_user_id", "agent_thread_owners", ["user_id"])
    bind.execute(sa.text("insert into agent_thread_owners select id, workspace_id, user_id, created_at from conversations"))
    bind.execute(sa.text("""insert into agent_thread_owners
        select thread_id, 'frontier', user_id, updated_at from thread_activity
        where user_id is not null on conflict (thread_id) do nothing"""))


def downgrade():
    op.drop_table("agent_thread_owners")
