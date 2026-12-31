"""Immutable benchmark/provider settings, staged file lineage and accepted performance."""
from sqlalchemy import Column, ForeignKeyConstraint, Index, String, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class FundBenchmarkRevision(WorkspaceKeyed, Base):
    __tablename__ = 'investment_fund_benchmark_revisions'
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    settings = Column(JSONB, nullable=False)
    authored_by = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'fund_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['investment_fund_benchmark_revisions.workspace_id', 'investment_fund_benchmark_revisions.id']),
        UniqueConstraint('workspace_id', 'previous_id'), UniqueConstraint('workspace_id', 'authored_by', 'idempotency_key'),
        Index('ix_fund_benchmarks_time', 'workspace_id', 'fund_id', 'recorded_at'),
        Index('uq_fund_benchmark_root', 'workspace_id', 'fund_id', unique=True, postgresql_where=previous_id.is_(None)),
    )


class PerformanceProviderRevision(WorkspaceKeyed, Base):
    __tablename__ = 'investment_performance_provider_revisions'
    id = Column(String, primary_key=True)
    provider_code = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    settings = Column(JSONB, nullable=False)
    authored_by = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['investment_performance_provider_revisions.workspace_id', 'investment_performance_provider_revisions.id']),
        UniqueConstraint('workspace_id', 'previous_id'), UniqueConstraint('workspace_id', 'authored_by', 'idempotency_key'),
        Index('ix_performance_provider_time', 'workspace_id', 'provider_code', 'recorded_at'),
        Index('uq_performance_provider_root', 'workspace_id', 'provider_code', unique=True, postgresql_where=previous_id.is_(None)),
    )


class PerformanceImport(WorkspaceKeyed, Base):
    __tablename__ = 'investment_performance_imports'
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    provider_revision_id = Column(String, nullable=False)
    benchmark_revision_id = Column(String, nullable=False)
    previous_record_id = Column(String, nullable=True)
    source_record_key = Column(String, nullable=False)
    title = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    file_key = Column(String, nullable=False)
    checksum = Column(String, nullable=False)
    metadata_ = Column('metadata', JSONB, nullable=False)
    validation = Column(JSONB, nullable=False)
    authored_by = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    idempotency_key = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'fund_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        ForeignKeyConstraint(['workspace_id', 'provider_revision_id'], ['investment_performance_provider_revisions.workspace_id', 'investment_performance_provider_revisions.id']),
        ForeignKeyConstraint(['workspace_id', 'benchmark_revision_id'], ['investment_fund_benchmark_revisions.workspace_id', 'investment_fund_benchmark_revisions.id']),
        ForeignKeyConstraint(['workspace_id', 'previous_record_id'], ['investment_performance_records.workspace_id', 'investment_performance_records.id'], use_alter=True, name='fk_performance_import_previous'),
        UniqueConstraint('workspace_id', 'authored_by', 'idempotency_key'),
        Index('ix_performance_import_fund', 'workspace_id', 'fund_id', 'recorded_at'),
    )


class PerformanceRecord(WorkspaceKeyed, Base):
    __tablename__ = 'investment_performance_records'
    id = Column(String, primary_key=True)
    import_id = Column(String, nullable=False)
    fund_id = Column(String, nullable=False)
    provider_code = Column(String, nullable=False)
    source_record_key = Column(String, nullable=False)
    previous_id = Column(String, nullable=True)
    inputs = Column(JSONB, nullable=False)
    content_hash = Column(String, nullable=False)
    accepted_by = Column(String, nullable=False)
    recorded_at = TS(nullable=False, default=now)
    __table_args__ = (
        ForeignKeyConstraint(['workspace_id', 'import_id'], ['investment_performance_imports.workspace_id', 'investment_performance_imports.id']),
        ForeignKeyConstraint(['workspace_id', 'fund_id'], ['kg_nodes.workspace_id', 'kg_nodes.id']),
        ForeignKeyConstraint(['workspace_id', 'previous_id'], ['investment_performance_records.workspace_id', 'investment_performance_records.id']),
        UniqueConstraint('workspace_id', 'import_id'), UniqueConstraint('workspace_id', 'previous_id'),
        Index('ix_performance_records_fund', 'workspace_id', 'fund_id', 'recorded_at'),
        Index('uq_performance_record_root', 'workspace_id', 'fund_id', 'provider_code', 'source_record_key', unique=True, postgresql_where=previous_id.is_(None)),
    )


@event.listens_for(WorkspaceSession, 'before_flush')
def immutable_performance(session, flush_context, instances):
    types = (FundBenchmarkRevision, PerformanceProviderRevision, PerformanceImport, PerformanceRecord)
    for row in session.dirty | session.deleted:
        if isinstance(row, types):
            raise WorkspaceScopeError('Performance inputs and configuration are immutable; create a revision')
    for row in session.new:
        if isinstance(row, types) and row.id not in session.info.get('investment_performance', set()):
            raise WorkspaceScopeError('Performance records require checked staged input services')
