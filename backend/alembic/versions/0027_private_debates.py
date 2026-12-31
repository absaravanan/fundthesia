"""Keep personal deep-dive arguments out of shared insight views."""
import sqlalchemy as sa

from alembic import op

revision = "0027_private_debates"
down_revision = "0026_audit_ownership"
branch_labels = depends_on = None


def upgrade():
    op.add_column("debates", sa.Column("visibility", sa.String(), nullable=False, server_default="workspace"))
    op.add_column("debates", sa.Column("owner_id", sa.String(), nullable=True))
    op.create_index("ix_debates_owner_id", "debates", ["owner_id"])
    # Preserve unknown historical personal research without declaring it shared.
    op.execute("UPDATE debates SET visibility='private', owner_id='__legacy_unattributed__' WHERE trigger='deep_dive'")
    op.execute("""WITH candidates AS (
        SELECT d.id, d.workspace_id, COALESCE(
        t.user_id,
        CASE WHEN r.triggered_by LIKE 'user:%' THEN substring(r.triggered_by from 6)
             WHEN r.triggered_by LIKE '%@user:%' THEN substring(r.triggered_by from '@user:(.*)$') END,
        '__legacy_unattributed__') AS owner_id
        FROM debates d JOIN products p ON d.workspace_id=p.workspace_id AND p.sections->'debate'->>'debate_id'=d.id
        JOIN workflow_runs r ON r.id=p.run_id AND r.workspace_id=p.workspace_id
        LEFT JOIN background_tasks t ON t.id=r.params->>'background_task_id' AND t.workspace_id=r.workspace_id
        WHERE d.trigger='deep_dive' OR r.trigger='agent' OR r.params->>'background_task_id' IS NOT NULL
        ), owners AS (
            SELECT id, workspace_id, CASE WHEN count(DISTINCT owner_id)=1 THEN min(owner_id)
                ELSE '__legacy_unattributed__' END AS owner_id FROM candidates GROUP BY id,workspace_id
        ) UPDATE debates d SET visibility='private', owner_id=o.owner_id FROM owners o
          WHERE d.id=o.id AND d.workspace_id=o.workspace_id""")
    op.alter_column("debates", "visibility", server_default=None)


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM debates WHERE visibility='private' LIMIT 1")).first():
        raise RuntimeError("Cannot discard private debate ownership while personal research exists")
    op.drop_index("ix_debates_owner_id", table_name="debates")
    op.drop_column("debates", "owner_id")
    op.drop_column("debates", "visibility")
