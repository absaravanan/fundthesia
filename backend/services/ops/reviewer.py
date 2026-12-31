"""Reviewer mode (REVIEW_V4 R9): a public link plus agents plus a €100 budget needs a kill switch.

Chat and deep dive each get their OWN per-day spend cap, separate from the pipeline budgets in the gateway.
Call ``check_spend("chat")`` / ``check_spend("deep_dive")`` before starting a chat turn or a deep-dive run; when it
returns ``allowed=False`` answer with the message instead of calling a model.

Spend is measured from ``llm_calls`` for the current UTC day:
* ``deep_dive``: calls whose ``workflow`` or ``run_id`` mentions ``deep_dive`` (the deep-dive preset and the agents it
  starts, which inherit the parent run id).
* ``chat``: agent calls (``workflow`` ``agent:*``) that are not part of a deep dive.

Caps: ``REVIEWER_CHAT_DAILY_USD`` (default 1.0) and ``REVIEWER_DEEP_DIVE_DAILY_USD`` (default 2.0); 0 disables the
surface entirely. ``REVIEWER_MODE=1`` is the deployment switch; caps apply whether or not it is set.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, func, not_, or_, select

from db.llm_models import LLMCall

KINDS = ("chat", "deep_dive")


def caps() -> dict[str, float]:
    return {"chat": float(os.getenv("REVIEWER_CHAT_DAILY_USD", "1.0")),
            "deep_dive": float(os.getenv("REVIEWER_DEEP_DIVE_DAILY_USD", "2.0"))}


def reviewer_mode() -> bool:
    return os.getenv("REVIEWER_MODE", "0").lower() in ("1", "true", "yes")


def _filter(kind: str):
    dd = or_(LLMCall.workflow.ilike("%deep_dive%"), LLMCall.run_id.ilike("%deep_dive%"))
    if kind == "deep_dive":
        return dd
    if kind == "chat":
        return and_(LLMCall.workflow.like("agent:%"), not_(dd))
    raise ValueError(f"kind must be one of {KINDS}")


def spent_today(db, kind: str, now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    q = select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0)).where(LLMCall.ts >= start, _filter(kind))
    # A numeric workspace total includes private chats without returning their
    # identifiers or billing records to other members.
    from infra.workspace import workspace_id
    db.check_scope()
    db.flush()
    q = q.where(LLMCall.workspace_id == workspace_id())
    return round(float(db.connection().execute(q).scalar_one()), 6)


def check_spend(kind: str, *, db=None, now: datetime | None = None) -> dict[str, Any]:
    from db.base import SessionLocal

    cap = caps()[kind] if kind in KINDS else None
    if cap is None:
        raise ValueError(f"kind must be one of {KINDS}")
    own = db is None
    db = db or SessionLocal()
    try:
        spent = spent_today(db, kind, now)
    finally:
        if own:
            db.close()
    allowed = cap > 0 and spent < cap
    return {"kind": kind, "allowed": allowed, "spent_usd": spent, "cap_usd": cap,
            "message": None if allowed else f"The daily {kind.replace('_', ' ')} budget (${cap:.2f}) is used up in "
                                            "this demo deployment; it resets at 00:00 UTC."}
