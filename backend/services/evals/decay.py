"""Decay watch per insight type (plan M8 trial ledger): compare the recent rolling window of settled forecasts
with the window before it. A hit-rate drop or a Brier rise beyond the thresholds, on enough settled forecasts in
both windows, notifies the ``ops`` audience and opens a trial proposal ("type X decayed: review its rules/prompt").
Nothing is changed automatically."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from db.eval_models import Trial
from db.insight_models import DecisionLog
from db.types import sha256
from services.features import operators as op

RECENT_DAYS = 30
BASE_DAYS = 90
MIN_N = 8
HIT_DROP = 0.15
BRIER_RISE = 0.05


def _stats(recs: list[DecisionLog]) -> dict[str, Any]:
    hits = [int(bool((d.outcome or {}).get("hit"))) for d in recs]
    return {"n": len(recs), "hit_rate": round(sum(hits) / len(hits), 4) if hits else None,
            "brier": op.brier([d.p for d in recs], hits) if hits else None}


def windows(db, now: datetime) -> dict[str, dict[str, Any]]:
    recent_lo, base_lo = now - timedelta(days=RECENT_DAYS), now - timedelta(days=RECENT_DAYS + BASE_DAYS)
    by_type: dict[str, dict[str, list]] = defaultdict(lambda: {"recent": [], "base": []})
    rows = db.execute(select(DecisionLog).where(DecisionLog.settled_at.is_not(None), DecisionLog.p.is_not(None),
                                                DecisionLog.settled_at >= base_lo)).scalars()
    for d in rows:
        o = d.outcome or {}
        if o.get("abstain") or "hit" not in o:
            continue
        by_type[d.insight_type or "?"]["recent" if d.settled_at >= recent_lo else "base"].append(d)
    return {t: {"recent": _stats(w["recent"]), "base": _stats(w["base"])} for t, w in by_type.items()}


def check(db, now: datetime | None = None, *, notify: bool = True) -> list[dict[str, Any]]:
    from services.evals import trials

    now = now or datetime.now(timezone.utc)
    out = []
    for typ, w in windows(db, now).items():
        r, b = w["recent"], w["base"]
        if r["n"] < MIN_N or b["n"] < MIN_N:
            continue
        reasons = []
        if b["hit_rate"] - r["hit_rate"] > HIT_DROP:
            reasons.append(f"hit rate {b['hit_rate']} → {r['hit_rate']}")
        if r["brier"] - b["brier"] > BRIER_RISE:
            reasons.append(f"Brier {b['brier']} → {r['brier']}")
        if not reasons:
            continue
        finding = {"insight_type": typ, "recent": r, "base": b, "reasons": reasons}
        config = {"kind": "decay_review", "insight_type": typ, "week": now.strftime("%G-W%V")}
        t = db.execute(select(Trial).where(Trial.config_hash == sha256(config)[:12])).scalar_one_or_none()
        if t is None:
            t = trials.open_trial(db, hypothesis=f"insight type {typ} decayed ({'; '.join(reasons)}): review its "
                                                 "rules and prompt against the last champion", config=config,
                                  author="decay_watch")
        finding["trial_id"] = t.id
        if notify:
            from infra.notifications import notify as _notify

            _notify(f"[ops] decay: {typ}", "; ".join(reasons), kind="failure", severity="warning", audience="ops",
                    source_kind="decay_watch", dedupe_key=f"decay:{typ}:{now.date()}", db=db)
        out.append(finding)
    db.flush()
    return out
