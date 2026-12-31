"""Immutable financial observation checks; human review uses the existing queue."""
from sqlalchemy import CheckConstraint, Column, ForeignKeyConstraint, Index, String, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class AssumptionObservationCheck(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_assumption_observation_checks"
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    published_assumption_id = Column(String, nullable=False)
    review_item_id = Column(String, nullable=True)
    result = Column(JSONB, nullable=False)
    input_hash = Column(String, nullable=False)
    knowledge_cutoff = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "published_assumption_id"], ["published_investment_reviews.workspace_id", "published_investment_reviews.id"]),
        ForeignKeyConstraint(["workspace_id", "review_item_id"], ["investment_research_review_items.workspace_id", "investment_research_review_items.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name="assumption_observation_check_visibility"),
        Index("ix_assumption_observation_check_context", "workspace_id", "fund_id", "published_assumption_id", "recorded_at"),
        Index("ix_assumption_observation_check_inputs", "workspace_id", "published_assumption_id", "input_hash"),
    )


@event.listens_for(WorkspaceSession, "before_flush")
def immutable_assumption_checks(session, flush_context, instances):
    for row in session.dirty | session.deleted:
        if isinstance(row, AssumptionObservationCheck):
            raise WorkspaceScopeError("Assumption observation checks are immutable")
    for row in session.new:
        if isinstance(row, AssumptionObservationCheck) and row.id not in session.info.get("assumption_observation_checks", set()):
            raise WorkspaceScopeError("Observation checks require the checked investment service")
