"""Append-only valuation model revisions and their frozen deterministic runs."""
from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKeyConstraint, Index, String, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class ValuationModelRevision(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'investment_valuation_model_revisions'
    id = Column(String, primary_key=True)
    model_id = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    fund_id = Column(String, nullable=False)
    instrument_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    definition = Column(JSONB, nullable=False)
    assumptions = Column(JSONB, nullable=False)
    sources = Column(JSONB, nullable=False)
    sample_inputs = Column(Boolean, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'fund_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        ForeignKeyConstraint(['workspace_id', 'instrument_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['investment_valuation_model_revisions.workspace_id', 'investment_valuation_model_revisions.id']),
        UniqueConstraint('workspace_id', 'previous_id'),
        UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='valuation_model_visibility'),
        Index('ix_valuation_models_context', 'workspace_id', 'fund_id', 'instrument_id', 'recorded_at'),
    )


class ValuationRun(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'investment_valuation_runs'
    id = Column(String, primary_key=True)
    model_revision_id = Column(String, nullable=False)
    inputs = Column(JSONB, nullable=False)
    result = Column(JSONB, nullable=False)
    input_hash = Column(String, nullable=False)
    content_hash = Column(String, nullable=False)
    knowledge_cutoff = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'model_revision_id'], ['investment_valuation_model_revisions.workspace_id', 'investment_valuation_model_revisions.id']),
        UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='valuation_run_visibility'),
        Index('ix_valuation_runs_model', 'workspace_id', 'model_revision_id', 'recorded_at'),
    )


@event.listens_for(WorkspaceSession, 'before_flush')
def immutable_valuations(session, flush_context, instances):
    for row in session.dirty | session.deleted:
        if isinstance(row, (ValuationModelRevision, ValuationRun)):
            raise WorkspaceScopeError('Valuations are immutable; save a new revision or run')
    for row in session.new:
        if isinstance(row, (ValuationModelRevision, ValuationRun)) and row.id not in session.info.get('investment_valuations', set()):
            raise WorkspaceScopeError('Valuations require the checked investment service')
