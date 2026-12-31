"""Make readonly restrictions and audience grants workspace-specific."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0015_member_grants"
down_revision = "0014_private_threads"
branch_labels = depends_on = None


def upgrade():
    op.add_column("workspace_members", sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("workspace_members", sa.Column("audiences", postgresql.JSONB(), nullable=True))
    op.get_bind().execute(sa.text("""update workspace_members m set audiences = u.audiences, read_only = u.read_only
        from users u where m.user_id = u.user_id and m.workspace_id = 'frontier'"""))
    op.alter_column("workspace_members", "read_only", server_default=None)


def downgrade():
    op.drop_column("workspace_members", "audiences")
    op.drop_column("workspace_members", "read_only")
