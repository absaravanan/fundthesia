"""Routing (ZEN ``routing.json``) per audience, then shrink-only clamps (RC27).

Order: the routing table decides alert / digest / suppress per audience → the one-way risk table may only
downgrade → daily caps, the 24 h duplicate guard and quiet hours may only drop or delay. Every clamp writes
a ``suppression_log`` row with the rule that fired. Caps never add an alert.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.insight_models import Alert
from services.insights import rules as rules_mod

DECISION_ORDER = ["suppress", "digest", "alert"]  # index = strength
TIER_ORDER = ["low", "medium", "high", "critical"]


@dataclass
class RouteDecision:
    audience: str
    decision: str
    rule: str
    clamps: list[dict[str, Any]] = field(default_factory=list)
    hold_until: datetime | None = None


def downgrade_only(before: str, after: str) -> str:
    """The risk reviewer may lower a decision or tier, never raise it."""
    if after in DECISION_ORDER and before in DECISION_ORDER:
        return after if DECISION_ORDER.index(after) <= DECISION_ORDER.index(before) else before
    if after in TIER_ORDER and before in TIER_ORDER:
        return after if TIER_ORDER.index(after) <= TIER_ORDER.index(before) else before
    return before


def quiet_hold(at: datetime, quiet: dict[str, Any] | None, tz: str = "Europe/Berlin") -> datetime | None:
    """Return the release time if ``at`` falls in quiet hours (default 22:00–07:00 local)."""
    q = quiet or {"start": "22:00", "end": "07:00"}
    z = ZoneInfo(q.get("tz", tz))
    local = at.astimezone(z)
    s = time.fromisoformat(q["start"])
    e = time.fromisoformat(q["end"])
    t = local.time()
    in_quiet = (t >= s or t < e) if s > e else (s <= t < e)
    if not in_quiet:
        return None
    release = datetime.combine(local.date() + (timedelta(days=1) if t >= s and s > e else timedelta()), e, tzinfo=z)
    return release


def _alert_clock():
    """Alerts compare on the run clock's ``as_of`` (replay-safe); rows written before the column existed fall back
    to ``created_at``."""
    return func.coalesce(Alert.as_of, Alert.created_at)


def route(db: Session, *, routing_rules: dict[str, Any], insight_inputs: dict[str, Any], story_id: str,
          audiences: list[str], at: datetime, caps: dict[str, int] | None = None,
          quiet: dict[str, dict] | None = None, urgent_types: set[str] | None = None,
          risk: dict[str, str] | None = None, risk_reasons: dict[str, list[str]] | None = None,
          notice_audiences: set[str] | None = None, namespace: str = "live:frontier") -> list[RouteDecision]:
    """``notice_audiences``: audiences that were alerted on an earlier revision of a corrected / retracted insight;
    they get the correction notice (rule ``correction_notice``) and it is exempt from the 24 h duplicate guard
    (the notice is about the earlier alert). Everything else is shrink-only."""
    out = []
    ts = _alert_clock()
    material = insight_inputs.get("material_change")
    for aud in audiences:
        res = rules_mod.evaluate(routing_rules, {**insight_inputs, "audience": aud})
        decision = (res.first.get("decision") or "suppress")
        rule = res.rows[0] if res.rows else "default"
        notice = bool(notice_audiences and aud in notice_audiences)
        if notice:
            decision, rule = "alert", "correction_notice"
        d = RouteDecision(audience=aud, decision=decision, rule=rule)
        if risk and aud in risk and not notice:
            new = downgrade_only(d.decision, risk[aud])
            if new != d.decision:
                d.clamps.append({"rule": "risk_downgrade", "from": d.decision, "to": new,
                                 "reasons": (risk_reasons or {}).get(aud, [])})
                d.decision = new
        if d.decision == "alert" and not notice and insight_inputs.get("change_kind") == "update" and material == []:
            d.clamps.append({"rule": "revision_not_material", "from": "alert", "to": "digest"})
            d.decision = "digest"
        if d.decision == "alert" and not notice:
            dup = db.execute(select(func.count()).select_from(Alert).where(
                Alert.namespace == namespace, Alert.story_id == story_id, Alert.audience == aud, ts >= at - timedelta(hours=24), ts <= at,
                Alert.status.in_(("sent", "pending", "held")))).scalar_one()
            if dup and not material:
                d.clamps.append({"rule": "dup_24h", "from": "alert", "to": "digest"})
                d.decision = "digest"
        if d.decision == "alert" and caps and aud in caps:
            day = at.replace(hour=0, minute=0, second=0, microsecond=0)
            sent = db.execute(select(func.count()).select_from(Alert).where(
                Alert.namespace == namespace, Alert.audience == aud, ts >= day, ts <= at, Alert.status.in_(("sent", "pending", "held")))
            ).scalar_one()
            if sent >= caps[aud]:
                d.clamps.append({"rule": "daily_cap", "cap": caps[aud], "from": "alert", "to": "digest"})
                d.decision = "digest"
        if d.decision == "alert" and insight_inputs.get("tier") != "critical" and \
                insight_inputs.get("type") not in (urgent_types or set()):
            hold = quiet_hold(at, (quiet or {}).get(aud))
            if hold:
                d.hold_until = hold
                d.clamps.append({"rule": "quiet_hours", "until": hold.isoformat()})
        out.append(d)
    return out
