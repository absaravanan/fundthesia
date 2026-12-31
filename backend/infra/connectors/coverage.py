"""As-of reads that return a coverage gap instead of an empty list (ARCHITECTURE §4.2, as-of guard).

    res = items_or_gap(db, connection_ids=[...], start=a, end=b, as_of=d)
    res["items"]          # visible items (available_at <= as_of, inside [a, b))
    res["coverage_gaps"]  # "X unavailable for a..b; not evidence of absence" records

When the window has no items *and* a source could not serve it (a ``coverage_gaps`` row overlaps the
window, or the connection never synced successfully through ``end``), the gap is returned with the empty
list; digests and chat must render it as a gap, never as "no news".
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from db.data_models import CoverageGap
from db.platform_models import Connection, SourceItem


def _aware(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def gaps_for(db: Session, sources: list[str], start: datetime, end: datetime) -> list[dict[str, Any]]:
    q = select(CoverageGap).where(CoverageGap.source.in_(sources), CoverageGap.resolved_at.is_(None),
                                  or_(CoverageGap.window_start.is_(None), CoverageGap.window_start < end),
                                  or_(CoverageGap.window_end.is_(None), CoverageGap.window_end > start))
    return [{"source": g.source, "stream": g.stream, "subject": g.subject, "kind": g.kind, "reason": g.reason,
             "window_start": g.window_start.isoformat() if g.window_start else None,
             "window_end": g.window_end.isoformat() if g.window_end else None,
             "message": f"{g.source} unavailable for {start.date()}..{end.date()}; not evidence of absence"}
            for g in db.execute(q).scalars()]


def items_or_gap(db: Session, *, connection_ids: list[str], start: datetime, end: datetime,
                 as_of: datetime | None = None, kind: str | None = None, limit: int = 500) -> dict[str, Any]:
    as_of = as_of or end
    end = min(end, as_of)
    q = select(SourceItem).where(SourceItem.connection_id.in_(connection_ids), SourceItem.available_at.is_not(None),
                                 SourceItem.available_at <= as_of,
                                 and_(SourceItem.available_at >= start, SourceItem.available_at < end))
    if kind:
        q = q.where(SourceItem.kind == kind)
    items = list(db.execute(q.order_by(SourceItem.available_at.desc()).limit(limit)).scalars())
    gaps = gaps_for(db, connection_ids, start, end)
    if not items:
        for c in db.execute(select(Connection).where(Connection.connection_id.in_(connection_ids))).scalars():
            ok = _aware(c.last_success_at)
            if ok is None or ok < end:
                gaps.append({"source": c.connection_id, "kind": "not_synced", "stream": None, "subject": None,
                             "reason": "no successful sync through the end of the window",
                             "window_start": start.isoformat(), "window_end": end.isoformat(),
                             "message": f"{c.name} not synced through {end.date()}; not evidence of absence"})
    return {"items": items, "coverage_gaps": gaps, "complete": not gaps}
