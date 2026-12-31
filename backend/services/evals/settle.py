"""Outcome loop: settle frozen forecasts with the volatility-scaled, strictly forward label S_h = AR_h / σ20,t.

σ20,t is the std of the 20 daily returns *before* day 0; AR_h sums market-model abnormal returns over [0, h-1]. Only
prices visible at settlement time are used, so no look-ahead (unit-tested). Buckets are fixed: strong_down < -1 ≤ down
< -0.25 ≤ flat < 0.25 ≤ up < 1 ≤ strong_up; a hit is the forecast direction matching the bucket's sign (flat = |S|<0.25).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select

from db.insight_models import DecisionLog
from services.agents_v2.tools.market import benchmark_for
from services.features import operators as op
from services.features.prices import closes


def settle_one(db, d: DecisionLog, as_of: datetime) -> dict[str, Any] | None:
    h = d.horizon_days
    if not isinstance(h, int) or h < 1 or d.direction not in ('up', 'down', 'flat'):
        return {'abstain': 'The frozen forecast has no valid explicit horizon or direction'}
    stock = closes(db, d.ticker, as_of, start=(d.t0 - timedelta(days=400)).date())
    benchmark = (d.forecast_context or {}).get('benchmark') if d.capture_version == 2 else None
    bench = closes(db, benchmark or benchmark_for(d.ticker), as_of, start=(d.t0 - timedelta(days=400)).date())
    return compute_outcome(stock, bench, day0=d.t0.date(), horizon=h, direction=d.direction,
        session_anchor=(d.forecast_context or {}).get('session_anchor', 'explicit_session_date'))


def compute_outcome(stock, bench, *, day0, horizon, direction, session_anchor='explicit_session_date'):
    """One deterministic recipe for legacy settlement and retained evaluations."""
    h = horizon
    if not isinstance(h, int) or h < 1 or direction not in ('up', 'down', 'flat'):
        return {'abstain': 'An explicit positive horizon and supported direction are required'}
    requested_anchor = day0
    if session_anchor == 'first_retained_session_on_or_after_anchor':
        observed = next((date for date, _ in stock if date >= day0), None)
        if observed is None:
            return None
        day0 = observed
    elif session_anchor != 'explicit_session_date':
        return {'abstain': 'The frozen session anchor convention is unsupported'}
    after = [x for x in stock if x[0] >= day0]
    if len(after) < h:
        return None  # horizon not visible yet
    if after[0][0] != day0 or any(date not in {date for date, _ in bench} for date, _ in after[:h]):
        return {'abstain': 'The requested starting session or aligned benchmark horizon is missing'}
    pre = [c for dd, c in stock if dd < day0][-21:]
    if len(pre) < 21:
        return {"abstain": "fewer than 20 pre-event returns"}
    sigma20 = float(np.std(op.returns(pre), ddof=1))
    ar = op.abnormal_return(stock, bench, day0, (0, h - 1))
    if ar.get("abstain"):
        return {"abstain": ar["abstain"]}
    if ar.get('day0') != day0.isoformat():
        return {'abstain': 'The aligned market-model starting session differs from the frozen forecast'}
    s = op.scaled_forward_return(ar["car"], sigma20)
    if s is None or not np.isfinite(s):
        return {'abstain': 'The pre-event volatility or scaled return is unobservable'}
    b = op.bucket(s)
    sign = "up" if b in ("up", "strong_up") else "down" if b in ("down", "strong_down") else "flat"
    return {"S_h": s, "AR_h": ar["car"], "sigma20": round(sigma20, 6), "bucket": b, "hit": sign == direction,
            "horizon": h, "settled_with_data_to": after[h - 1][0].isoformat(), 'market_model': ar,
            'requested_anchor': requested_anchor.isoformat(), 'session_anchor': session_anchor}


def settle_due(db, as_of: datetime) -> dict[str, int]:
    n = skipped = 0
    for d in db.execute(select(DecisionLog).where(DecisionLog.settled_at.is_(None), DecisionLog.ticker.is_not(None), DecisionLog.namespace.like("live:%"))).scalars():
        out = settle_one(db, d, as_of)
        if out is None:
            skipped += 1
            continue
        d.outcome, d.settled_at = out, as_of
        if not out.get("abstain"):
            d.lesson = (f"{d.insight_type} call on {d.ticker} {'held' if out['hit'] else 'missed'}: S={out['S_h']} "
                        f"({out['bucket']}) over {out['horizon']}d")
        n += 1
    db.flush()
    return {"settled": n, "pending": skipped}


def daily(now: datetime | None = None) -> dict[str, Any]:
    """The daily settlement job: settle due forecasts, refresh this month's scorecards (reweights proposed as
    trials), run the decay watch."""
    from datetime import timezone

    from db.base import SessionLocal
    from services.evals import decay, scorecard

    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        out: dict[str, Any] = {"settlement": settle_due(db, now)}
        out["scorecards"] = len(scorecard.build(db, period=now.strftime("%Y-%m")))
        out["decay"] = decay.check(db, now)
        db.commit()
    return out
