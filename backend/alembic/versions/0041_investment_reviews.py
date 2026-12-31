"""Private thesis assumptions and decisions with explicit independent review."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "0041_investment_reviews"
down_revision = "0040_investment_expectations"
branch_labels = depends_on = None


def owned():
    return [sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.id"), primary_key=True),
            sa.Column("id", sa.String(), primary_key=True)]


def private():
    return [sa.Column("visibility", sa.String(), nullable=False), sa.Column("owner_id", sa.String())]


def revision_fields():
    return [sa.Column("record_id", sa.String(), nullable=False), sa.Column("previous_id", sa.String()),
        sa.Column("fund_id", sa.String(), nullable=False), sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("evidence_ids", JSONB(), nullable=False), sa.Column("review_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False), sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("request_hash", sa.String(), nullable=False)]


def revision_constraints(table):
    return [sa.ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "previous_id"], [f"{table}.workspace_id", f"{table}.id"]),
        sa.UniqueConstraint("workspace_id", "owner_id", "idempotency_key"), sa.UniqueConstraint("workspace_id", "previous_id")]


def upgrade():
    op.create_table("investment_thesis_assumptions", *owned(), *private(), *revision_fields(),
        sa.Column("thesis_id", sa.String(), nullable=False), sa.Column("title", sa.String(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False), sa.Column("importance", sa.String(), nullable=False),
        sa.Column("invalidation", sa.Text(), nullable=False), sa.Column("expectation_id", sa.String()), sa.Column("conviction", sa.String()),
        *revision_constraints("investment_thesis_assumptions"),
        sa.ForeignKeyConstraint(["workspace_id", "thesis_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "expectation_id"], ["investment_expectation_revisions.workspace_id", "investment_expectation_revisions.id"]),
        sa.CheckConstraint("visibility = 'private' and owner_id is not null", name="investment_assumption_private"),
        sa.CheckConstraint("importance in ('critical', 'high', 'medium', 'low')", name="investment_assumption_importance"))
    op.create_table("investment_decision_revisions", *owned(), *private(), *revision_fields(),
        sa.Column("title", sa.String(), nullable=False), sa.Column("snapshot_id", sa.String(), nullable=False),
        sa.Column("instrument_id", sa.String()), sa.Column("thesis_id", sa.String()), sa.Column("action", sa.String(), nullable=False),
        sa.Column("proposed_weight", sa.Numeric(30, 12)), sa.Column("alternatives", JSONB(), nullable=False),
        sa.Column("risks", JSONB(), nullable=False), sa.Column("expected_outcome", sa.Text(), nullable=False),
        *revision_constraints("investment_decision_revisions"),
        sa.ForeignKeyConstraint(["workspace_id", "snapshot_id"], ["portfolio_snapshots.workspace_id", "portfolio_snapshots.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "instrument_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "thesis_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.CheckConstraint("visibility = 'private' and owner_id is not null", name="investment_decision_private"))
    op.create_table("investment_reviewer_grants", *owned(),
        sa.Column("user_id", sa.String(), nullable=False), sa.Column("membership_id", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False), sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("granted_by", sa.String(), nullable=False), sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "user_id", "version"))
    op.create_table("investment_review_submissions", *owned(), *private(),
        sa.Column("recipient_id", sa.String(), nullable=False), sa.Column("fund_id", sa.String(), nullable=False),
        sa.Column("assumption_id", sa.String()), sa.Column("decision_id", sa.String()), sa.Column("target", sa.String(), nullable=False),
        sa.Column("payload", JSONB(), nullable=False), sa.Column("evidence_snapshot", JSONB(), nullable=False),
        sa.Column("preview_hash", sa.String(), nullable=False), sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(), nullable=False), sa.Column("request_hash", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "assumption_id"], ["investment_thesis_assumptions.workspace_id", "investment_thesis_assumptions.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "decision_id"], ["investment_decision_revisions.workspace_id", "investment_decision_revisions.id"]),
        sa.UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        sa.CheckConstraint("visibility = 'private' and owner_id is not null and owner_id <> recipient_id", name="investment_submission_participants"),
        sa.CheckConstraint("(assumption_id is null) <> (decision_id is null)", name="investment_submission_subject"),
        sa.CheckConstraint("target in ('reviewer', 'workspace')", name="investment_submission_target"))
    op.create_table("investment_review_events", *owned(), *private(),
        sa.Column("recipient_id", sa.String(), nullable=False), sa.Column("submission_id", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False), sa.Column("rationale", sa.Text(), nullable=False), sa.Column("outcome", JSONB()),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False), sa.Column("idempotency_key", sa.String(), nullable=False),
        sa.Column("request_hash", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id", "submission_id"], ["investment_review_submissions.workspace_id", "investment_review_submissions.id"]),
        sa.UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        sa.CheckConstraint("visibility = 'private' and owner_id is not null and owner_id <> recipient_id", name="investment_review_event_participants"),
        sa.CheckConstraint("action in ('approve', 'return', 'withdraw', 'outcome_review')", name="investment_review_event_action"))
    op.create_table("published_investment_reviews", *owned(),
        sa.Column("submission_id", sa.String(), nullable=False), sa.Column("fund_id", sa.String(), nullable=False),
        sa.Column("record_id", sa.String(), nullable=False), sa.Column("kind", sa.String(), nullable=False),
        sa.Column("payload", JSONB(), nullable=False), sa.Column("evidence_snapshot", JSONB(), nullable=False),
        sa.Column("authored_by", sa.String(), nullable=False), sa.Column("approved_by", sa.String(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id", "submission_id"], ["investment_review_submissions.workspace_id", "investment_review_submissions.id"]),
        sa.ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        sa.UniqueConstraint("workspace_id", "submission_id"),
        sa.CheckConstraint("kind in ('assumption', 'decision')", name="published_investment_kind"))
    private_tables = ("investment_thesis_assumptions", "investment_decision_revisions", "investment_review_submissions", "investment_review_events")
    tables = (*private_tables, "investment_reviewer_grants", "published_investment_reviews")
    for table in tables:
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
        if table in private_tables:
            op.create_index(f"ix_{table}_owner_id", table, ["owner_id"])
    indexes = [
        ("ix_investment_assumptions_context", "investment_thesis_assumptions", ["workspace_id", "thesis_id", "fund_id", "recorded_at"]),
        ("ix_investment_decisions_context", "investment_decision_revisions", ["workspace_id", "fund_id", "recorded_at"]),
        ("ix_investment_reviewer_grants_user", "investment_reviewer_grants", ["workspace_id", "user_id", "recorded_at"]),
        ("ix_investment_submissions_recipient", "investment_review_submissions", ["workspace_id", "recipient_id", "recorded_at"]),
        ("ix_investment_review_events_submission", "investment_review_events", ["workspace_id", "submission_id", "recorded_at"]),
        ("ix_published_investment_reviews_fund", "published_investment_reviews", ["workspace_id", "fund_id", "published_at"]),
    ]
    for name, table, columns in indexes:
        op.create_index(name, table, columns)
    op.execute("""CREATE FUNCTION immutable_investment_review() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Investment revisions and reviews are immutable; append a new revision or event'; END $$""")
    for table in tables:
        op.execute(f"CREATE TRIGGER immutable_{table} BEFORE UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION immutable_investment_review()")


def downgrade():
    for table in ("published_investment_reviews", "investment_review_events", "investment_review_submissions",
                  "investment_reviewer_grants", "investment_decision_revisions", "investment_thesis_assumptions"):
        op.drop_table(table)
    op.execute("DROP FUNCTION immutable_investment_review()")
