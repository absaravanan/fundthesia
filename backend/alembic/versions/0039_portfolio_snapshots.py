"""Reconciled holdings imports and immutable accepted snapshots."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "0039_portfolio_snapshots"
down_revision = "0038_usage_cost"
branch_labels = depends_on = None


def owned():
    return [sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.id"), primary_key=True),
            sa.Column("id", sa.String(), primary_key=True)]


def upgrade():
    op.create_table("portfolio_imports", *owned(),
        sa.Column("fund_id", sa.String(), nullable=False),
        sa.Column("source_name", sa.String(), nullable=False),
        sa.Column("filename", sa.String(), nullable=False),
        sa.Column("file_key", sa.String(), nullable=False),
        sa.Column("checksum", sa.String(), nullable=False),
        sa.Column("request_hash", sa.String(), nullable=False),
        sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scope", sa.String(), nullable=False),
        sa.Column("base_currency", sa.String(), nullable=False),
        sa.Column("nav", sa.Numeric(30, 12)),
        sa.Column("exposure_basis", sa.String(), nullable=False),
        sa.Column("mapping", JSONB(), nullable=False),
        sa.Column("validation", JSONB(), nullable=False),
        sa.Column("sample", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("baseline_snapshot_id", sa.String()),
        sa.ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.UniqueConstraint("workspace_id", "idempotency_key"),
        sa.CheckConstraint("status in ('staged', 'accepted')", name="portfolio_import_status"),
        sa.CheckConstraint("scope in ('complete_snapshot', 'partial_disclosure')", name="portfolio_import_scope"))
    op.create_index("ix_portfolio_imports_workspace_id", "portfolio_imports", ["workspace_id"])
    op.create_index("ix_portfolio_imports_fund", "portfolio_imports", ["workspace_id", "fund_id", "recorded_at"])
    op.create_table("portfolio_snapshots", *owned(),
        sa.Column("fund_id", sa.String(), nullable=False),
        sa.Column("import_id", sa.String(), nullable=False),
        sa.Column("source_name", sa.String(), nullable=False),
        sa.Column("scope", sa.String(), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("base_currency", sa.String(), nullable=False),
        sa.Column("nav", sa.Numeric(30, 12)),
        sa.Column("exposure_basis", sa.String(), nullable=False),
        sa.Column("sample", sa.Boolean(), nullable=False),
        sa.Column("accepted_by", sa.String(), nullable=False),
        sa.Column("input_hash", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "import_id"], ["portfolio_imports.workspace_id", "portfolio_imports.id"]),
        sa.UniqueConstraint("workspace_id", "import_id"))
    op.create_index("ix_portfolio_snapshots_workspace_id", "portfolio_snapshots", ["workspace_id"])
    op.create_index("ix_portfolio_snapshots_fund_time", "portfolio_snapshots", ["workspace_id", "fund_id", "effective_at", "recorded_at"])
    op.create_foreign_key("fk_portfolio_import_baseline", "portfolio_imports", "portfolio_snapshots",
        ["workspace_id", "baseline_snapshot_id"], ["workspace_id", "id"])
    op.create_table("portfolio_positions", *owned(),
        sa.Column("snapshot_id", sa.String(), nullable=False),
        sa.Column("instrument_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("ticker", sa.String()),
        sa.Column("asset_class", sa.String(), nullable=False),
        sa.Column("currency", sa.String(), nullable=False),
        sa.Column("quantity", sa.Numeric(30, 12)),
        sa.Column("market_value", sa.Numeric(30, 12)),
        sa.Column("weight", sa.Numeric(30, 12), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id", "snapshot_id"], ["portfolio_snapshots.workspace_id", "portfolio_snapshots.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "instrument_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.UniqueConstraint("workspace_id", "snapshot_id", "instrument_id"))
    op.create_index("ix_portfolio_positions_workspace_id", "portfolio_positions", ["workspace_id"])
    op.create_index("ix_portfolio_positions_snapshot", "portfolio_positions", ["workspace_id", "snapshot_id"])
    op.execute("""CREATE FUNCTION immutable_portfolio_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Accepted portfolio inputs are immutable; accept a corrected snapshot'; END $$""")
    for table in ("portfolio_snapshots", "portfolio_positions"):
        op.execute(f"CREATE TRIGGER immutable_{table} BEFORE UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION immutable_portfolio_snapshot()")
    op.execute("""CREATE FUNCTION immutable_portfolio_import() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'UPDATE' AND OLD.status = 'staged' AND NEW.status = 'accepted'
             AND (to_jsonb(OLD) - 'status') = (to_jsonb(NEW) - 'status') THEN RETURN NEW; END IF;
          RAISE EXCEPTION 'Import content is immutable; stage a corrected file';
        END $$""")
    op.execute("CREATE TRIGGER immutable_portfolio_imports BEFORE UPDATE OR DELETE ON portfolio_imports "
               "FOR EACH ROW EXECUTE FUNCTION immutable_portfolio_import()")


def downgrade():
    op.drop_constraint("fk_portfolio_import_baseline", "portfolio_imports", type_="foreignkey")
    op.drop_table("portfolio_positions")
    op.drop_table("portfolio_snapshots")
    op.drop_table("portfolio_imports")
    op.execute("DROP FUNCTION immutable_portfolio_snapshot()")
    op.execute("DROP FUNCTION immutable_portfolio_import()")
