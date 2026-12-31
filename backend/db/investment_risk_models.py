"""Immutable aligned return datasets and auditable use/export rights."""
from sqlalchemy import CheckConstraint, Column, ForeignKeyConstraint, Index, Integer, String, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class RiskDataset(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'investment_risk_datasets'
    id = Column(String, primary_key=True)
    dataset_id = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    fund_id = Column(String, nullable=False)
    payload = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'fund_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['investment_risk_datasets.workspace_id', 'investment_risk_datasets.id']),
        UniqueConstraint('workspace_id', 'previous_id'), UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='risk_dataset_visibility'),
        Index('ix_risk_dataset_fund', 'workspace_id', 'fund_id', 'recorded_at'),
    )


class RiskDatasetAccess(PrivateResource, WorkspaceKeyed, Base):
    __tablename__ = 'investment_risk_dataset_access'
    id = Column(String, primary_key=True)
    dataset_revision_id = Column(String, nullable=False)
    revision = Column(Integer, nullable=False)
    settings = Column(JSONB, nullable=False)
    authored_by = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'dataset_revision_id'], ['investment_risk_datasets.workspace_id', 'investment_risk_datasets.id']),
        UniqueConstraint('workspace_id', 'dataset_revision_id', 'revision'),
        UniqueConstraint('workspace_id', 'owner_id', 'idempotency_key'),
        CheckConstraint("visibility in ('private', 'workspace') and owner_id is not null", name='risk_access_visibility'),
    )


@event.listens_for(WorkspaceSession, 'before_flush')
def immutable_risk_inputs(session, flush_context, instances):
    types = (RiskDataset, RiskDatasetAccess)
    for row in session.dirty | session.deleted:
        if isinstance(row, types):
            raise WorkspaceScopeError('Risk dataset and access history are immutable')
    for row in session.new:
        if isinstance(row, types) and row.id not in session.info.get('investment_risk', set()):
            raise WorkspaceScopeError('Risk datasets require checked aligned-return services')
