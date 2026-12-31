"""Experiment card on TRIAL verdicts (REVIEW_V4 I8): hypothesis, eval to run, dataset, expected cost, success
threshold, all relative to the stack profile; stored in ``experiment_cards``; the outcome is logged back (card status
and a ``feedback`` row on the insight)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.data_models import ExperimentCard, ModelBenchmark
from db.insight_models import Feedback, Insight
from db.types import new_id
from services.insights.products._common import stack_profile


def _model(insight: Insight) -> str | None:
    tf = (insight.features or {}).get("type_fields") or {}
    ai = (insight.audience_takes or {}).get("ai_team", {})
    return ai.get("model") or tf.get("model") or tf.get("product")


def _incumbent(prof: dict[str, Any], bench: str | None) -> dict[str, Any] | None:
    scored = [m for m in prof.get("models") or [] if bench and (m.get("scores") or {}).get(bench) is not None]
    return max(scored, key=lambda m: m["scores"][bench]) if scored else None


def experiment_card(insight: Insight, db: Session | None = None) -> dict[str, Any] | None:
    """A ready-to-run card for a TRIAL verdict; None otherwise. ``db`` (optional) prices the candidate model."""
    ai = (insight.audience_takes or {}).get("ai_team", {})
    if ai.get("adopt") != "trial":
        return None
    prof = stack_profile()
    ev = prof.get("eval") or {}
    bench = prof.get("primary_benchmark")
    inc = _incumbent(prof, bench)
    model = _model(insight)
    price = None
    if db is not None and model:
        q = select(ModelBenchmark.usd_per_mtok).where(ModelBenchmark.model == model,
                                                      ModelBenchmark.usd_per_mtok.is_not(None))
        if insight.available_at is not None:
            q = q.where(ModelBenchmark.available_at <= insight.available_at)
        price = db.execute(q.order_by(ModelBenchmark.available_at.desc()).limit(1)).scalar()
    inc_price = None
    if inc:
        b = prof.get("blend") or {}
        wi, wo = float(b.get("input", 3)), float(b.get("output", 1))
        inc_price = ((inc.get("usd_in") or 0) * wi + (inc.get("usd_out") or 0) * wo) / (wi + wo)
    mtok = float(ev.get("est_mtok", 25))
    margin = float(ev.get("success_margin", 2.0))
    threshold = {"benchmark": bench, "min_score": round(inc["scores"][bench] + margin, 3) if inc else None,
                 "max_usd_per_mtok": round(inc_price, 4) if inc_price is not None else
                 (prof.get("budget") or {}).get("max_usd_per_mtok"),
                 "incumbent": inc["id"] if inc else None}
    target = f"{model or 'the candidate'} vs {inc['id'] if inc else 'the current stack'}"
    return {"what": insight.claim, "model": model,
            "hypothesis": f"{target}: at least +{margin:g} on {bench} on our eval at no higher blended $/Mtok.",
            "eval_to_run": ev.get("suite", "frontier_ai_team_v1"), "dataset": ev.get("dataset"),
            "expected_cost_usd": round(mtok * (price if price is not None else inc_price or 0.0), 2)
            if (price is not None or inc_price is not None) else None,
            "cost_basis": "candidate price" if price is not None else "incumbent price (candidate unpriced)",
            "success_threshold": threshold, "how_to_try": ai.get("how_to_try"),
            "success_metric": f"score ≥ {threshold['min_score']} and $/Mtok ≤ {threshold['max_usd_per_mtok']}",
            "time_box_days": int(ev.get("time_box_days", 5)), "evidence": list(insight.evidence_ids or [])[:3]}


def open_card(db: Session, insight: Insight, *, owner: str | None = None) -> ExperimentCard | None:
    """Persist the card for a TRIAL insight (idempotent per insight)."""
    row = db.execute(select(ExperimentCard).where(ExperimentCard.insight_id == insight.id)).scalar_one_or_none()
    if row is not None:
        return row
    card = experiment_card(insight, db)
    if card is None:
        return None
    row = ExperimentCard(id=new_id("exp"), insight_id=insight.id, model=card["model"], hypothesis=card["hypothesis"],
                         eval_suite=card["eval_to_run"], dataset=card["dataset"],
                         expected_cost_usd=card["expected_cost_usd"], success_threshold=card["success_threshold"],
                         time_box_days=card["time_box_days"], owner=owner, evidence_ids=card["evidence"],
                         **({"created_at": insight.available_at} if insight.available_at else {}))
    db.add(row)
    db.flush()
    return row


def log_outcome(db: Session, card_id: str, *, score: float | None, usd_per_mtok: float | None = None,
                cost_usd: float | None = None, notes: str | None = None, at: datetime, user_id: str = "ai_team",
                status: str | None = None) -> ExperimentCard:
    """Record the result: status passed | failed from the threshold (or explicit ``status``, e.g. abandoned),
    and a feedback row on the insight so the outcome feeds the scorecard."""
    row = db.get(ExperimentCard, card_id)
    if row is None:
        raise KeyError(card_id)
    th = row.success_threshold or {}
    ok_score = score is not None and (th.get("min_score") is None or score >= th["min_score"])
    ok_cost = usd_per_mtok is None or th.get("max_usd_per_mtok") is None or usd_per_mtok <= th["max_usd_per_mtok"]
    row.status = status or ("passed" if ok_score and ok_cost else "failed")
    row.outcome = {"score": score, "usd_per_mtok": usd_per_mtok, "cost_usd": cost_usd, "notes": notes,
                   "met_score": ok_score, "met_cost": ok_cost, "at": at.isoformat()}
    row.decided_at = at
    db.add(Feedback(id=new_id("fb"), insight_id=row.insight_id, user_id=user_id, audience="ai_team",
                    vote=1 if row.status == "passed" else -1, action="acted",
                    reason=f"experiment {row.status}: score={score}, $/Mtok={usd_per_mtok}", created_at=at))
    db.flush()
    return row
