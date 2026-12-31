"""Retained market observations and separate prospective prediction datasets."""
from sqlalchemy import Column, Date, ForeignKeyConstraint, Index, String, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.eval_models import EvalRun
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class RetainedPriceObservation(WorkspaceKeyed, Base):
    __tablename__ = 'retained_price_observations'
    id = Column(String, primary_key=True)
    ticker = Column(String, nullable=False)
    date = Column(Date, nullable=False)
    previous_id = Column(String, nullable=True)
    available_at = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    payload = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['retained_price_observations.workspace_id', 'retained_price_observations.id']),
        UniqueConstraint('workspace_id', 'previous_id'),
        Index('ix_retained_prices_cutoff', 'workspace_id', 'ticker', 'date', 'recorded_at'),
        Index('uq_retained_price_root', 'workspace_id', 'ticker', 'date', unique=True, postgresql_where=previous_id.is_(None)),
    )


class ForecastEvaluationProtocol(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'forecast_evaluation_protocols'
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    settings = Column(JSONB, nullable=False)
    protocol_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'fund_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'),
        Index('ix_forecast_protocol_fund', 'workspace_id', 'fund_id', 'recorded_at'),
    )


class ForecastEvaluationCohort(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'forecast_evaluation_cohorts'
    id = Column(String, primary_key=True)
    protocol_id = Column(String, nullable=False)
    inputs = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'protocol_id'], ['forecast_evaluation_protocols.workspace_id', 'forecast_evaluation_protocols.id']),
        UniqueConstraint('workspace_id', 'protocol_id'),
    )


class ForecastEvaluationResult(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'forecast_evaluation_results'
    id = Column(String, primary_key=True)
    cohort_id = Column(String, nullable=False)
    eval_run_id = Column(String, nullable=False)
    inputs = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'cohort_id'], ['forecast_evaluation_cohorts.workspace_id', 'forecast_evaluation_cohorts.id']),
        ForeignKeyConstraint(['workspace_id', 'eval_run_id'], ['eval_runs.workspace_id', 'eval_runs.id']),
        UniqueConstraint('workspace_id', 'cohort_id'), UniqueConstraint('workspace_id', 'eval_run_id'),
    )


@event.listens_for(WorkspaceSession, 'before_flush')
def immutable_forecast_evaluation(session, flush_context, instances):
    models = (RetainedPriceObservation, ForecastEvaluationProtocol, ForecastEvaluationCohort, ForecastEvaluationResult)
    for row in session.dirty | session.deleted:
        if isinstance(row, models) or isinstance(row, EvalRun) and row.suite == 'prospective_forecast/v1':
            raise WorkspaceScopeError('Retained prices and forecast evaluation history are immutable')
    for row in session.new:
        if (isinstance(row, models) or isinstance(row, EvalRun) and row.suite == 'prospective_forecast/v1') and row.id not in session.info.get('forecast_evaluation', set()):
            raise WorkspaceScopeError('Forecast evaluation requires retained input services')
