"""SLOs (HARNESS §3.8 / ARCHITECTURE §8a): freshness, pipeline lag, alert latency, verify pass rate, spend."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from db.insight_models import Alert, Insight
from db.platform_models import Connection
from db.workflow_models import StepRun, WorkflowRun

TARGETS = {"freshness_h": 24, "pipeline_lag_min": 90, "alert_latency_p95_min": 120, "verify_pass_rate": 0.98}


def _pct(vals: list[float], q: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    return round(s[int(q * (len(s) - 1))], 2)


def slos(db, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    conns = db.execute(select(Connection).where(Connection.is_enabled.is_(True), Connection.category == "source")).scalars().all()
    stale = [c.name for c in conns if c.last_success_at and (now - c.last_success_at) > timedelta(hours=TARGETS["freshness_h"])]
    last = db.execute(select(WorkflowRun).where(WorkflowRun.preset.like("%frontier.events%"),
                                                WorkflowRun.status == "succeeded").order_by(WorkflowRun.ended_at.desc())
                      .limit(1)).scalar_one_or_none()
    lag = round((now - last.ended_at).total_seconds() / 60, 1) if last and last.ended_at else None
    since = now - timedelta(days=7)
    lat = []
    for a, i in db.execute(select(Alert, Insight).join(Insight, Insight.id == Alert.insight_id)
                           .where(Alert.created_at >= since, Alert.status == "sent")).all():
        if i.available_at:
            lat.append((a.created_at - i.available_at).total_seconds() / 60)
    v = db.execute(select(StepRun).where(StepRun.step == "verify", StepRun.started_at >= since)).scalars().all()
    rates = [s.detail.get("quote_verification_rate") for s in v if s.detail.get("quote_verification_rate") is not None]
    out = {"freshness": {"stale_sources": stale, "ok": not stale},
           "pipeline_lag_min": {"value": lag, "ok": lag is not None and lag <= TARGETS["pipeline_lag_min"]},
           "alert_latency_min": {"p50": _pct(lat, 0.5), "p95": _pct(lat, 0.95),
                                 "ok": not lat or _pct(lat, 0.95) <= TARGETS["alert_latency_p95_min"]},
           "verify_pass_rate": {"value": round(sum(rates) / len(rates), 4) if rates else None,
                                "ok": not rates or sum(rates) / len(rates) >= TARGETS["verify_pass_rate"]}}
    return out
