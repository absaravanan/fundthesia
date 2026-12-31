"""Scope LLM calls, budgets, response caches and audience delivery settings.

All legacy rows stay in Frontier. Existing natural keys become workspace-local;
private cache rows with unknown legacy provenance remain quarantined.
"""
import sqlalchemy as sa

from alembic import op

revision = "0022_llm_ownership"
down_revision = "0021_execution_records"
branch_labels = depends_on = None

TABLES = ("llm_calls", "llm_cache", "budgets", "budget_events", "llm_held_calls", "llm_batches", "block_cache", "spend_reservations", "audiences")
PRIVATE = ("llm_cache", "llm_held_calls", "llm_batches", "block_cache")
RENAMED = {}


def _constraints():
    inspector = sa.inspect(op.get_bind())
    return {t: {"pk": inspector.get_pk_constraint(t), "unique": inspector.get_unique_constraints(t),
                "fks": inspector.get_foreign_keys(t)} for t in TABLES}


def upgrade():
    before = _constraints()
    for table in TABLES:
        op.add_column(table, sa.Column("workspace_id", sa.String(), nullable=False, server_default="frontier"))
        op.create_foreign_key(f"fk_{table}_workspace", table, "workspaces", ["workspace_id"], ["id"])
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
    for table in PRIVATE:
        op.add_column(table, sa.Column("visibility", sa.String(), nullable=False, server_default="private"))
        op.add_column(table, sa.Column("owner_id", sa.String(), nullable=True))
        # Cached prose/prompts have no reliable historical owner binding. Preserve
        # bytes but refuse implicit reuse or exposure in anyone's workspace.
        op.execute(sa.text(f"UPDATE {table} SET owner_id = '__legacy_unattributed__'"))
        op.alter_column(table, "visibility", server_default=None)
        op.create_index(f"ix_{table}_owner_id", table, ["owner_id"])
    for table in TABLES:
        op.alter_column(table, "workspace_id", server_default=None)


def downgrade():
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(sa.text(f'SELECT 1 FROM "{table}" WHERE workspace_id <> :legacy LIMIT 1'), {"legacy": "frontier"}).first():
            raise RuntimeError("Cannot discard register/feature workspace ownership while non-Frontier data exists")
    before = _constraints()
    inverse = {v: k for k, v in RENAMED.items()}
    for table, state in before.items():
        pk = state["pk"]
        op.drop_constraint(pk["name"], table, type_="primary")
        op.create_primary_key(pk["name"], table, [c for c in pk["constrained_columns"] if c != "workspace_id"])
        for uq in state["unique"]:
            op.drop_constraint(uq["name"], table, type_="unique")
            op.create_unique_constraint(inverse.get(uq["name"], uq["name"]), table, [c for c in uq["column_names"] if c != "workspace_id"])
    for table in PRIVATE:
        if bind.execute(sa.text(f"SELECT 1 FROM {table} WHERE owner_id IS DISTINCT FROM '__legacy_unattributed__' LIMIT 1")).first():
            raise RuntimeError("Cannot discard private cache ownership after new calls")
        op.drop_index(f"ix_{table}_owner_id", table_name=table)
        op.drop_column(table, "owner_id")
        op.drop_column(table, "visibility")
    for table in reversed(TABLES):
        op.drop_index(f"ix_{table}_workspace_id", table_name=table)
        op.drop_constraint(f"fk_{table}_workspace", table, type_="foreignkey")
        op.drop_column(table, "workspace_id")
