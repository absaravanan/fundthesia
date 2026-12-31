"""Private investment revisions, explicitly shared submissions, and immutable reviews."""
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class RevisionFields:
    record_id = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    fund_id = Column(String, nullable=False)
    rationale = Column(Text, nullable=False)
    evidence_ids = Column(JSONB, nullable=False, default=list)
    review_due_at = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)


class ThesisAssumption(RevisionFields, PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_thesis_assumptions"
    id = Column(String, primary_key=True)
    thesis_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    statement = Column(Text, nullable=False)
    importance = Column(String, nullable=False)
    invalidation = Column(Text, nullable=False)
    expectation_id = Column(String, nullable=True)
    conviction = Column(String, nullable=True)
    event_expectation = Column(JSONB(none_as_null=True), nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "thesis_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "expectation_id"], ["investment_expectation_revisions.workspace_id", "investment_expectation_revisions.id"]),
        ForeignKeyConstraint(["workspace_id", "previous_id"], ["investment_thesis_assumptions.workspace_id", "investment_thesis_assumptions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        UniqueConstraint("workspace_id", "previous_id"),
        CheckConstraint("visibility = 'private' and owner_id is not null", name="investment_assumption_private"),
        CheckConstraint("importance in ('critical', 'high', 'medium', 'low')", name="investment_assumption_importance"),
        CheckConstraint("event_expectation IS NULL OR (expectation_id IS NULL AND jsonb_typeof(event_expectation) = 'object' AND event_expectation->>'entity_id' IS NOT NULL AND event_expectation->>'event_key' IS NOT NULL AND event_expectation->>'expected_status' IS NOT NULL AND event_expectation->>'expected_status' IN ('announced', 'occurred', 'delayed', 'cancelled') AND event_expectation->>'not_after' IS NOT NULL)", name='investment_assumption_event'),
        Index("ix_investment_assumptions_context", "workspace_id", "thesis_id", "fund_id", "recorded_at"),
    )


class InvestmentDecision(RevisionFields, PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_decision_revisions"
    id = Column(String, primary_key=True)
    title = Column(String, nullable=False)
    snapshot_id = Column(String, nullable=False)
    instrument_id = Column(String, nullable=True)
    thesis_id = Column(String, nullable=True)
    action = Column(String, nullable=False)
    proposed_weight = Column(Numeric(30, 12), nullable=True)
    alternatives = Column(JSONB, nullable=False)
    risks = Column(JSONB, nullable=False)
    expected_outcome = Column(Text, nullable=False)
    authored_by_agent = Column(String, nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "snapshot_id"], ["portfolio_snapshots.workspace_id", "portfolio_snapshots.id"]),
        ForeignKeyConstraint(["workspace_id", "instrument_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "thesis_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "previous_id"], ["investment_decision_revisions.workspace_id", "investment_decision_revisions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        UniqueConstraint("workspace_id", "previous_id"),
        CheckConstraint("visibility = 'private' and owner_id is not null", name="investment_decision_private"),
        Index("ix_investment_decisions_context", "workspace_id", "fund_id", "recorded_at"),
    )


class InvestmentReviewerGrant(WorkspaceKeyed, Base):
    __tablename__ = "investment_reviewer_grants"
    id = Column(String, primary_key=True)
    user_id = Column(String, nullable=False)
    membership_id = Column(String, nullable=False)
    version = Column(Integer, nullable=False)
    enabled = Column(Boolean, nullable=False)
    granted_by = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", "version"),
        Index("ix_investment_reviewer_grants_user", "workspace_id", "user_id", "recorded_at"),
    )


class InvestmentSubmission(PrivateResource, WorkspaceKeyed, Base):
    """Only this frozen, consented selection is readable by the recipient."""
    __tablename__ = "investment_review_submissions"
    __participant_shared__ = True
    id = Column(String, primary_key=True)
    recipient_id = Column(String, nullable=False)
    fund_id = Column(String, nullable=False)
    assumption_id = Column(String, nullable=True)
    decision_id = Column(String, nullable=True)
    target = Column(String, nullable=False)
    payload = Column(JSONB, nullable=False)
    evidence_snapshot = Column(JSONB, nullable=False)
    preview_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "assumption_id"], ["investment_thesis_assumptions.workspace_id", "investment_thesis_assumptions.id"]),
        ForeignKeyConstraint(["workspace_id", "decision_id"], ["investment_decision_revisions.workspace_id", "investment_decision_revisions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        CheckConstraint("visibility = 'private' and owner_id is not null and owner_id <> recipient_id", name="investment_submission_participants"),
        UniqueConstraint("workspace_id", "owner_id", "preview_hash", name="uq_investment_submission_selection"),
        CheckConstraint("(assumption_id is null) <> (decision_id is null)", name="investment_submission_subject"),
        CheckConstraint("target in ('reviewer', 'workspace')", name="investment_submission_target"),
        Index("ix_investment_submissions_recipient", "workspace_id", "recipient_id", "recorded_at"),
    )


class InvestmentReviewEvent(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_review_events"
    __participant_shared__ = True
    id = Column(String, primary_key=True)
    recipient_id = Column(String, nullable=False)
    submission_id = Column(String, nullable=False)
    action = Column(String, nullable=False)
    rationale = Column(Text, nullable=False)
    outcome = Column(JSONB, nullable=True)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "submission_id"], ["investment_review_submissions.workspace_id", "investment_review_submissions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        CheckConstraint("visibility = 'private' and owner_id is not null and owner_id <> recipient_id", name="investment_review_event_participants"),
        CheckConstraint("action in ('approve', 'return', 'withdraw', 'outcome_review')", name="investment_review_event_action"),
        Index("ix_investment_review_events_submission", "workspace_id", "submission_id", "recorded_at"),
    )


class PublishedInvestmentReview(WorkspaceKeyed, Base):
    __tablename__ = "published_investment_reviews"
    id = Column(String, primary_key=True)
    submission_id = Column(String, nullable=False)
    fund_id = Column(String, nullable=False)
    record_id = Column(String, nullable=False)
    kind = Column(String, nullable=False)
    payload = Column(JSONB, nullable=False)
    evidence_snapshot = Column(JSONB, nullable=False)
    authored_by = Column(String, nullable=False)
    approved_by = Column(String, nullable=False)
    published_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "submission_id"], ["investment_review_submissions.workspace_id", "investment_review_submissions.id"]),
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        UniqueConstraint("workspace_id", "submission_id"),
        CheckConstraint("kind in ('assumption', 'decision')", name="published_investment_kind"),
        Index("ix_published_investment_reviews_fund", "workspace_id", "fund_id", "published_at"),
    )


IMMUTABLE = (ThesisAssumption, InvestmentDecision, InvestmentReviewerGrant, InvestmentSubmission,
             InvestmentReviewEvent, PublishedInvestmentReview)


@event.listens_for(WorkspaceSession, "before_flush")
def investment_review_invariants(session, flush_context, instances):
    for row in session.dirty | session.deleted:
        if isinstance(row, IMMUTABLE):
            raise WorkspaceScopeError("Investment revisions and reviews are immutable; append a new revision or event")
    guarded = {InvestmentSubmission: "investment_submissions", InvestmentReviewEvent: "investment_review_events",
               PublishedInvestmentReview: "investment_publications", InvestmentReviewerGrant: "investment_reviewer_grants"}
    for row in session.new:
        for model, key in guarded.items():
            if isinstance(row, model) and row.id not in session.info.get(key, set()):
                raise WorkspaceScopeError("Investment sharing and review writes require the checked service transition")
