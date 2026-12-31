"""Typed immutable financial observations and private expectation comparisons."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "0040_investment_expectations"
down_revision = "0039_portfolio_snapshots"
branch_labels = depends_on = None


def owned():
    return [sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.id"), primary_key=True),
            sa.Column("id", sa.String(), primary_key=True)]


def private():
    return [sa.Column("visibility", sa.String(), nullable=False), sa.Column("owner_id", sa.String())]


def financial():
    return [sa.Column("entity_id", sa.String(), nullable=False), sa.Column("metric_id", sa.String(), nullable=False),
        sa.Column("value", sa.Numeric(30, 12), nullable=False), sa.Column("unit", sa.String(), nullable=False),
        sa.Column("currency", sa.String()), sa.Column("period", JSONB(), nullable=False),
        sa.Column("accounting_basis", sa.String(), nullable=False), sa.Column("consolidation_scope", sa.String(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(), nullable=False), sa.Column("request_hash", sa.String(), nullable=False)]


def references():
    return [sa.ForeignKeyConstraint(["workspace_id", "entity_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "metric_id"], ["investment_metric_definitions.workspace_id", "investment_metric_definitions.id"]),
        sa.UniqueConstraint("workspace_id", "owner_id", "idempotency_key")]


def upgrade():
    op.create_table("investment_metric_definitions", *owned(),
        sa.Column("name", sa.String(), nullable=False), sa.Column("unit", sa.String(), nullable=False),
        sa.Column("period_kind", sa.String(), nullable=False), sa.Column("favorable_direction", sa.String(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False), sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("investment_metric_observations", *owned(), *private(), *financial(),
        sa.Column("evidence_id", sa.String(), nullable=False), sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_kind", sa.String(), nullable=False), sa.Column("source_scale", sa.String(), nullable=False),
        sa.Column("supersedes_id", sa.String()), *references(),
        sa.ForeignKeyConstraint(["workspace_id", "supersedes_id"], ["investment_metric_observations.workspace_id", "investment_metric_observations.id"]),
        sa.CheckConstraint("visibility in ('workspace', 'private') and owner_id is not null", name="investment_observation_visibility"))
    op.create_table("investment_expectation_revisions", *owned(), *private(), *financial(),
        sa.Column("fund_id", sa.String(), nullable=False), sa.Column("thesis_id", sa.String()),
        sa.Column("rationale", sa.Text(), nullable=False), sa.Column("evidence_ids", JSONB(), nullable=False),
        sa.Column("previous_id", sa.String()), *references(),
        sa.ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "thesis_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "previous_id"], ["investment_expectation_revisions.workspace_id", "investment_expectation_revisions.id"]),
        sa.UniqueConstraint("workspace_id", "previous_id"),
        sa.CheckConstraint("visibility = 'private' and owner_id is not null", name="investment_expectation_visibility"))
    op.create_table("investment_expectation_comparisons", *owned(), *private(),
        sa.Column("observation_id", sa.String(), nullable=False), sa.Column("expectation_id", sa.String(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False), sa.Column("result", JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id", "observation_id"], ["investment_metric_observations.workspace_id", "investment_metric_observations.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "expectation_id"], ["investment_expectation_revisions.workspace_id", "investment_expectation_revisions.id"]),
        sa.UniqueConstraint("workspace_id", "owner_id", "observation_id", "expectation_id"),
        sa.CheckConstraint("visibility = 'private' and owner_id is not null", name="investment_comparison_visibility"))
    tables = ("investment_metric_definitions", "investment_metric_observations", "investment_expectation_revisions", "investment_expectation_comparisons")
    for table in tables:
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
        if table != "investment_metric_definitions":
            op.create_index(f"ix_{table}_owner_id", table, ["owner_id"])
    op.create_index("ix_investment_observations_metric", "investment_metric_observations", ["workspace_id", "entity_id", "metric_id", "recorded_at"])
    op.create_index("ix_investment_expectations_fund", "investment_expectation_revisions", ["workspace_id", "fund_id", "recorded_at"])
    op.execute("""CREATE FUNCTION immutable_financial_input() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Financial inputs are immutable; record a new revision'; END $$""")
    for table in tables:
        op.execute(f"CREATE TRIGGER immutable_{table} BEFORE UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION immutable_financial_input()")


def downgrade():
    for table in ("investment_expectation_comparisons", "investment_expectation_revisions", "investment_metric_observations", "investment_metric_definitions"):
        op.drop_table(table)
    op.execute("DROP FUNCTION immutable_financial_input()")
