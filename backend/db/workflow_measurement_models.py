"""Agreed workflow-value studies and immutable human measurement revisions."""
from sqlalchemy import CheckConstraint, Column, ForeignKeyConstraint, Index, String, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.eval_models import EvalRun
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class WorkflowMeasurementProtocol(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'workflow_measurement_protocols'
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    evaluator_id = Column(String, nullable=False)
    settings = Column(JSONB, nullable=False)
    protocol_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'fund_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='workflow_measurement_protocol_visibility'),
    )


class WorkflowMeasurementAgreement(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'workflow_measurement_agreements'
    id = Column(String, primary_key=True)
    protocol_id = Column(String, nullable=False)
    evaluator_id = Column(String, nullable=False)
    statement = Column(String, nullable=False)
    content_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'protocol_id'], ['workflow_measurement_protocols.workspace_id', 'workflow_measurement_protocols.id']),
        UniqueConstraint('workspace_id', 'protocol_id'),
    )


class WorkflowMeasurementObservation(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'workflow_measurement_observations'
    id = Column(String, primary_key=True)
    protocol_id = Column(String, nullable=False)
    subject_key = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    evaluator_id = Column(String, nullable=False)
    payload = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'protocol_id'], ['workflow_measurement_protocols.workspace_id', 'workflow_measurement_protocols.id']),
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['workflow_measurement_observations.workspace_id', 'workflow_measurement_observations.id']),
        UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'), UniqueConstraint('workspace_id', 'previous_id'),
        Index('uq_workflow_measurement_root', 'workspace_id', 'protocol_id', 'subject_key', unique=True, postgresql_where=previous_id.is_(None)),
    )


class WorkflowMeasurementResult(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'workflow_measurement_results'
    id = Column(String, primary_key=True)
    protocol_id = Column(String, nullable=False)
    eval_run_id = Column(String, nullable=False)
    inputs = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'protocol_id'], ['workflow_measurement_protocols.workspace_id', 'workflow_measurement_protocols.id']),
        ForeignKeyConstraint(['workspace_id', 'eval_run_id'], ['eval_runs.workspace_id', 'eval_runs.id']),
        UniqueConstraint('workspace_id', 'protocol_id'), UniqueConstraint('workspace_id', 'eval_run_id'),
    )


@event.listens_for(WorkspaceSession, 'before_flush')
def immutable_workflow_measurement(session, flush_context, instances):
    models = (WorkflowMeasurementProtocol, WorkflowMeasurementAgreement, WorkflowMeasurementObservation, WorkflowMeasurementResult)
    def guarded(row):
        return isinstance(row, models) or isinstance(row, EvalRun) and row.suite == 'workflow_value/v1'
    for row in session.dirty | session.deleted:
        if guarded(row):
            raise WorkspaceScopeError('Workflow measurement records are immutable; record a correction before finalization')
    for row in session.new:
        if guarded(row) and row.id not in session.info.get('workflow_measurement', set()):
            raise WorkspaceScopeError('Workflow measurements require checked human services')
