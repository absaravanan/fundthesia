"""Workspace-scoped accepted portfolio inputs. Accepted snapshots are append-only."""
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    event,
)
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import WorkspaceKeyed, WorkspaceScopeError, WorkspaceSession


class PortfolioImport(WorkspaceKeyed, Base):
    __tablename__ = "portfolio_imports"
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    source_name = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    file_key = Column(String, nullable=False)
    checksum = Column(String, nullable=False)
    request_hash = Column(String, nullable=False)
    idempotency_key = Column(String, nullable=False)
    effective_at = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    scope = Column(String, nullable=False)
    base_currency = Column(String, nullable=False)
    nav = Column(Numeric(30, 12), nullable=True)
    exposure_basis = Column(String, nullable=False)
    mapping = Column(JSONB, nullable=False, default=dict)
    validation = Column(JSONB, nullable=False)
    sample = Column(Boolean, nullable=False, default=False)
    status = Column(String, nullable=False, default="staged")
    created_by = Column(String, nullable=False)
    baseline_snapshot_id = Column(String, nullable=True)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        UniqueConstraint("workspace_id", "idempotency_key"),
        ForeignKeyConstraint(["workspace_id", "baseline_snapshot_id"], ["portfolio_snapshots.workspace_id", "portfolio_snapshots.id"],
                             use_alter=True, name="fk_portfolio_import_baseline"),
        CheckConstraint("status in ('staged', 'accepted')", name="portfolio_import_status"),
        CheckConstraint("scope in ('complete_snapshot', 'partial_disclosure')", name="portfolio_import_scope"),
        Index("ix_portfolio_imports_fund", "workspace_id", "fund_id", "recorded_at"),
    )


class PortfolioSnapshot(WorkspaceKeyed, Base):
    __tablename__ = "portfolio_snapshots"
    id = Column(String, primary_key=True)
    fund_id = Column(String, nullable=False)
    import_id = Column(String, nullable=False)
    source_name = Column(String, nullable=False)
    scope = Column(String, nullable=False)
    effective_at = TS(nullable=False)
    recorded_at = TS(nullable=False, default=now)
    base_currency = Column(String, nullable=False)
    nav = Column(Numeric(30, 12), nullable=True)
    exposure_basis = Column(String, nullable=False)
    sample = Column(Boolean, nullable=False, default=False)
    accepted_by = Column(String, nullable=False)
    input_hash = Column(String, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "fund_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        ForeignKeyConstraint(["workspace_id", "import_id"], ["portfolio_imports.workspace_id", "portfolio_imports.id"]),
        UniqueConstraint("workspace_id", "import_id"),
        Index("ix_portfolio_snapshots_fund_time", "workspace_id", "fund_id", "effective_at", "recorded_at"),
    )


class PortfolioPosition(WorkspaceKeyed, Base):
    __tablename__ = "portfolio_positions"
    id = Column(String, primary_key=True)
    snapshot_id = Column(String, nullable=False)
    instrument_id = Column(String, nullable=False)
    name = Column(String, nullable=False)
    ticker = Column(String, nullable=True)
    asset_class = Column(String, nullable=False)
    currency = Column(String, nullable=False)
    quantity = Column(Numeric(30, 12), nullable=True)
    market_value = Column(Numeric(30, 12), nullable=True)
    weight = Column(Numeric(30, 12), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "snapshot_id"], ["portfolio_snapshots.workspace_id", "portfolio_snapshots.id"]),
        ForeignKeyConstraint(["workspace_id", "instrument_id"], ["kg_nodes.workspace_id", "kg_nodes.id"]),
        UniqueConstraint("workspace_id", "snapshot_id", "instrument_id"),
        Index("ix_portfolio_positions_snapshot", "workspace_id", "snapshot_id"),
    )


@event.listens_for(WorkspaceSession, "before_flush")
def immutable_portfolio_inputs(session, flush_context, instances):
    for row in session.dirty | session.deleted:
        if isinstance(row, (PortfolioSnapshot, PortfolioPosition)):
            raise WorkspaceScopeError("Accepted portfolio inputs are immutable; accept a corrected snapshot")
        if isinstance(row, PortfolioImport):
            from sqlalchemy import inspect
            changed = {attr.key for attr in inspect(row).attrs if attr.history.has_changes()}
            previous = inspect(row).attrs.status.history.deleted
            if row in session.deleted or changed != {"status"} or not previous or previous[0] != "staged" or row.status != "accepted":
                raise WorkspaceScopeError("Staged import content is immutable; stage a corrected file")
