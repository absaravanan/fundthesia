"""Scorecards per source / type / agent / prompt version: Brier, reliability, hit rate, rank IC, PM-cost matrix;
reweight clamp(1 + 0.25·t, 0.25, 2.0) (1.0 below the minimum sample), PROPOSED as trials — never applied silently."""

from __future__ import annotations

from collections import defaultdict
from math import isfinite
from typing import Any

import numpy as np
from sqlalchemy import select

from db.eval_models import Scorecard
from db.insight_models import DecisionLog, Insight
from db.types import new_id
from services.features import operators as op

PM_COST = {"false_alarm": 1.0, "miss": 3.0}  # a missed material move costs the PM more than a false alarm


def pm_cost_kind(direction: str | None, outcome: dict[str, Any]) -> str | None:
    """Classify one settled forecast for the PM-cost matrix.

    * hit → no cost.
    * the stock did not move materially (bucket flat) but we called a direction → ``false_alarm``.
    * the stock moved materially (|S_h| ≥ 0.25) and our call was the other way, or we called ``flat`` → ``miss``:
      the PM was told the wrong thing about a real move.
    """
    if type(outcome.get('hit')) is not bool or outcome['hit'] or outcome.get('abstain'):
        return None
    b = outcome.get("bucket")
    if b not in ('up', 'strong_up', 'down', 'strong_down', 'flat'):
        return None
    moved = b in ("up", "strong_up", "down", "strong_down")
    if not moved:
        return "false_alarm" if direction in ("up", "down") else None
    return "miss"


def pm_cost(records: list[tuple[str | None, dict[str, Any]]]) -> dict[str, Any]:
    counts = {"false_alarm": 0, "miss": 0}
    for direction, o in records:
        k = pm_cost_kind(direction, o)
        if k:
            counts[k] += 1
    return {"total": round(sum(PM_COST[k] * v for k, v in counts.items()), 4), **counts}


def build(db, *, period: str, propose_trials: bool = True) -> list[dict[str, Any]]:
    from services.investments.report_inputs import shared_finding_ids
    rows = db.execute(select(DecisionLog, Insight).join(Insight, Insight.id == DecisionLog.insight_id)
                      .where(DecisionLog.settled_at.is_not(None), Insight.id.in_(shared_finding_ids()))).all()
    groups: dict[tuple[str, str], list] = defaultdict(list)
    for d, i in rows:
        o = d.outcome or {}
        if (o.get('abstain') or type(o.get('hit')) is not bool or o.get('S_h') is None or not isfinite(o['S_h'])
                or d.p is None or not isfinite(d.p) or not 0 <= d.p <= 1 or d.direction not in ('up', 'down', 'flat')
                or not d.namespace.startswith('live:')
                or (i.features or {}).get('sample') or (d.forecast_context or {}).get('sample_inputs') or d.id.startswith('smp_')):
            continue
        rec = (d, o)
        groups[("type", i.type)].append(rec)
        groups[("source", (i.features or {}).get("source_tier", "?"))].append(rec)
        groups[("agent", d.source)].append(rec)
        groups[("prompt", d.prompt_ref or "single")].append(rec)
    out = []
    for (dim, key), recs in groups.items():
        p = [d.p for d, _ in recs]
        hits = [int(o["hit"]) for _, o in recs]
        signed = [o["S_h"] * (1 if d.direction == "up" else -1 if d.direction == 'down' else 0) for d, o in recs]
        t = float(np.mean(signed) / (np.std(signed, ddof=1) / np.sqrt(len(signed)))) if len(signed) > 2 and np.std(signed) else 0.0
        costs = pm_cost([(d.direction, o) for d, o in recs])
        cost = costs["total"]
        sc = {"dimension": dim, "key": key, "n": len(recs), "brier": op.brier(p, hits),
              "hit_rate": round(sum(hits) / len(hits), 4), "rank_ic": op.spearman(p, signed) if len(recs) > 2 else None,
              "pm_cost": cost, "t_stat": round(t, 3), "proposed_weight": op.reweight(t, len(recs)),
              "reliability": op.reliability(p, hits)}
        row = db.execute(select(Scorecard).where(Scorecard.dimension == dim, Scorecard.key == key,
                                                 Scorecard.period == period)).scalar_one_or_none()
        if row is None:
            row = Scorecard(id=new_id("sc"), dimension=dim, key=key, period=period)
            db.add(row)
        row.n, row.brier, row.hit_rate, row.rank_ic = sc["n"], sc["brier"], sc["hit_rate"], sc["rank_ic"]
        row.pm_cost, row.t_stat, row.proposed_weight = sc["pm_cost"], sc["t_stat"], sc["proposed_weight"]
        row.detail = {"reliability": sc["reliability"], "pm_cost": costs}
        sc["pm_cost_detail"] = costs
        if propose_trials:
            tid = propose_reweight(db, row)
            if tid:
                row.detail = {**row.detail, "trial_id": tid}
                sc["trial_id"] = tid
        out.append(sc)
    db.flush()
    return out


def propose_reweight(db, row: Scorecard) -> str | None:
    """A proposed weight different from the applied one becomes an OPEN trial (never applied silently).
    Idempotent per (dimension, key, period, proposed weight) via the trial's config hash."""
    from db.eval_models import Trial
    from db.types import sha256
    from services.evals import trials

    if row.proposed_weight is None or abs((row.proposed_weight or 1.0) - (row.weight or 1.0)) < 1e-9:
        return None
    config = {"kind": "reweight", "dimension": row.dimension, "key": row.key, "period": row.period,
              "from": row.weight or 1.0, "to": row.proposed_weight}
    existing = db.execute(select(Trial).where(Trial.config_hash == sha256(config)[:12])).scalar_one_or_none()
    if existing is not None:
        return existing.id
    t = trials.open_trial(db, hypothesis=f"reweight {row.dimension}={row.key} from {row.weight or 1.0} to {row.proposed_weight} "
                                         f"(t={row.t_stat}, n={row.n})", config=config, author="scorecard")
    return t.id
