"""Separate personal calculated measurements from shared workspace panels."""
import sqlalchemy as sa

from alembic import op

revision = "0034_private_measurements"
down_revision = "0033_delivery_bindings"
branch_labels = depends_on = None

KEYS = {
    "features": ("uq_feature_point", ["entity", "name", "as_of", "producer"]),
    "lab_kpis": ("uq_lab_kpi_point", ["lab", "metric", "as_of", "producer"]),
    "lab_compute_contracts": ("uq_contract_observation", ["lab", "counterparty", "insight_id"]),
    "model_benchmarks": ("uq_model_benchmark", ["model", "benchmark", "source"]),
    "experiment_cards": ("uq_experiment_insight", ["insight_id"]),
}


def upgrade():
    for table, (name, columns) in KEYS.items():
        op.add_column(table, sa.Column("analysis_key", sa.String(), nullable=False, server_default="shared"))
        if table != "features":
            op.add_column(table, sa.Column("run_id", sa.String(), nullable=True))
        if table == "model_benchmarks":
            op.add_column(table, sa.Column("insight_id", sa.String(), nullable=True))
            op.execute("""UPDATE model_benchmarks m SET insight_id=i.id FROM insights i
                WHERE i.workspace_id=m.workspace_id AND m.source='insight:'||i.id""")
        op.drop_constraint(name, table, type_="unique")
        op.create_unique_constraint(name, table, ["workspace_id", "analysis_key", *columns])
        # Existing private derivations have no sufficiently reliable numerical
        # lineage to assign them to a new run by guess. Preserve and quarantine.
        op.execute(f"""UPDATE {table} m SET analysis_key='__legacy_private__'
            WHERE EXISTS (SELECT 1 FROM workflow_runs r WHERE r.workspace_id=m.workspace_id AND r.id=m.run_id
                AND (r.trigger='agent' OR r.params->>'background_task_id' IS NOT NULL
                    OR EXISTS (SELECT 1 FROM background_tasks t WHERE t.workspace_id=r.workspace_id AND t.workflow_run_id=r.id)))""")
        if table != "features":
            op.execute(f"""UPDATE {table} m SET analysis_key='__legacy_private__' WHERE EXISTS (
                SELECT 1 FROM insights i JOIN workflow_runs r ON r.workspace_id=i.workspace_id AND r.id=i.run_id
                WHERE i.workspace_id=m.workspace_id AND i.id=m.insight_id
                AND (r.trigger='agent' OR r.params->>'background_task_id' IS NOT NULL
                    OR EXISTS (SELECT 1 FROM background_tasks t WHERE t.workspace_id=r.workspace_id AND t.workflow_run_id=r.id)))""")
        if table in ("features", "lab_kpis", "model_benchmarks"):
            op.execute(f"""UPDATE {table} m SET analysis_key='__legacy_private__' WHERE EXISTS (
                SELECT 1 FROM evidence e WHERE e.workspace_id=m.workspace_id AND e.id=m.source_ev AND e.visibility='private')""")
        op.alter_column(table, "analysis_key", server_default=None)


def downgrade():
    for table in KEYS:
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} WHERE analysis_key<>'shared' LIMIT 1")).first():
            raise RuntimeError("Cannot discard private measurement scope while personal records exist")
    for table, (name, columns) in reversed(list(KEYS.items())):
        op.drop_constraint(name, table, type_="unique")
        op.create_unique_constraint(name, table, ["workspace_id", *columns])
        if table == "model_benchmarks":
            op.drop_column(table, "insight_id")
        if table != "features":
            op.drop_column(table, "run_id")
        op.drop_column(table, "analysis_key")
