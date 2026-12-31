"""Project watches to recorded state before filtering, ordering or limiting."""
from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import DateTime, cast, func, select

from db.insight_models import FollowUp
from db.types import now


def watches_at(db, at=None, *, status=None, watch_id=None, kind=None, insight_ids=None,
               related_insight=None, due_before=None, limit=None):
    cutoff = at or now()
    q = select(FollowUp).where(FollowUp.created_at <= cutoff)
    if watch_id:
        q = q.where(FollowUp.id == watch_id)
    unknown = 0
    if at is not None:
        entries = func.jsonb_array_elements(FollowUp.history).table_valued("value", with_ordinality="ordinality").alias("watch_version")
        recorded = cast(entries.c.value.op("->>")("at"), DateTime(timezone=True))
        snapshot = (select(entries.c.value.op("->")("state")).where(recorded <= cutoff)
                    .order_by(recorded.desc(), entries.c.ordinality.desc()).limit(1).correlate(FollowUp).scalar_subquery())
        # Unknown legacy state is not evidence of no open conditions. Callers
        # expose this count separately while withholding current mutable data.
        unknown_q = q.where(snapshot.is_(None))
        if related_insight:
            unknown_q = unknown_q.where(FollowUp.insight_id == related_insight)
        if insight_ids is not None:
            unknown_q = unknown_q.where(FollowUp.insight_id.in_(insight_ids))
        unknown = len(db.scalars(unknown_q).all())
        q = q.add_columns(snapshot.label("recorded_state")).where(snapshot.is_not(None))

        def field(name):
            value = snapshot.op("->>")(name)
            return cast(value, DateTime(timezone=True)) if name.endswith("_at") else value
    else:
        def field(name):
            return getattr(FollowUp, name)

    if status and status != "all":
        q = q.where(field("status").in_(status.split(",")))
    if kind:
        q = q.where(field("kind").in_(kind))
    if insight_ids is not None:
        q = q.where(field("insight_id").in_(insight_ids))
    if related_insight:
        q = q.where((field("insight_id") == related_insight) | (field("matched_insight_id") == related_insight))
    if due_before:
        q = q.where(field("due_at") <= due_before)
    q = q.order_by(field("due_at").asc().nulls_last(), FollowUp.created_at.desc(), FollowUp.id)
    if limit is not None:
        q = q.limit(limit)
    if at is None:
        return list(db.scalars(q)), unknown
    result = []
    for _, state in db.execute(q):
        for key in ("created_at", "due_at", "closed_at", "reopened_at"):
            state[key] = datetime.fromisoformat(state[key]) if state.get(key) else None
        result.append(SimpleNamespace(**state))
    return result, unknown
