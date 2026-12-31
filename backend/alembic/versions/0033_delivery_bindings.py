"""Bind external delivery to published revisions, actors and encrypted destinations."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0033_delivery_bindings"
down_revision = "0032_private_billing"
branch_labels = depends_on = None


def upgrade():
    op.add_column("audiences", sa.Column("delivery", JSONB(), nullable=False, server_default="{}"))
    op.add_column("delivery_intents", sa.Column("insight_id", sa.String(), nullable=True))
    op.add_column("delivery_intents", sa.Column("revision", sa.Integer(), nullable=True))
    op.add_column("delivery_intents", sa.Column("execution", JSONB(), nullable=True))
    # Unknown old payloads remain intact, but must not leave the workspace
    # without an author/revision binding reconstructed by explicit review.
    op.execute("""UPDATE delivery_intents SET status='cancelled',
        error='legacy delivery requires review and enqueue with an actor/revision binding'
        WHERE status IN ('pending','running','uncertain')""")


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM delivery_intents WHERE execution IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Cannot discard delivery authorization bindings after new delivery")
    if op.get_bind().execute(sa.text("SELECT 1 FROM audiences WHERE delivery<>'{}'::jsonb LIMIT 1")).first():
        raise RuntimeError("Cannot discard encrypted workspace delivery settings")
    for column in ("execution", "revision", "insight_id"):
        op.drop_column("delivery_intents", column)
    op.drop_column("audiences", "delivery")
