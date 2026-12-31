"""Workspace audit chains and private working-record ownership; preserve historical hashes."""
import sqlalchemy as sa

from alembic import op

revision = "0026_audit_ownership"
down_revision = "0025_private_background"
branch_labels = depends_on = None


def upgrade():
    op.add_column("audit_log", sa.Column("workspace_id", sa.String(), nullable=False, server_default="frontier"))
    op.add_column("audit_log", sa.Column("owner_id", sa.String(), nullable=True))
    op.add_column("audit_log", sa.Column("payload_version", sa.Integer(), nullable=False, server_default="1"))
    # Private old operation arguments remain tied to their recorded user. An
    # unattributed working record is quarantined rather than declared shared.
    op.execute("""UPDATE audit_log SET owner_id = CASE
        WHEN actor LIKE 'user:%' THEN substring(actor from 6)
        WHEN actor LIKE '%@user:%' THEN substring(actor from '@user:(.*)$')
        ELSE '__legacy_unattributed__' END
        WHERE action NOT LIKE 'workspace.%' AND action NOT LIKE 'config.%' AND action NOT LIKE 'insight.%'""")
    op.create_foreign_key("fk_audit_workspace", "audit_log", "workspaces", ["workspace_id"], ["id"])
    op.create_index("ix_audit_log_workspace_id", "audit_log", ["workspace_id"])
    op.create_index("ix_audit_log_owner_id", "audit_log", ["owner_id"])
    inspector = sa.inspect(op.get_bind())
    for uq in inspector.get_unique_constraints("audit_log"):
        if uq["column_names"] == ["seq"]:
            op.drop_constraint(uq["name"], "audit_log", type_="unique")
    op.create_unique_constraint("uq_audit_workspace_seq", "audit_log", ["workspace_id", "seq"])
    op.drop_constraint("audit_log_pkey", "audit_log", type_="primary")
    op.create_primary_key("audit_log_pkey", "audit_log", ["id", "workspace_id"])
    op.alter_column("audit_log", "workspace_id", server_default=None)
    op.alter_column("audit_log", "payload_version", server_default=None)


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM audit_log WHERE workspace_id <> 'frontier' OR payload_version <> 1 LIMIT 1")).first():
        raise RuntimeError("Cannot discard workspace audit bindings after new audit entries")
    op.drop_constraint("audit_log_pkey", "audit_log", type_="primary")
    op.create_primary_key("audit_log_pkey", "audit_log", ["id"])
    op.drop_constraint("uq_audit_workspace_seq", "audit_log", type_="unique")
    op.create_unique_constraint("audit_log_seq_key", "audit_log", ["seq"])
    op.drop_index("ix_audit_log_owner_id", table_name="audit_log")
    op.drop_index("ix_audit_log_workspace_id", table_name="audit_log")
    op.drop_constraint("fk_audit_workspace", "audit_log", type_="foreignkey")
    for col in ("payload_version", "owner_id", "workspace_id"):
        op.drop_column("audit_log", col)
