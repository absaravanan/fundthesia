"""Point-in-time structured monitors, source events, and accountable review items."""
from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class MonitorDefinition(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_monitor_definitions"
    id = Column(String, primary_key=True)
    record_id = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    fund_id = Column(String, nullable=False)
    assignee_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    condition = Column(JSONB, nullable=False)
    initial_state = Column(String, nullable=False)
    due_at = TS(nullable=True)
    max_source_age_days = Column(Integer, nullable=False)
    cadence_minutes = Column(Integer, nullable=False)
    priority = Column(String, nullable=False)
    follow_up_days = Column(Integer, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "previous_id"], ["investment_monitor_definitions.workspace_id", "investment_monitor_definitions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"), UniqueConstraint("workspace_id", "previous_id"),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name="investment_monitor_visibility"),
        CheckConstraint("initial_state in ('active', 'paused')", name="investment_monitor_initial_state"),
        Index("ix_investment_monitor_fund", "workspace_id", "fund_id", "recorded_at"),
    )


class MonitorLifecycleEvent(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_monitor_lifecycle"
    id = Column(String, primary_key=True)
    monitor_id = Column(String, nullable=False)
    action = Column(String, nullable=False)
    rationale = Column(Text, nullable=False)
    actor_id = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "monitor_id"], ["investment_monitor_definitions.workspace_id", "investment_monitor_definitions.id"]),
        UniqueConstraint("workspace_id", "actor_id", "idempotency_key"),
        Index("ix_investment_monitor_lifecycle_parent", "workspace_id", "monitor_id", "recorded_at"),
    )


class MonitorEvaluation(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_monitor_evaluations"
    id = Column(String, primary_key=True)
    monitor_id = Column(String, nullable=False)
    knowledge_cutoff = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    status = Column(String, nullable=False)
    result = Column(JSONB, nullable=False)
    input_hash = Column(String, nullable=False)
    rearm_epoch = Column(String, nullable=True)
    idempotency_key = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "monitor_id"], ["investment_monitor_definitions.workspace_id", "investment_monitor_definitions.id"]),
        UniqueConstraint("workspace_id", "monitor_id", "idempotency_key"),
        CheckConstraint("status in ('met', 'not_met', 'unknown', 'error')", name="investment_monitor_evaluation_status"),
        Index("ix_investment_monitor_evaluations_parent", "workspace_id", "monitor_id", "recorded_at"),
    )


class MonitorOccurrence(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_monitor_occurrences"
    id = Column(String, primary_key=True)
    monitor_id = Column(String, nullable=False)
    evaluation_id = Column(String, nullable=False)
    crossing_key = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "monitor_id"], ["investment_monitor_definitions.workspace_id", "investment_monitor_definitions.id"]),
        ForeignKeyConstraint(["workspace_id", "evaluation_id"], ["investment_monitor_evaluations.workspace_id", "investment_monitor_evaluations.id"]),
        UniqueConstraint("workspace_id", "monitor_id", "crossing_key"),
        Index("ix_investment_monitor_occurrences_parent", "workspace_id", "monitor_id", "recorded_at"),
    )


class MonitorOccurrenceReview(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_monitor_occurrence_reviews"
    id = Column(String, primary_key=True)
    occurrence_id = Column(String, nullable=False)
    action = Column(String, nullable=False)
    rationale = Column(Text, nullable=False)
    actor_id = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "occurrence_id"], ["investment_monitor_occurrences.workspace_id", "investment_monitor_occurrences.id"]),
        UniqueConstraint("workspace_id", "actor_id", "idempotency_key"),
        CheckConstraint("action in ('confirm', 'dismiss')", name="investment_occurrence_review_action"),
        Index("ix_investment_occurrence_reviews_parent", "workspace_id", "occurrence_id", "recorded_at"),
    )


class EventObservation(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_event_observations"
    id = Column(String, primary_key=True)
    entity_id = Column(String, nullable=False)
    event_key = Column(String, nullable=False)
    event_status = Column(String, nullable=False)
    effective_at = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    evidence_id = Column(String, nullable=False)
    supersedes_id = Column(String, nullable=True)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "entity_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "supersedes_id"], ["investment_event_observations.workspace_id", "investment_event_observations.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name="investment_event_observation_visibility"),
        Index("ix_investment_event_observations_entity", "workspace_id", "entity_id", "event_key", "recorded_at"),
    )


class ResearchReviewItem(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_research_review_items"
    legacy_follow_up = Column(JSONB, nullable=True)
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    assignee_id = Column(String, nullable=False)
    due_at = TS(nullable=False)
    priority = Column(String, nullable=False)
    source_kind = Column(String, nullable=False)
    finding_id = Column(String, nullable=True)
    published_review_id = Column(String, nullable=True)
    occurrence_id = Column(String, nullable=True)
    monitor_id = Column(String, nullable=True)
    evidence_ids = Column(JSONB, nullable=False, default=list)
    generation_key = Column(String, nullable=True)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "finding_id"], ["insights.workspace_id", "insights.id"]),
        ForeignKeyConstraint(["workspace_id", "published_review_id"], ["published_investment_reviews.workspace_id", "published_investment_reviews.id"]),
        ForeignKeyConstraint(["workspace_id", "occurrence_id"], ["investment_monitor_occurrences.workspace_id", "investment_monitor_occurrences.id"]),
        ForeignKeyConstraint(["workspace_id", "monitor_id"], ["investment_monitor_definitions.workspace_id", "investment_monitor_definitions.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        UniqueConstraint("workspace_id", "generation_key"),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name="investment_review_item_visibility"),
        Index("ix_investment_review_items_fund", "workspace_id", "fund_id", "recorded_at"),
        Index("ix_investment_review_items_assignee", "workspace_id", "assignee_id", "due_at"),
        Index("ix_investment_review_legacy_source", "workspace_id", text("(legacy_follow_up['source'::text] ->> 'id'::text)"), "recorded_at"),
    )


class ResearchReviewItemEvent(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_research_review_events"
    id = Column(String, primary_key=True)
    item_id = Column(String, nullable=False)
    action = Column(String, nullable=False)
    rationale = Column(Text, nullable=False)
    values = Column(JSONB, nullable=False)
    actor_id = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "item_id"], ["investment_research_review_items.workspace_id", "investment_research_review_items.id"]),
        UniqueConstraint("workspace_id", "actor_id", "idempotency_key"),
        Index("ix_investment_review_item_events_parent", "workspace_id", "item_id", "recorded_at"),
    )


class InvestmentEvent(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_domain_events"
    id = Column(String, primary_key=True)
    topic = Column(String, nullable=False)
    source_id = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    processed_at = TS(nullable=True)
    __table_args__ = (UniqueConstraint("workspace_id", "topic", "source_id"),)


class InvestmentEventReceipt(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'investment_event_receipts'
    id = Column(String, primary_key=True)
    event_id = Column(String, nullable=False)
    monitor_id = Column(String, nullable=False)
    consumer_version = Column(String, nullable=False)
    processed_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'event_id'], ['investment_domain_events.workspace_id', 'investment_domain_events.id']),
        ForeignKeyConstraint(['workspace_id', 'monitor_id'], ['investment_monitor_definitions.workspace_id', 'investment_monitor_definitions.id']),
        UniqueConstraint('workspace_id', 'event_id', 'monitor_id', 'consumer_version'),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='investment_event_receipt_visibility'),
    )


IMMUTABLE = (InvestmentEventReceipt, MonitorDefinition, MonitorLifecycleEvent, MonitorEvaluation, MonitorOccurrence,
             MonitorOccurrenceReview, EventObservation, ResearchReviewItem, ResearchReviewItemEvent)


@event.listens_for(WorkspaceSession, "before_flush")
def investment_monitor_invariants(session, flush_context, instances):
    from sqlalchemy import inspect
    for row in session.dirty | session.deleted:
        if isinstance(row, IMMUTABLE):
            raise WorkspaceScopeError("Monitor and review history is immutable; append a revision or event")
        if isinstance(row, InvestmentEvent):
            changed = {attribute.key for attribute in inspect(row).attrs if attribute.history.has_changes()}
            if row in session.deleted or changed - {"processed_at"}:
                raise WorkspaceScopeError("Investment event content is immutable")
    for row in session.new:
        if isinstance(row, InvestmentEventReceipt) and row.id not in session.info.get("investment_event_receipts", set()):
            raise WorkspaceScopeError("Event receipts require the checked monitor consumer")
        if isinstance(row, ResearchReviewItem) and row.id not in session.info.get("investment_review_items", set()):
            raise WorkspaceScopeError("Review assignment requires the checked service transition")
