"""Append-only fund mandates, scenario revisions and frozen scenario runs."""
from sqlalchemy import CheckConstraint, Column, ForeignKeyConstraint, Index, String, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class FundMandateRevision(WorkspaceKeyed, Base):
    __tablename__ = 'investment_fund_mandate_revisions'
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    rules = Column(JSONB, nullable=False)
    authored_by = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'fund_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['investment_fund_mandate_revisions.workspace_id', 'investment_fund_mandate_revisions.id']),
        UniqueConstraint('workspace_id', 'previous_id'),
        UniqueConstraint('workspace_id', 'authored_by', 'idempotency_key'),
        Index('ix_fund_mandates_time', 'workspace_id', 'fund_id', 'recorded_at'),
    )


class PortfolioScenarioRevision(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'investment_portfolio_scenario_revisions'
    id = Column(String, primary_key=True)
    scenario_id = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    fund_id = Column(String, nullable=False)
    snapshot_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    definition = Column(JSONB, nullable=False)
    baseline_change = Column(JSONB, nullable=True)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'fund_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        ForeignKeyConstraint(['workspace_id', 'snapshot_id'], ['portfolio_snapshots.workspace_id', 'portfolio_snapshots.id']),
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['investment_portfolio_scenario_revisions.workspace_id', 'investment_portfolio_scenario_revisions.id']),
        UniqueConstraint('workspace_id', 'previous_id'),
        UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='scenario_visibility'),
        Index('ix_scenario_revisions_context', 'workspace_id', 'fund_id', 'recorded_at'),
    )


class PortfolioScenarioRun(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'investment_portfolio_scenario_runs'
    id = Column(String, primary_key=True)
    scenario_revision_id = Column(String, nullable=False)
    inputs = Column(JSONB, nullable=False)
    result = Column(JSONB, nullable=False)
    input_hash = Column(String, nullable=False)
    content_hash = Column(String, nullable=False)
    knowledge_cutoff = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'scenario_revision_id'], ['investment_portfolio_scenario_revisions.workspace_id', 'investment_portfolio_scenario_revisions.id']),
        UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='scenario_run_visibility'),
        Index('ix_scenario_runs_revision', 'workspace_id', 'scenario_revision_id', 'recorded_at'),
    )


@event.listens_for(WorkspaceSession, 'before_flush')
def immutable_scenarios(session, flush_context, instances):
    for row in session.dirty | session.deleted:
        if isinstance(row, (FundMandateRevision, PortfolioScenarioRevision, PortfolioScenarioRun)):
            raise WorkspaceScopeError('Scenario and mandate history is immutable')
    for row in session.new:
        if isinstance(row, (FundMandateRevision, PortfolioScenarioRevision, PortfolioScenarioRun)) and row.id not in session.info.get('investment_scenarios', set()):
            raise WorkspaceScopeError('Scenarios and mandates require checked investment inputs')
