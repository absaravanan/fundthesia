"""L5 forward test (HARNESS §3.7, ARCHITECTURE §8.12): what was actually SENT (``frozen_alerts``, immutable) is
compared with the settled outcome of the same insight's frozen forecast (``decision_log``). Reported, never tuned on.

Legacy descriptive delivery history. Unknown outcomes and missing probabilities
are not fabricated. Prospective uncertainty uses the separate frozen cohort evaluator."""

from __future__ import annotations

from collections import defaultdict
from math import isfinite
from typing import Any

from sqlalchemy import select

from db.insight_models import DecisionLog, FrozenAlert, Insight
from services.evals.scorecard import pm_cost
from services.features import operators as op


def forward_test(db) -> dict[str, Any]:
    from services.investments.report_inputs import shared_finding_ids
    shared = list(db.scalars(select(Insight).where(Insight.id.in_(shared_finding_ids()))))
    eligible = {row.id for row in shared if not (row.features or {}).get('sample') and not row.id.startswith(('smp_', 'sample_'))}
    alerts = db.execute(select(FrozenAlert).where(FrozenAlert.insight_id.in_(eligible))).scalars().all()
    with_fc = [a for a in alerts if a.forecast]
    decisions: dict[str, list[DecisionLog]] = defaultdict(list)
    ids = list({a.insight_id for a in with_fc})
    if ids:
        for d in db.execute(select(DecisionLog).where(DecisionLog.insight_id.in_(ids))).scalars():
            decisions[d.insight_id].append(d)
    rows, pending, abstained = [], 0, 0
    for a in with_fc:
        ds = [d for d in decisions.get(a.insight_id, []) if d.source in ("single", "judge") and d.namespace.startswith('live:')]
        d = next((x for x in ds if x.source == "single"), ds[0] if ds else None)
        if d is None or d.settled_at is None:
            pending += 1
            continue
        o = d.outcome or {}
        if o.get("abstain") or type(o.get('hit')) is not bool or (d.forecast_context or {}).get('sample_inputs') or d.id.startswith('smp_'):
            abstained += 1
            continue
        rows.append({"alert_id": a.alert_id, "audience": a.audience, "ticker": d.ticker, "direction": d.direction,
                     "p": d.p, "hit": o["hit"], "S_h": o.get("S_h"), "bucket": o.get("bucket"),
                     "frozen_at": a.frozen_at.isoformat(), "outcome": o})
    out: dict[str, Any] = {"frozen_alerts": len(alerts), "with_forecast": len(with_fc), "settled": len(rows),
                           "pending": pending, "abstained": abstained}
    if not rows:
        out["note"] = "no settled forecasts on sent alerts yet (forward test needs live alerts and +h trading days)"
        return out
    out.update(_metrics(rows))
    by_aud: dict[str, list] = defaultdict(list)
    for r in rows:
        by_aud[r["audience"]].append(r)
    out["by_audience"] = {k: _metrics(v) for k, v in by_aud.items()}
    out["table"] = [{k: r[k] for k in ("alert_id", "audience", "ticker", "direction", "p", "hit", "S_h", "bucket")}
                    for r in rows]
    return out


def _metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    hits = [int(r["hit"]) for r in rows]
    probabilistic = [r for r in rows if r['p'] is not None and isfinite(r['p']) and 0 <= r['p'] <= 1]
    signed = [r['S_h'] * (1 if r['direction'] == 'up' else -1 if r['direction'] == 'down' else 0)
              for r in rows if r['S_h'] is not None and isfinite(r['S_h']) and r['direction'] in ('up', 'down', 'flat')]
    return {"n": len(rows), "hit_rate": round(sum(hits) / len(hits), 4), "hit_rate_ci": [None, None],
            'interval_qualification': 'Legacy delivery aggregates have no registered story-cluster uncertainty protocol',
            'probability_n': len(probabilistic), 'signed_return_n': len(signed),
            "brier": op.brier([r['p'] for r in probabilistic], [int(r['hit']) for r in probabilistic]) if probabilistic else None,
            'brier_no_skill': None, 'brier_constant_half_reference': op.brier([0.5] * len(probabilistic), [int(r['hit']) for r in probabilistic]) if probabilistic else None,
            'reference_qualification': 'Constant 0.5 is only a mathematical reference, not an estimated population base rate',
            "mean_signed_S": round(sum(signed) / len(signed), 4) if signed else None,
            "pm_cost": pm_cost([(r["direction"], r["outcome"]) for r in rows])}
