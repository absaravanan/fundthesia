"""Frozen human review datasets; scores use the existing EvalRun runtime."""
from sqlalchemy import CheckConstraint, Column, ForeignKeyConstraint, Index, String, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.eval_models import EvalRun
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class ResearchEvaluationProtocol(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'research_evaluation_protocols'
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
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='research_protocol_visibility'),
        Index('ix_research_protocol_fund', 'workspace_id', 'fund_id', 'recorded_at'),
    )


class ResearchEvaluationCohort(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'research_evaluation_cohorts'
    id = Column(String, primary_key=True)
    protocol_id = Column(String, nullable=False)
    inputs = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'protocol_id'], ['research_evaluation_protocols.workspace_id', 'research_evaluation_protocols.id']),
        UniqueConstraint('workspace_id', 'protocol_id'),
    )


class ResearchEvaluationLabel(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'research_evaluation_labels'
    id = Column(String, primary_key=True)
    cohort_id = Column(String, nullable=False)
    subject_key = Column(String, nullable=False)
    kind = Column(String, nullable=False)  # finding | missed_development
    evaluator_id = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    payload = Column(JSONB, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'cohort_id'], ['research_evaluation_cohorts.workspace_id', 'research_evaluation_cohorts.id']),
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['research_evaluation_labels.workspace_id', 'research_evaluation_labels.id']),
        UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'),
        UniqueConstraint('workspace_id', 'previous_id'),
        Index('uq_research_label_root', 'workspace_id', 'cohort_id', 'kind', 'subject_key', unique=True, postgresql_where=previous_id.is_(None)),
        Index('ix_research_labels_cohort', 'workspace_id', 'cohort_id', 'recorded_at'),
    )


class ResearchEvaluationResult(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'research_evaluation_results'
    id = Column(String, primary_key=True)
    cohort_id = Column(String, nullable=False)
    eval_run_id = Column(String, nullable=False)
    inputs = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'cohort_id'], ['research_evaluation_cohorts.workspace_id', 'research_evaluation_cohorts.id']),
        ForeignKeyConstraint(['workspace_id', 'eval_run_id'], ['eval_runs.workspace_id', 'eval_runs.id']),
        UniqueConstraint('workspace_id', 'cohort_id'), UniqueConstraint('workspace_id', 'eval_run_id'),
    )


@event.listens_for(WorkspaceSession, 'before_flush')
def immutable_research_evaluation(session, flush_context, instances):
    models = (ResearchEvaluationProtocol, ResearchEvaluationCohort, ResearchEvaluationLabel, ResearchEvaluationResult)
    for row in session.dirty | session.deleted:
        if isinstance(row, models) or (isinstance(row, EvalRun)
                and row.suite == 'research_usefulness/v1'):
            raise WorkspaceScopeError('Research evaluation records are immutable; retain label revisions before finalization')
    for row in session.new:
        if (isinstance(row, models) or isinstance(row, EvalRun) and row.suite == 'research_usefulness/v1') and row.id not in session.info.get('research_evaluation', set()):
            raise WorkspaceScopeError('Research evaluation requires checked frozen input services')
