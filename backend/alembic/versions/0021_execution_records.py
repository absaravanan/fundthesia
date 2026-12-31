"""Scope workflow, scheduler, evaluation and operational records by workspace.

All legacy rows stay in Frontier. Existing natural keys become workspace-local;
schedule references include that same workspace.
"""
import sqlalchemy as sa

from alembic import op

revision = "0021_execution_records"
down_revision = "0020_register_features"
branch_labels = depends_on = None

TABLES = (
    "workflow_runs", "step_runs", "item_stages", "alert_sends", "digest_runs", "delivery_intents",
    "gold_labels", "trials", "eval_runs", "scorecards", "compliance_tombstones", "dataset_releases",
    "schedules", "schedule_runs", "dead_letters", "job_idempotency", "platform_alerts", "repair_requests",
)
RENAMED = {"delivery_intents_key_key": "uq_delivery_intent_key", "dataset_releases_digest_key": "uq_dataset_workspace_digest"}


def _constraints():
    inspector = sa.inspect(op.get_bind())
    return {t: {"pk": inspector.get_pk_constraint(t), "unique": inspector.get_unique_constraints(t),
                "fks": inspector.get_foreign_keys(t)} for t in TABLES}


def upgrade():
    before = _constraints()
    for table in TABLES:
        if table == "schedules":
            op.execute("UPDATE schedules SET workspace_id = 'frontier' WHERE workspace_id IS NULL")
            op.alter_column(table, "workspace_id", nullable=False)
            op.drop_index("ix_schedules_slug", table_name=table)
            op.create_index("ix_schedules_slug", table, ["workspace_id", "slug"], unique=True)
        else:
            op.add_column(table, sa.Column("workspace_id", sa.String(), nullable=False, server_default="frontier"))
        op.create_foreign_key(f"fk_{table}_workspace", table, "workspaces", ["workspace_id"], ["id"])
        if table != "schedules":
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
    op.create_foreign_key("fk_schedule_run_workspace", "schedule_runs", "schedules", ["workspace_id", "schedule_id"], ["workspace_id", "schedule_id"], ondelete="CASCADE")
    for table in TABLES:
        op.alter_column(table, "workspace_id", server_default=None)


def downgrade():
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(sa.text(f'SELECT 1 FROM "{table}" WHERE workspace_id <> :legacy LIMIT 1'), {"legacy": "frontier"}).first():
            raise RuntimeError("Cannot discard register/feature workspace ownership while non-Frontier data exists")
    before = _constraints()
    op.drop_constraint("fk_schedule_run_workspace", "schedule_runs", type_="foreignkey")
    inverse = {v: k for k, v in RENAMED.items()}
    for table, state in before.items():
        pk = state["pk"]
        op.drop_constraint(pk["name"], table, type_="primary")
        op.create_primary_key(pk["name"], table, [c for c in pk["constrained_columns"] if c != "workspace_id"])
        for uq in state["unique"]:
            op.drop_constraint(uq["name"], table, type_="unique")
            op.create_unique_constraint(inverse.get(uq["name"], uq["name"]), table, [c for c in uq["column_names"] if c != "workspace_id"])
    op.create_foreign_key("schedule_runs_schedule_id_fkey", "schedule_runs", "schedules", ["schedule_id"], ["schedule_id"], ondelete="CASCADE")
    for table in reversed(TABLES):
        if table != "schedules":
            op.drop_index(f"ix_{table}_workspace_id", table_name=table)
        op.drop_constraint(f"fk_{table}_workspace", table, type_="foreignkey")
        if table == "schedules":
            op.drop_index("ix_schedules_slug", table_name=table)
            op.create_index("ix_schedules_slug", table, ["slug"], unique=True)
            op.alter_column(table, "workspace_id", nullable=True)
        else:
            op.drop_column(table, "workspace_id")
