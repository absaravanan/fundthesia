"""Health endpoints' data and the watchdog (P7)."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from db.base import SessionLocal
from db.platform_models import (
    Connection,
    DeadLetter,
    JobIdempotency,
    PlatformAlert,
    RawItem,
    Schedule,
)

FAILURE_THRESHOLD = int(os.getenv("WATCHDOG_FAILURE_THRESHOLD", "3"))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def schedule_health(row: Schedule, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    nxt = _aware(row.next_run_at)
    overdue = bool(row.is_active and nxt and now - nxt > timedelta(minutes=10))
    state = "paused"
    if row.is_active:
        if (row.consecutive_failures or 0) >= FAILURE_THRESHOLD:
            state = "failing"
        elif overdue:
            state = "overdue"
        elif row.last_status in ("failed", "dead"):
            state = "degraded"
        else:
            state = "healthy"
    return {
        "schedule_id": row.schedule_id,
        "state": state,
        "is_active": row.is_active,
        "last_status": row.last_status,
        "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
        "last_success_at": row.last_success_at.isoformat() if row.last_success_at else None,
        "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
        "consecutive_failures": row.consecutive_failures or 0,
        "overdue": overdue,
    }


def _open_alert(db, kind: str, ref: str, message: str, details: dict[str, Any], severity: str = "warning") -> bool:
    existing = (
        db.query(PlatformAlert)
        .filter(PlatformAlert.kind == kind, PlatformAlert.ref == ref, PlatformAlert.resolved_at.is_(None))
        .first()
    )
    if existing:
        existing.details = details
        existing.message = message
        return False
    alert_id = str(uuid.uuid4())
    db.add(PlatformAlert(alert_id=alert_id, kind=kind, ref=ref, severity=severity, message=message, details=details))
    from infra.notifications import notify

    notify(
        message,
        _alert_body(kind, details),
        kind="alert",
        severity="critical" if severity == "error" else "warning",
        audience="admins",
        source_kind="system",
        source_ref=ref,
        source_name="Platform watchdog",
        schedule_id=ref if kind.startswith("schedule") else None,
        data={"links": [{"label": "Open Connectors" if "connection" in kind or kind == "source_quiet" else "Open Schedules",
                         "url": "#/admin/connectors" if "connection" in kind or kind == "source_quiet" else "#/admin/schedules"}]},
        dedupe_key=f"alert:{alert_id}",
        db=db,
    )
    return True


def _alert_body(kind: str, details: dict[str, Any]) -> str:
    rows = [f"- **{k.replace('_', ' ')}**: {v}" for k, v in details.items() if v not in (None, "", [])
            and k not in ("schedule_id", "connection_id")]
    hint = {
        "schedule_failing": "Check the run history for the error, then fix and use Run now.",
        "schedule_overdue": "The worker may be down: check the worker container.",
        "connection_failing": "Test the connection; credentials or the source may have changed.",
        "source_quiet": "The source may have changed layout or stopped publishing.",
    }.get(kind, "")
    return "\n".join(rows + ([f"\n{hint}"] if hint else []))


def _resolve(db, kind: str, ref: str) -> None:
    db.query(PlatformAlert).filter(
        PlatformAlert.kind == kind, PlatformAlert.ref == ref, PlatformAlert.resolved_at.is_(None)
    ).update({"resolved_at": utcnow()})


def run_watchdog(now: datetime | None = None) -> dict[str, Any]:
    from infra.connectors.runtime import connection_health

    now = now or utcnow()
    opened = 0
    db = SessionLocal()
    try:
        for s in db.query(Schedule).filter(Schedule.is_active.is_(True)):
            h = schedule_health(s, now)
            if h["state"] == "failing":
                opened += _open_alert(
                    db, "schedule_failing", s.schedule_id,
                    f"Schedule '{s.name}' failed {s.consecutive_failures} times in a row", h, "error",
                )
            else:
                _resolve(db, "schedule_failing", s.schedule_id)
            if h["overdue"]:
                opened += _open_alert(db, "schedule_overdue", s.schedule_id, f"Schedule '{s.name}' is overdue (worker down?)", h)
            else:
                _resolve(db, "schedule_overdue", s.schedule_id)
        for c in db.query(Connection).filter(Connection.is_enabled.is_(True), Connection.category != "mcp"):
            h = connection_health(c, now)
            if (c.consecutive_failures or 0) >= FAILURE_THRESHOLD:
                opened += _open_alert(
                    db, "connection_failing", c.connection_id,
                    f"Connection '{c.name}' failed {c.consecutive_failures} syncs in a row", h, "error",
                )
            else:
                _resolve(db, "connection_failing", c.connection_id)
            if h["quiet"]:
                opened += _open_alert(
                    db, "source_quiet", c.connection_id,
                    f"No new items from '{c.name}' for more than {c.quiet_after_hours}h", h,
                )
            else:
                _resolve(db, "source_quiet", c.connection_id)
        db.commit()
    finally:
        db.close()
    return {"alerts_opened": opened}


def prune(keep_jobs_days: int = 14, keep_raw_days: int = 180) -> dict[str, int]:
    now = utcnow()
    db = SessionLocal()
    try:
        idem = db.query(JobIdempotency).filter(JobIdempotency.expires_at < now).delete()
        raw = db.query(RawItem).filter(RawItem.fetched_at < now - timedelta(days=keep_raw_days)).delete()
        dl = db.query(DeadLetter).filter(
            DeadLetter.status.in_(["resolved", "discarded"]),
            DeadLetter.last_failed_at < now - timedelta(days=90),
        ).delete(synchronize_session=False)
        jobs = 0
        try:
            res = db.execute(
                text(
                    "delete from procrastinate_jobs where status in ('succeeded','failed','cancelled','aborted') "
                    "and id in (select job_id from procrastinate_events group by job_id "
                    "having max(at) < now() - make_interval(days => :d))"
                ),
                {"d": keep_jobs_days},
            )
            jobs = res.rowcount or 0
        except Exception:
            db.rollback()
        db.commit()
        return {"idempotency_keys": idem, "raw_items": raw, "dead_letters": dl, "jobs": jobs}
    finally:
        db.close()


def summary() -> dict[str, Any]:
    db = SessionLocal()
    try:
        schedules = [schedule_health(s) for s in db.query(Schedule).all()]
        from infra.connectors.runtime import connection_health

        connections = [connection_health(c) for c in db.query(Connection).filter(Connection.category != "mcp")]
        alerts = [
            {
                "alert_id": a.alert_id, "kind": a.kind, "ref": a.ref, "severity": a.severity,
                "message": a.message, "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in db.query(PlatformAlert).filter(PlatformAlert.resolved_at.is_(None)).order_by(PlatformAlert.created_at.desc()).limit(100)
        ]
        open_dl = db.query(DeadLetter).filter(DeadLetter.status == "open").count()
        worker = None
        try:
            row = db.execute(
                text("select max(last_heartbeat) from procrastinate_workers")
            ).scalar()
            worker = {"last_heartbeat": row.isoformat() if row else None,
                      "alive": bool(row and utcnow() - _aware(row) < timedelta(minutes=2))}
        except Exception:
            db.rollback()
        return {
            "schedules": schedules,
            "connections": connections,
            "alerts": alerts,
            "open_dead_letters": open_dl,
            "worker": worker,
        }
    finally:
        db.close()
