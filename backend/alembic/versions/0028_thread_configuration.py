"""Persist resumable agent configuration without guessing legacy snapshots."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0028_thread_configuration"
down_revision = "0027_private_debates"
branch_labels = depends_on = None


def upgrade():
    op.add_column("agent_thread_owners", sa.Column("execution", JSONB(), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM agent_thread_owners WHERE execution IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Cannot discard recorded agent configuration while checkpoint configuration snapshots exist")
    op.drop_column("agent_thread_owners", "execution")
