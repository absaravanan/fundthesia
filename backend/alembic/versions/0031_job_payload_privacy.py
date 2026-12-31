"""Preserve job payloads/results without sharing personal working material."""
import sqlalchemy as sa

from alembic import op

revision = "0031_job_payload_privacy"
down_revision = "0030_story_workflow"
branch_labels = depends_on = None


def upgrade():
    for table in ("dead_letters", "job_idempotency"):
        op.add_column(table, sa.Column("visibility", sa.String(), nullable=False, server_default="private"))
        op.add_column(table, sa.Column("owner_id", sa.String(), nullable=True))
        op.create_index(f"ix_{table}_owner_id", table, ["owner_id"])
        op.execute(f"UPDATE {table} SET owner_id='__legacy_unattributed__'")
        op.alter_column(table, "visibility", server_default=None)
    # Recover only an explicit, matching private-task owner. Unknown old results
    # remain intact but are not declared workspace-shared by a migration guess.
    op.execute("""UPDATE dead_letters d SET owner_id=t.user_id
        FROM background_tasks t WHERE t.workspace_id=d.workspace_id AND t.user_id IS NOT NULL
        AND d.payload->'kwargs'->>'task_id'=t.id""")


def downgrade():
    for table in ("dead_letters", "job_idempotency"):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} WHERE visibility='private' LIMIT 1")).first():
            raise RuntimeError("Cannot discard private queued payload ownership while private records exist")
    for table in ("job_idempotency", "dead_letters"):
        op.drop_index(f"ix_{table}_owner_id", table_name=table)
        op.drop_column(table, "owner_id")
        op.drop_column(table, "visibility")
