"""Immutable typed observations and owner-private investment expectations."""
from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKeyConstraint,
    Index,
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


class MetricDefinition(WorkspaceKeyed, Base):
    __tablename__ = "investment_metric_definitions"
    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    unit = Column(String, nullable=False)
    period_kind = Column(String, nullable=False)
    favorable_direction = Column(String, nullable=False)
    created_by = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)


class FinancialDimensions:
    entity_id = Column(String, nullable=False)
    metric_id = Column(String, nullable=False)
    value = Column(Numeric(30, 12), nullable=False)
    unit = Column(String, nullable=False)
    currency = Column(String, nullable=True)
    period = Column(JSONB, nullable=False)
    accounting_basis = Column(String, nullable=False)
    consolidation_scope = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)


class MetricObservation(FinancialDimensions, PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_metric_observations"
    id = Column(String, primary_key=True)
    evidence_id = Column(String, nullable=False)
    available_at = TS(nullable=False)
    source_kind = Column(String, nullable=False)
    source_scale = Column(String, nullable=False)
    supersedes_id = Column(String, nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "entity_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "metric_id"], ["investment_metric_definitions.workspace_id", "investment_metric_definitions.id"]),
        ForeignKeyConstraint(["workspace_id", "supersedes_id"], ["investment_metric_observations.workspace_id", "investment_metric_observations.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        CheckConstraint("visibility in ('workspace', 'private') and owner_id is not null", name="investment_observation_visibility"),
        Index("ix_investment_observations_metric", "workspace_id", "entity_id", "metric_id", "recorded_at"),
    )


class ExpectationRevision(FinancialDimensions, PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_expectation_revisions"
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    thesis_id = Column(String, nullable=True)
    rationale = Column(Text, nullable=False)
    evidence_ids = Column(JSONB, nullable=False, default=list)
    previous_id = Column(String, nullable=True)
    expected_range = Column(JSONB(none_as_null=True), nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "entity_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "thesis_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "metric_id"], ["investment_metric_definitions.workspace_id", "investment_metric_definitions.id"]),
        ForeignKeyConstraint(["workspace_id", "previous_id"], ["investment_expectation_revisions.workspace_id", "investment_expectation_revisions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        UniqueConstraint("workspace_id", "previous_id"),
        CheckConstraint("visibility = 'private' and owner_id is not null", name="investment_expectation_visibility"),
        CheckConstraint("expected_range IS NULL OR (jsonb_typeof(expected_range) = 'object' AND jsonb_typeof(expected_range->'lower') = 'string' AND jsonb_typeof(expected_range->'upper') = 'string' AND expected_range->>'lower' IS NOT NULL AND expected_range->>'upper' IS NOT NULL AND abs((expected_range->>'lower')::numeric) < 1000000000000000000 AND abs((expected_range->>'upper')::numeric) < 1000000000000000000 AND round((expected_range->>'lower')::numeric, 12) = (expected_range->>'lower')::numeric AND round((expected_range->>'upper')::numeric, 12) = (expected_range->>'upper')::numeric AND (expected_range->>'lower')::numeric <= value AND value <= (expected_range->>'upper')::numeric)", name="investment_expectation_range"),
        Index("ix_investment_expectations_fund", "workspace_id", "fund_id", "recorded_at"),
    )


class ExpectationComparison(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_expectation_comparisons"
    id = Column(String, primary_key=True)
    observation_id = Column(String, nullable=False)
    expectation_id = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    conversion_hash = Column(String(64), nullable=False, default="", server_default="")
    result = Column(JSONB, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "observation_id"], ["investment_metric_observations.workspace_id", "investment_metric_observations.id"]),
        ForeignKeyConstraint(["workspace_id", "expectation_id"], ["investment_expectation_revisions.workspace_id", "investment_expectation_revisions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "observation_id", "expectation_id", "conversion_hash", name="uq_investment_comparison_fx"),
        CheckConstraint("(conversion_hash = '' AND (result->'fx_conversion' IS NULL OR jsonb_typeof(result->'fx_conversion') = 'null')) OR (conversion_hash ~ '^[0-9a-f]{64}$' AND COALESCE(jsonb_typeof(result->'fx_conversion') = 'object', false))", name="investment_comparison_fx_shape"),
        CheckConstraint("visibility = 'private' and owner_id is not null", name="investment_comparison_visibility"),
    )


@event.listens_for(WorkspaceSession, "before_flush")
def immutable_financial_inputs(session, flush_context, instances):
    for row in session.dirty | session.deleted:
        if isinstance(row, (MetricDefinition, MetricObservation, ExpectationRevision, ExpectationComparison)):
            raise WorkspaceScopeError("Financial inputs are immutable; record a new revision")
