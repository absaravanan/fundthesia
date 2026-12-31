"""signals: lab_kpis, lab_compute_contracts, model_benchmarks, read_cursors, experiment_cards

Revision ID: 0006
Revises: 0002
Create Date: 2026-11-14
"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.create_table(
        "lab_kpis",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("lab", sa.String(), nullable=False),
        sa.Column("metric", sa.String(), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(), nullable=True),
        sa.Column("basis", sa.String(), nullable=False),
        sa.Column("as_of", TS, nullable=False),
        sa.Column("available_at", TS, nullable=False),
        sa.Column("source_ev", sa.String(), nullable=True),
        sa.Column("insight_id", sa.String(), nullable=True),
        sa.Column("producer", sa.String(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("lab", "metric", "as_of", "producer", name="uq_lab_kpi_point"),
    )
    op.create_index("idx_lab_kpis_lookup", "lab_kpis", ["lab", "metric", "available_at"])
    op.create_table(
        "lab_compute_contracts",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("lab", sa.String(), nullable=False),
        sa.Column("counterparty", sa.String(), nullable=False),
        sa.Column("capacity_mw", sa.Float(), nullable=True),
        sa.Column("usd", sa.Float(), nullable=True),
        sa.Column("usd_per_mw", sa.Float(), nullable=True),
        sa.Column("term_years", sa.Float(), nullable=True),
        sa.Column("prepaid_share", sa.Float(), nullable=True),
        sa.Column("site", sa.String(), nullable=True),
        sa.Column("power_status", sa.String(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("basis", sa.String(), nullable=False),
        sa.Column("insight_id", sa.String(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("available_at", TS, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("lab", "counterparty", "insight_id", name="uq_contract_observation"),
    )
    op.create_index("ix_lab_compute_contracts_lab", "lab_compute_contracts", ["lab"])
    op.create_index("ix_lab_compute_contracts_counterparty", "lab_compute_contracts", ["counterparty"])
    op.create_table(
        "model_benchmarks",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("lab", sa.String(), nullable=True),
        sa.Column("benchmark", sa.String(), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("usd_in", sa.Float(), nullable=True),
        sa.Column("usd_out", sa.Float(), nullable=True),
        sa.Column("usd_per_mtok", sa.Float(), nullable=True),
        sa.Column("licence", sa.String(), nullable=True),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("source_ev", sa.String(), nullable=True),
        sa.Column("available_at", TS, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("model", "benchmark", "source", name="uq_model_benchmark"),
    )
    op.create_index("idx_model_benchmarks_lookup", "model_benchmarks", ["model", "benchmark", "available_at"])
    op.create_table(
        "read_cursors",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("scope", sa.String(), nullable=False),
        sa.Column("read_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("user_id", "scope"),
    )
    op.create_table(
        "experiment_cards",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("insight_id", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("hypothesis", sa.Text(), nullable=False),
        sa.Column("eval_suite", sa.String(), nullable=False),
        sa.Column("dataset", sa.String(), nullable=True),
        sa.Column("expected_cost_usd", sa.Float(), nullable=True),
        sa.Column("success_threshold", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("time_box_days", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("owner", sa.String(), nullable=True),
        sa.Column("evidence_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("decided_at", TS, nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("insight_id"),
    )


def downgrade() -> None:
    op.drop_table("experiment_cards")
    op.drop_table("read_cursors")
    op.drop_index("idx_model_benchmarks_lookup", table_name="model_benchmarks")
    op.drop_table("model_benchmarks")
    op.drop_index("ix_lab_compute_contracts_counterparty", table_name="lab_compute_contracts")
    op.drop_index("ix_lab_compute_contracts_lab", table_name="lab_compute_contracts")
    op.drop_table("lab_compute_contracts")
    op.drop_index("idx_lab_kpis_lookup", table_name="lab_kpis")
    op.drop_table("lab_kpis")
