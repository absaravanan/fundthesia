"""Trial ledger (RC22, RD-Agent loop with one change): code decides. A change is promoted only when the bootstrap
CI lower bound of the challenger beats the champion's point estimate; the trial count is reported with every
headline metric (multiple-testing denominator)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.eval_models import Trial
from db.types import new_id, now, sha256
from services.features.operators import bootstrap_ci


def open_trial(db: Session, *, hypothesis: str, config: dict[str, Any], author: str) -> Trial:
    t = Trial(id=new_id("trial"), hypothesis=hypothesis, config=config, config_hash=sha256(config)[:12], author=author)
    db.add(t)
    db.flush()
    return t


def decide(db: Session, trial: Trial, *, metric: str, champion: Sequence[float], challenger: Sequence[float],
           higher_is_better: bool = True, mode: str = "superior", margin: float = 0.0) -> Trial:
    """Bootstrap verdict, by code.

    ``mode="superior"`` (promotion of a new idea): promoted only when the challenger's CI clears the champion's mean.
    ``mode="non_inferior"`` (CI promotion gate on a routine change): promoted unless the challenger's CI lies wholly
    on the wrong side of ``champion − margin`` — i.e. the change is rejected only when it is shown to be worse."""
    import math

    if mode not in ("superior", "non_inferior") or margin < 0 or not math.isfinite(margin):
        raise ValueError("invalid promotion policy")
    a, b = list(champion), list(challenger)
    valid = bool(a and len(a) == len(b) and all(math.isfinite(x) for x in [*a, *b]))
    if valid:
        deltas = [(y - x) * (1 if higher_is_better else -1) for x, y in zip(a, b)]
        lo, hi = bootstrap_ci(deltas)
        threshold = 0.0 if mode == "superior" else -margin
        # Paired superiority/non-inferiority needs evidence on the appropriate bound.
        promoted = lo > threshold if mode == "superior" else lo >= threshold
        rejected = hi < threshold
        decision = "promoted" if promoted else "rejected" if rejected else "inconclusive"
        if len(a) < 5:
            decision = "inconclusive"
    else:
        lo = hi = None
        decision = "inconclusive"
    trial.metric = metric
    trial.champion = {"mean": round(sum(a) / len(a), 6) if a else None, "n": len(a)}
    trial.challenger = {"mean": round(sum(b) / len(b), 6) if b else None,
                        "paired_delta_ci": [lo, hi], "ci": [lo, hi], "n": len(b), "mode": mode,
                        "margin": margin, "min_samples": 5}
    trial.decision = decision
    trial.reason = ("paired event-level CI clears the declared threshold" if decision == "promoted" else
                    "paired CI shows deterioration" if decision == "rejected" else
                    "insufficient or unmatched/non-finite observations" if not valid or len(a) < 5 else
                    "paired CI crosses threshold; collect more independent events")
    trial.decided_by, trial.decided_at = "code", now()
    db.flush()
    return trial


def trial_count(db: Session) -> int:
    return db.execute(select(func.count()).select_from(Trial)).scalar_one()
