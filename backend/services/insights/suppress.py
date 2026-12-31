"""``suppression_log``: every drop, clamp and strike, with the rule that fired (signal vs noise made visible).
Feeds the Filtered view (with rescue → gate-recall labels) and the noise funnel."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.insight_models import SuppressionLog
from db.types import new_id, now


def log(db: Session, *, unit_kind: str, unit_id: str, step: str, rule: str, reason: str,
        detail: dict[str, Any] | None = None, audience: str | None = None, run_id: str | None = None) -> SuppressionLog:
    row = SuppressionLog(id=new_id("sup"), unit_kind=unit_kind, unit_id=unit_id, step=step, rule=rule, reason=reason,
                         detail=detail or {}, audience=audience, run_id=run_id, created_at=now())
    db.add(row)
    db.flush()
    return row


def rescue(db: Session, sup_id: str, *, user: str) -> SuppressionLog:
    row = db.execute(select(SuppressionLog).where(SuppressionLog.id == sup_id).with_for_update()).scalar_one_or_none()
    if row is None:
        raise ValueError("Suppression not found")
    if row.rescued_by:
        return row
    row.rescued_by, row.rescued_at = user, now()
    db.flush()
    return row


def by_rule(db: Session, *, since=None, step: str | None = None) -> list[dict[str, Any]]:
    q = select(SuppressionLog.step, SuppressionLog.rule, func.count()).group_by(SuppressionLog.step, SuppressionLog.rule)
    if since is not None:
        q = q.where(SuppressionLog.created_at >= since)
    if step:
        q = q.where(SuppressionLog.step == step)
    return [{"step": s, "rule": r, "count": n} for s, r, n in db.execute(q.order_by(func.count().desc()))]
