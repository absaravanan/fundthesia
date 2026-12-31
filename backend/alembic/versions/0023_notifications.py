"""Scope notification feeds and per-user receipts.

All legacy rows stay in Frontier. Existing natural keys become workspace-local;
foreign references between register rows include that same workspace.
"""
import sqlalchemy as sa

from alembic import op

revision = "0023_notifications"
down_revision = "0022_llm_ownership"
branch_labels = depends_on = None

TABLES = ("notifications", "notification_receipts")
RENAMED = {"notifications_dedupe_key_key": "uq_notification_workspace_dedupe"}


def _constraints():
    inspector = sa.inspect(op.get_bind())
    return {t: {"pk": inspector.get_pk_constraint(t), "unique": inspector.get_unique_constraints(t),
                "fks": inspector.get_foreign_keys(t)} for t in TABLES}


def upgrade():
    before = _constraints()
    for table in TABLES:
        if table == "notifications":
            op.execute("UPDATE notifications SET workspace_id = 'frontier' WHERE workspace_id IS NULL")
            op.alter_column(table, "workspace_id", nullable=False)
        else:
            op.add_column(table, sa.Column("workspace_id", sa.String(), nullable=False, server_default="frontier"))
        op.create_foreign_key(f"fk_{table}_workspace", table, "workspaces", ["workspace_id"], ["id"])
        if table != "notifications":
            op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
    # Drop referencing constraints before changing their parent primary key.
    for table, state in before.items():
        for fk in state["fks"]:
            if fk["referred_table"] in TABLES:
                op.drop_constraint(fk["name"], table, type_="foreignkey")
    for table, state in before.items():
        pk = state["pk"]
        op.drop_constraint(pk["name"], table, type_="primary")
        op.create_primary_key(pk["name"], table, [*pk["constrained_columns"], "workspace_id"])
        for uq in state["unique"]:
            op.drop_constraint(uq["name"], table, type_="unique")
            op.create_unique_constraint(RENAMED.get(uq["name"], uq["name"]), table, ["workspace_id", *uq["column_names"]])
    op.create_foreign_key("fk_receipt_notification_workspace", "notification_receipts", "notifications", ["workspace_id", "notification_id"], ["workspace_id", "notification_id"], ondelete="CASCADE")
    for table in TABLES:
        op.alter_column(table, "workspace_id", server_default=None)


def downgrade():
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(sa.text(f'SELECT 1 FROM "{table}" WHERE workspace_id <> :legacy LIMIT 1'), {"legacy": "frontier"}).first():
            raise RuntimeError("Cannot discard register/feature workspace ownership while non-Frontier data exists")
    before = _constraints()
    op.drop_constraint("fk_receipt_notification_workspace", "notification_receipts", type_="foreignkey")
    inverse = {v: k for k, v in RENAMED.items()}
    for table, state in before.items():
        pk = state["pk"]
        op.drop_constraint(pk["name"], table, type_="primary")
        op.create_primary_key(pk["name"], table, [c for c in pk["constrained_columns"] if c != "workspace_id"])
        for uq in state["unique"]:
            op.drop_constraint(uq["name"], table, type_="unique")
            op.create_unique_constraint(inverse.get(uq["name"], uq["name"]), table, [c for c in uq["column_names"] if c != "workspace_id"])
    op.create_foreign_key("notification_receipts_notification_id_fkey", "notification_receipts", "notifications", ["notification_id"], ["notification_id"], ondelete="CASCADE")
    for table in reversed(TABLES):
        if table != "notifications":
            op.drop_index(f"ix_{table}_workspace_id", table_name=table)
        op.drop_constraint(f"fk_{table}_workspace", table, type_="foreignkey")
        if table != "notifications":
            op.drop_column(table, "workspace_id")
        else:
            op.alter_column(table, "workspace_id", nullable=True)
