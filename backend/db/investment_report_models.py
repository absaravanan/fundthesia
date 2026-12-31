"""Immutable, audience-bound meeting briefs with their complete selected inputs."""
from sqlalchemy import CheckConstraint, Column, ForeignKeyConstraint, Index, String, Text, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class InvestmentReport(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = "investment_reports"
    id = Column(String, primary_key=True)
    previous_report_id = Column(String, nullable=True)
    fund_id = Column(String, nullable=False)
    snapshot_id = Column(String, nullable=False)
    audience = Column(String, nullable=False)
    title = Column(String, nullable=False)
    period_start = TS(nullable=False)
    knowledge_cutoff = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    inputs = Column(JSONB, nullable=False)
    body = Column(Text, nullable=False)
    verification = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "snapshot_id"], ["portfolio_snapshots.workspace_id", "portfolio_snapshots.id"]),
        ForeignKeyConstraint(["workspace_id", "previous_report_id"], ["investment_reports.workspace_id", "investment_reports.id"]),
        UniqueConstraint("workspace_id", "owner_id", "idempotency_key"),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name="investment_report_visibility"),
        Index("ix_investment_reports_fund", "workspace_id", "fund_id", "recorded_at"),
        Index("ix_investment_reports_audience", "workspace_id", "audience", "recorded_at"),
    )


@event.listens_for(WorkspaceSession, "before_flush")
def immutable_investment_reports(session, flush_context, instances):
    for row in session.dirty | session.deleted:
        if isinstance(row, InvestmentReport):
            raise WorkspaceScopeError("Meeting briefs are immutable; create a revised report")
    for row in session.new:
        if isinstance(row, InvestmentReport) and row.id not in session.info.get("investment_reports", set()):
            raise WorkspaceScopeError("Meeting briefs require checked frozen inputs")
