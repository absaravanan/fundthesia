"""Price panels from the ``prices`` connector's standard ``PriceBar`` items (Tiingo / Massive / Stooq / Yahoo,
already swappable). A bar is available after its session close, so a replay never sees today's close early."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.data_models import PriceBar
from db.platform_models import SourceItem
from infra.connectors.standard import session_close
from services.workflow.clock import parse_dt


def build_panel(db: Session, *, since: datetime | None = None) -> int:
    """Upsert ``price_bars`` from price items (idempotent)."""
    q = select(SourceItem).where(SourceItem.std_kind == "PriceBar")
    if since:
        q = q.where(SourceItem.updated_at >= since)
    n = 0
    for item in db.execute(q).scalars():
        if (item.meta or {}).get('deleted'):
            continue
        upsert_bar(db, item.std or {}, source=(item.std or {}).get("provider") or item.connector_type,
                   source_item_id=item.item_id, sample=bool((item.meta or {}).get('sample') or item.item_id.startswith('smp_')))
        n += 1
    db.flush()
    return n


def upsert_bar(db: Session, bar: dict[str, Any], *, source: str, source_item_id: str | None = None, sample: bool | None = None) -> None:
    if not bar.get("ticker") or bar.get("close") is None or not bar.get("date"):
        return
    d = parse_dt(bar["date"])
    from services.features.retained_prices import retain
    retain(db, ticker=bar['ticker'], date=d.date(), available_at=session_close(bar['ticker'], d),
           close=bar['close'], adj_close=bar.get('adj_close'), source=source, source_item_id=source_item_id, sample=sample)
    vals = {k: bar.get(k) for k in ("open", "high", "low", "close", "adj_close", "volume")}
    db.execute(insert(PriceBar).values(ticker=bar["ticker"].upper(), date=d.date(), source=source,
                                       available_at=session_close(bar["ticker"], d), **vals)
               .on_conflict_do_update(index_elements=["ticker", "date"], set_={**vals, "source": source}))


def closes(db: Session, ticker: str, as_of: datetime, *, start: date | None = None) -> list[tuple[date, float]]:
    q = select(PriceBar.date, PriceBar.adj_close, PriceBar.close).where(
        PriceBar.ticker == ticker.upper(), PriceBar.available_at <= as_of)
    if start:
        q = q.where(PriceBar.date >= start)
    return [(d, float(a if a is not None else c)) for d, a, c in db.execute(q.order_by(PriceBar.date))]


def day0(db: Session, ticker: str, available_at: datetime) -> date | None:
    """First trading session on the ticker's exchange whose close is after ``available_at`` (ARCHITECTURE §4.1)."""
    row = db.execute(select(PriceBar.date).where(PriceBar.ticker == ticker.upper(),
                                                 PriceBar.available_at > available_at)
                     .order_by(PriceBar.date).limit(1)).scalar()
    return row
