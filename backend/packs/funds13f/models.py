"""13F holdings table (pack-owned data; the harness is unchanged)."""

from sqlalchemy import Column, Float, Index, String

from db.base import Base
from db.types import TS
from db.workspace import WorkspaceKeyed


class Holding13F(WorkspaceKeyed, Base):
    __tablename__ = "holdings_13f"

    id = Column(String, primary_key=True)
    filer_cik = Column(String, nullable=False, index=True)
    accession = Column(String, nullable=False)
    filed_at = TS(nullable=False)  # available_at: a replay sees a 13F only from its FILING date
    period = Column(String, nullable=False)  # quarter end
    cusip = Column(String, nullable=False)
    issuer = Column(String, nullable=False)
    ticker = Column(String, nullable=True)
    value_usd = Column(Float, nullable=False)
    shares = Column(Float, nullable=False)
    put_call = Column(String, nullable=True)

    __table_args__ = (Index("idx_13f_filer_period", "filer_cik", "period"),)
