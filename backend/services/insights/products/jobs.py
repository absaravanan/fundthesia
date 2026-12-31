"""Periodic signal jobs (plane 6). Pure entry points take ``as_of`` (a replay passes the replay date); the
Procrastinate tasks pass the scheduled tick time, never ``now()``. Register by adding
``services.insights.products.jobs`` to ``infra.jobs.app.TASK_MODULES``.

* daily  (05:40 UTC): contract-ledger sync + change alerts, model benchmarks + frontier alerts, lab KPI series,
  silence signals.
* weekly (Mon 06:10 UTC): trend radar, hiring intent, card-cohort attrition.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from db.base import SessionLocal
from infra.jobs.app import app
from infra.jobs.periodic import workspace_periodic


def run_daily(as_of: datetime, *, run_id: str | None = None) -> dict[str, Any]:
    from services.insights.products import contracts, frontier, kpis, silence

    with SessionLocal() as db:
        out = {"contracts": contracts.sync(db, as_of)["alerts"], "frontier": frontier.run(db, as_of, run_id=run_id),
               "kpis": kpis.run_daily(db, as_of), "silence": silence.run(db, as_of)}
        db.commit()
    return out


def run_weekly(as_of: datetime, *, run_id: str | None = None) -> dict[str, Any]:
    from services.insights.products import cohort, hiring, kpis, trends

    with SessionLocal() as db:
        labs = kpis.labs(db)
        out = {"trends": trends.run(db, as_of, run_id=run_id), "hiring": hiring.run(db, as_of, labs),
               "attrition": {lab: cohort.run(db, lab, as_of) for lab in labs}}
        db.commit()
    return out


def _tick(timestamp: int) -> datetime:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc)


@app.periodic(cron="40 5 * * *", periodic_id="signals-daily")
@app.task(name="signals.daily", queue="ml", queueing_lock="signals.daily")
@workspace_periodic("signals.daily")
async def signals_daily(timestamp: int) -> dict[str, Any]:
    res = await asyncio.to_thread(run_daily, _tick(timestamp))
    return {k: (len(v) if isinstance(v, list) else v) for k, v in res.items() if k != "frontier"}


@app.periodic(cron="10 6 * * 1", periodic_id="signals-weekly")
@app.task(name="signals.weekly", queue="ml", queueing_lock="signals.weekly")
@workspace_periodic("signals.weekly")
async def signals_weekly(timestamp: int) -> dict[str, Any]:
    res = await asyncio.to_thread(run_weekly, _tick(timestamp))
    return {"trends": res["trends"]["fired"], "hiring": len(res["hiring"]),
            "attrition": sum(len(v) for v in res["attrition"].values())}


# ---- routing of signal alerts (outbox topic ``signal_alert``) ------------------------------------------------

SIGNAL_AUDIENCE = {"contract_change": "investment", "frontier_entered": "ai_team", "dominates_stack": "ai_team"}


def route_signal_alert(db, payload: dict[str, Any]) -> str | None:
    """Deliver a signal change record to its audience inbox (and Apprise channels via the notifier's fan-out).
    Deduped on the record so an outbox retry never sends twice."""
    from infra.notifications import notify

    kind = payload.get("kind", "signal")
    audience = SIGNAL_AUDIENCE.get(kind, "ops")
    key = "|".join(str(payload.get(k, "")) for k in ("kind", "insight_id", "model", "stack_model", "lab",
                                                       "counterparty", "status", "benchmark"))
    return notify(payload.get("text") or kind, payload.get("text") or "", kind="alert", severity="info",
                  data={k: v for k, v in payload.items() if k != "text"}, audience=audience,
                  source_kind="signal", source_ref=payload.get("insight_id") or payload.get("model"),
                  source_name=kind, dedupe_key=f"signal:{key}"[:250], db=db)


def _subscribe() -> None:
    from infra import outbox
    from services.insights.products._common import SIGNAL_TOPIC

    outbox.subscribe(SIGNAL_TOPIC, route_signal_alert)


_subscribe()
