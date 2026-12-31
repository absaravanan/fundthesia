"""Enforce private chat parent relationships and workspace-local approval tokens."""
import sqlalchemy as sa

from alembic import op

revision = "0024_chat_approvals"
down_revision = "0023_notifications"
branch_labels = depends_on = None

CHILDREN = {
    "chat_messages": ("conversation_id", "conversations", "fk_message_conversation_workspace"),
    "chat_turns": ("conversation_id", "conversations", "fk_turn_conversation_workspace"),
    "chat_events": ("turn_id", "chat_turns", "fk_event_turn_workspace"),
}


def upgrade():
    inspector = sa.inspect(op.get_bind())
    for table, (column, parent, _) in CHILDREN.items():
        for fk in inspector.get_foreign_keys(table):
            if fk["referred_table"] == parent:
                op.drop_constraint(fk["name"], table, type_="foreignkey")
        op.add_column(table, sa.Column("workspace_id", sa.String(), nullable=False, server_default="frontier"))
        op.execute(sa.text(f"UPDATE {table} c SET workspace_id = p.workspace_id FROM {parent} p WHERE c.{column} = p.id"))
        op.create_foreign_key(f"fk_{table}_workspace", table, "workspaces", ["workspace_id"], ["id"])
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
    op.create_unique_constraint("uq_conversation_workspace_id", "conversations", ["workspace_id", "id"])
    op.create_unique_constraint("uq_chat_turn_workspace_id", "chat_turns", ["workspace_id", "id"])
    op.drop_constraint("uq_chat_request", "chat_turns", type_="unique")
    op.create_unique_constraint("uq_chat_request", "chat_turns", ["workspace_id", "conversation_id", "request_id"])
    for table, (column, parent, name) in CHILDREN.items():
        op.create_foreign_key(name, table, parent, ["workspace_id", column], ["workspace_id", "id"], ondelete="CASCADE")
        op.alter_column(table, "workspace_id", server_default=None)
    op.add_column("operation_approvals", sa.Column("workspace_id", sa.String(), nullable=False, server_default="frontier"))
    op.create_foreign_key("fk_operation_approvals_workspace", "operation_approvals", "workspaces", ["workspace_id"], ["id"])
    op.create_index("ix_operation_approvals_workspace_id", "operation_approvals", ["workspace_id"])
    op.drop_constraint("operation_approvals_pkey", "operation_approvals", type_="primary")
    op.create_primary_key("operation_approvals_pkey", "operation_approvals", ["id", "workspace_id"])
    op.alter_column("operation_approvals", "workspace_id", server_default=None)


def downgrade():
    for table in (*CHILDREN, "conversations", "operation_approvals"):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} WHERE workspace_id <> 'frontier' LIMIT 1")).first():
            raise RuntimeError("Cannot discard private chat/approval workspace ownership after other workspaces contain data")
    for table, (_, _, name) in CHILDREN.items():
        op.drop_constraint(name, table, type_="foreignkey")
    op.drop_constraint("uq_chat_request", "chat_turns", type_="unique")
    op.create_unique_constraint("uq_chat_request", "chat_turns", ["conversation_id", "request_id"])
    op.drop_constraint("uq_chat_turn_workspace_id", "chat_turns", type_="unique")
    op.drop_constraint("uq_conversation_workspace_id", "conversations", type_="unique")
    for table, (column, parent, _) in reversed(list(CHILDREN.items())):
        op.create_foreign_key(f"{table}_{column}_fkey", table, parent, [column], ["id"], ondelete="CASCADE")
        op.drop_index(f"ix_{table}_workspace_id", table_name=table)
        op.drop_constraint(f"fk_{table}_workspace", table, type_="foreignkey")
        op.drop_column(table, "workspace_id")
    op.drop_constraint("operation_approvals_pkey", "operation_approvals", type_="primary")
    op.create_primary_key("operation_approvals_pkey", "operation_approvals", ["id"])
    op.drop_index("ix_operation_approvals_workspace_id", table_name="operation_approvals")
    op.drop_constraint("fk_operation_approvals_workspace", "operation_approvals", type_="foreignkey")
    op.drop_column("operation_approvals", "workspace_id")
