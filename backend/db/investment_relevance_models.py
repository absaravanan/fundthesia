"""Immutable economic mechanisms, fund judgments and reproducible relevance runs."""
from sqlalchemy import (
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


class EconomicRelationship(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "economic_relationship_revisions"
    id = Column(String, primary_key=True)
    record_id = Column(String, nullable=False)
    previous_id = Column(String)
    subject_id = Column(String, nullable=False)
    instrument_id = Column(String, nullable=False)
    definition = Column(JSONB, nullable=False)
    evidence_ids = Column(JSONB, nullable=False)
    valid_from = TS(nullable=False)
    valid_to = TS(nullable=True)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "subject_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "instrument_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "previous_id"], ["economic_relationship_revisions.workspace_id", "economic_relationship_revisions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"), UniqueConstraint("workspace_id", "previous_id"),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name="economic_relationship_visibility"),
        Index("ix_economic_relationship_subject", "workspace_id", "subject_id", "recorded_at"),
        Index("ix_economic_relationship_instrument", "workspace_id", "instrument_id", "recorded_at"),
    )


class FundFindingAssessment(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "fund_finding_assessments"
    id = Column(String, primary_key=True)
    record_id = Column(String, nullable=False)
    previous_id = Column(String)
    fund_id = Column(String, nullable=False)
    finding_id = Column(String, nullable=False)
    instrument_id = Column(String, nullable=False)
    relationship_id = Column(String)
    published_assumption_id = Column(String)
    comparison_id = Column(String)
    assessment = Column(JSONB, nullable=False)
    evidence_ids = Column(JSONB, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "finding_id"], ["insights.workspace_id", "insights.id"]),
        ForeignKeyConstraint(["workspace_id", "instrument_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "relationship_id"], ["economic_relationship_revisions.workspace_id", "economic_relationship_revisions.id"]),
        ForeignKeyConstraint(["workspace_id", "published_assumption_id"], ["published_investment_reviews.workspace_id", "published_investment_reviews.id"]),
        ForeignKeyConstraint(["workspace_id", "comparison_id"], ["investment_expectation_comparisons.workspace_id", "investment_expectation_comparisons.id"]),
        ForeignKeyConstraint(["workspace_id", "previous_id"], ["fund_finding_assessments.workspace_id", "fund_finding_assessments.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"), UniqueConstraint("workspace_id", "previous_id"),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name="fund_finding_assessment_visibility"),
        Index("ix_fund_finding_assessment_context", "workspace_id", "fund_id", "finding_id", "recorded_at"),
    )


class FundRelevancePolicy(WorkspaceKeyed, Base):
    __tablename__ = "fund_relevance_policy_revisions"
    id = Column(String, primary_key=True)
    previous_id = Column(String)
    fund_id = Column(String, nullable=False)
    material_weight = Column(Numeric(30, 12), nullable=False)
    significant_relative_change = Column(Numeric(30, 12), nullable=False)
    urgent_days = Column(Integer, nullable=False)
    rationale = Column(Text, nullable=False)
    authored_by = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "previous_id"], ["fund_relevance_policy_revisions.workspace_id", "fund_relevance_policy_revisions.id"]),
        UniqueConstraint("workspace_id", "authored_by", "idempotency_key"), UniqueConstraint("workspace_id", "previous_id"),
        Index("ix_fund_relevance_policy_context", "workspace_id", "fund_id", "recorded_at"),
    )


class FundFindingImpact(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "fund_finding_impacts"
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    finding_id = Column(String, nullable=False)
    snapshot_id = Column(String, nullable=False)
    policy_id = Column(String)
    knowledge_cutoff = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    result = Column(JSONB, nullable=False)
    input_hash = Column(String, nullable=False)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "finding_id"], ["insights.workspace_id", "insights.id"]),
        ForeignKeyConstraint(["workspace_id", "snapshot_id"], ["portfolio_snapshots.workspace_id", "portfolio_snapshots.id"]),
        ForeignKeyConstraint(["workspace_id", "policy_id"], ["fund_relevance_policy_revisions.workspace_id", "fund_relevance_policy_revisions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name="fund_finding_impact_visibility"),
        Index("ix_fund_finding_impacts_context", "workspace_id", "fund_id", "snapshot_id", "finding_id", "recorded_at"),
    )


@event.listens_for(WorkspaceSession, "before_flush")
def immutable_relevance(session, flush_context, instances):
    models = (EconomicRelationship, FundFindingAssessment, FundRelevancePolicy, FundFindingImpact)
    if any(isinstance(row, models) for row in session.dirty | session.deleted):
        raise WorkspaceScopeError("Economic relationships and fund relevance history are immutable")
