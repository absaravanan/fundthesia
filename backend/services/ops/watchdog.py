"""Watchdog rules → the ``ops`` audience: N consecutive failures, timeout, missed fire, silent source, budget trip.
Each finding is a deduped Inbox notification (one per rule/target/day)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from db.base import SessionLocal
from db.llm_models import BudgetEvent
from db.platform_models import Connection, Schedule, ScheduleRun

MAX_FAILURES = 3
DEFAULT_TIMEOUT_S = int(os.getenv("WATCHDOG_DEFAULT_TIMEOUT_S", "3600"))


def timeout_for(s: Schedule) -> int:
    """Per-schedule timeout: ``meta.timeout_s`` (set where a schedule is registered) → the ``timeout_s`` column →
    the env default. The watchdog fires when a run of that schedule has been ``running`` longer than this."""
    meta = s.meta or {}
    for v in (meta.get("timeout_s"), meta.get("timeout"), s.timeout_s):
        try:
            if v:
                return int(v)
        except (TypeError, ValueError):
            continue
    return DEFAULT_TIMEOUT_S


def findings(db, now: datetime) -> list[dict[str, Any]]:
    out = []
    for s in db.execute(select(Schedule).where(Schedule.is_active.is_(True))).scalars():
        if s.consecutive_failures >= MAX_FAILURES:
            out.append({"rule": "consecutive_failures", "target": s.schedule_id, "detail": f"{s.name}: {s.consecutive_failures} failures"})
        if s.next_run_at and s.next_run_at < now - timedelta(minutes=30):
            out.append({"rule": "missed_fire", "target": s.schedule_id, "detail": f"{s.name} overdue since {s.next_run_at}"})
        limit = timeout_for(s)
        for r in db.execute(select(ScheduleRun).where(ScheduleRun.schedule_id == s.schedule_id,
                                                      ScheduleRun.status == "running",
                                                      ScheduleRun.started_at < now - timedelta(seconds=limit))).scalars():
            out.append({"rule": "timeout", "target": s.schedule_id,
                        "detail": f"{s.name}: run {r.run_id} running since {r.started_at} (> {limit}s)"})
        if s.last_status == "dead" and "timeout" in str(s.meta).lower():
            out.append({"rule": "timeout", "target": s.schedule_id, "detail": f"{s.name}: last run died on timeout"})
    for c in db.execute(select(Connection).where(Connection.is_enabled.is_(True), Connection.quiet_after_hours.is_not(None))
                        ).scalars():
        if c.last_item_at and now - c.last_item_at > timedelta(hours=c.quiet_after_hours):
            out.append({"rule": "silent_source", "target": c.connection_id, "detail": f"{c.name} quiet since {c.last_item_at}"})
    for e in db.execute(select(BudgetEvent).where(BudgetEvent.ts >= now - timedelta(hours=1))).scalars():
        out.append({"rule": "budget_trip", "target": f"{e.scope}:{e.scope_key}", "detail": f"{e.action} at ${e.spent_usd:.2f}/{e.cap_usd}"})
    from services.ops import heartbeat

    out.extend(heartbeat.findings(db, now))
    return out


def run(now: datetime | None = None) -> dict[str, Any]:
    from infra.notifications import notify

    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        found = findings(db, now)
        for f in found:
            notify(f"[ops] {f['rule']}: {f['target']}", f["detail"], kind="failure", severity="critical", audience="ops",
                   source_kind="watchdog", dedupe_key=f"wd:{f['rule']}:{f['target']}:{now.date()}", db=db)
        from services.llm.usage import send_budget_alerts
        usage_alerts = send_budget_alerts(db, now)
        db.commit()
    return {"findings": len(found), "usage_alerts": usage_alerts}
