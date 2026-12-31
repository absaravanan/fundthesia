"""Follow-ups and watch conditions (FEATURES I-series): rows opened from falsifiers, catalysts, debate cruxes and user
watches, matched against each new insight by code.

Resolution: a matched **falsifier** means the call was proven wrong → ``refuted``; a matched **catalyst** or **watch**
→ ``confirmed``; cruxes and questions record the match and stay open for a human. Overdue rows are closed as
``expired`` by :func:`expire_due_followups` (periodic job ``insights.expire_followups``).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from db.insight_models import FollowUp, Insight
from db.types import now as _now

RESOLVES = {"falsifier": "refuted", "catalyst": "confirmed", "watch": "confirmed", "rule": "confirmed", "insight": "confirmed"}
_STOP = set("""a an the and or of to in on for with by at from is are was were be been this that these those it its
than then into over under about after before later would could should will may might not no any some more most less
our their they them we you he she his her contradicts contradict shows show says said""".split())


def keywords(text: str, k: int = 8) -> list[str]:
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9$%.-]{3,}", text or "")]
    return list(dict.fromkeys(w.strip(".") for w in words if w not in _STOP))[:k]


def _hit(fu: FollowUp, ins: Insight) -> bool:
    rule = fu.rule or {}
    ents, types, kws = set(rule.get("entities") or []), set(rule.get("types") or []), rule.get("keywords") or []
    if not (ents or types or kws):
        return False
    if fu.kind == "falsifier" and not kws:  # a falsifier only resolves on content, never on "same lab again"
        return False
    claim = (ins.claim or "").lower()
    return bool((not ents or ents & set(ins.entities or [])) and (not types or ins.type in types) and
                (not kws or sum(k.lower() in claim for k in kws) >= max(1, len(kws) // 3)))


def match(db: Session, insight: Insight) -> list[dict[str, Any]]:
    out = []
    for fu in db.execute(select(FollowUp).where(FollowUp.status == "open")).scalars():
        if fu.reopened_at and (insight.available_at is None or insight.available_at < fu.reopened_at):
            continue
        if fu.insight_id is not None and fu.insight_id in (insight.id, insight.supersedes_id):
            continue
        if not _hit(fu, insight):
            continue
        fu.matched_insight_id = insight.id
        new = RESOLVES.get(fu.kind)
        if new:
            fu.status, fu.closed_at = new, insight.available_at or _now()
            notify_resolution(db, fu)
        out.append({"follow_up": fu.id, "kind": fu.kind, "status": fu.status})
    db.flush()
    return out


def expire_due_followups(now: datetime, db: Session | None = None) -> int:
    """Mark open follow-ups whose ``due_at`` has passed as ``expired``. Returns the count."""
    from db.base import SessionLocal

    own = db is None
    db = db or SessionLocal()
    try:
        n = db.execute(update(FollowUp).where(FollowUp.status == "open", FollowUp.due_at.is_not(None),
                                              FollowUp.due_at < now).values(status="expired", closed_at=now)).rowcount
        if own:
            db.commit()
        return int(n or 0)
    finally:
        if own:
            db.close()


def notify_resolution(db, fu):
    """Resolved user watches appear in the same inbox as chat completions."""
    if not fu.owner or fu.status not in ("confirmed", "refuted"):
        return
    from infra.notifications import notify
    notify(f"Watch {fu.status}", fu.text, kind="alert", user_id=fu.owner,
           source_kind="watch", source_ref=fu.id,
           dedupe_key=f"watch:{fu.id}:{fu.status}:{fu.closed_at.isoformat() if fu.closed_at else 'legacy'}",
           data={"links": [{"label": "View watch conditions", "url": "/intel/watch?" + urlencode({"status": "all", "watch_id": fu.id})}]}, db=db)


def maintain_personal_watches(at: datetime) -> dict[str, int]:
    """Trusted maintenance: evaluate each member's rules in a fresh owner session.

    Shared pipeline execution cannot read personal rules. Enumerate membership
    metadata only, then keep rule text, matches and notifications inside each
    owner's scope. Never return private identifiers to the shared job result.
    """
    from db.base import SessionLocal
    from db.session_models import WorkspaceMember
    from infra.workspace import current_scope, workspace_scope
    from services.auth.service import execution_principal, in_service_context
    from services.insights.products._common import VISIBLE

    if not in_service_context():
        raise PermissionError("personal watch maintenance requires trusted workspace automation")
    wid = current_scope().workspace_id
    with SessionLocal() as db:
        owners = list(db.scalars(select(WorkspaceMember.user_id).where(WorkspaceMember.workspace_id == wid)))
    counts = {"resolved": 0, "expired": 0}
    for owner in owners:
        with workspace_scope(wid, owner):
            # Revalidate membership before reading any private content.
            principal = execution_principal()
            if not principal.audiences:
                continue
            with SessionLocal() as db:
                rules = db.scalars(select(FollowUp).where(FollowUp.owner == owner, FollowUp.status == "open",
                                                          FollowUp.created_at <= at).with_for_update()).all()
                for rule in rules:
                    end = min(at, rule.due_at) if rule.due_at else at
                    candidates = db.scalars(select(Insight).where(
                        Insight.status.in_(VISIBLE), Insight.available_at >= (rule.reopened_at or rule.created_at),
                        Insight.available_at <= end, Insight.change_kind != "retraction")
                        .order_by(Insight.available_at, Insight.id))
                    hit = next((ins for ins in candidates if rule.kind in RESOLVES
                                and (rule.insight_id is None or rule.insight_id not in (ins.id, ins.supersedes_id))
                                and _hit(rule, ins)), None)
                    if hit is not None:
                        rule.matched_insight_id = hit.id
                        rule.status, rule.closed_at = RESOLVES[rule.kind], hit.available_at
                        notify_resolution(db, rule)
                        counts["resolved"] += 1
                    elif rule.due_at and rule.due_at < at:
                        rule.status, rule.closed_at = "expired", at
                        counts["expired"] += 1
                db.commit()
    return counts
