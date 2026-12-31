"""Keep call details and receipts private; preserve unattributed historical bytes."""
import sqlalchemy as sa

from alembic import op

revision = "0032_private_billing"
down_revision = "0031_job_payload_privacy"
branch_labels = depends_on = None

TABLES = ("llm_calls", "spend_reservations", "budget_events", "budgets")


def upgrade():
    for table in TABLES:
        op.add_column(table, sa.Column("visibility", sa.String(), nullable=False, server_default="private" if table != "budgets" else "workspace"))
        op.add_column(table, sa.Column("owner_id", sa.String(), nullable=True))
        op.create_index(f"ix_{table}_owner_id", table, ["owner_id"])
        where = " WHERE scope='run'" if table == "budgets" else ""
        op.execute(f"UPDATE {table} SET visibility='private', owner_id='__legacy_unattributed__'{where}")
        op.alter_column(table, "visibility", server_default=None)
    # A durable background-task link is stronger evidence than an agent/run ID
    # naming convention. Everything else stays quarantined, including receipts.
    op.execute("""UPDATE llm_calls c SET owner_id=t.user_id FROM background_tasks t
        WHERE t.workspace_id=c.workspace_id AND t.user_id IS NOT NULL
        AND (c.run_id=t.workflow_run_id OR c.run_id=t.id)""")
    op.execute("""UPDATE spend_reservations s SET owner_id=c.owner_id FROM llm_calls c
        WHERE c.workspace_id=s.workspace_id AND c.spend_id=s.id
        AND c.owner_id<>'__legacy_unattributed__'
        AND NOT EXISTS (SELECT 1 FROM llm_calls other WHERE other.workspace_id=s.workspace_id
            AND other.spend_id=s.id AND other.owner_id<>c.owner_id)""")


def downgrade():
    for table in TABLES:
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} WHERE visibility='private' LIMIT 1")).first():
            raise RuntimeError("Cannot discard private billing ownership while private records exist")
    for table in reversed(TABLES):
        op.drop_index(f"ix_{table}_owner_id", table_name=table)
        op.drop_column(table, "owner_id")
        op.drop_column(table, "visibility")
