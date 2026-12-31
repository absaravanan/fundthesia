"""Schedules page: next fire, last status, success rate, p95, cost, missed fires, DLQ; run-now / pause / resume."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from api.common import operator
from db.base import SessionLocal
from db.platform_models import DeadLetter, Schedule, ScheduleRun
from services.auth import Principal, current_principal

router = APIRouter(prefix="/system/schedules", tags=["system"])


def health(db, s: Schedule) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=7)
    runs = db.execute(select(ScheduleRun).where(ScheduleRun.schedule_id == s.schedule_id,
                                                ScheduleRun.created_at >= since)).scalars().all()
    done = [r for r in runs if r.status in ("succeeded", "failed", "dead")]
    durs = sorted(r.duration_ms for r in done if r.duration_ms)
    p95 = durs[int(0.95 * (len(durs) - 1))] if durs else None
    missed = 0
    if s.is_active and s.next_run_at and s.next_run_at < datetime.now(timezone.utc) - timedelta(minutes=10):
        missed = 1
    return {"id": s.schedule_id, "name": s.name, "cron": s.cron, "target": f"{s.target_kind}:{s.target}",
            "active": s.is_active, "next_fire": str(s.next_run_at), "last_status": s.last_status,
            "success_rate": round(sum(r.status == "succeeded" for r in done) / len(done), 3) if done else None,
            "p95_ms": p95, "cost_7d": round(sum(r.cost_usd or 0 for r in runs), 4), "missed_fires": missed,
            "consecutive_failures": s.consecutive_failures}


@router.get("")
def list_schedules(p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        return [health(db, s) for s in db.execute(select(Schedule)).scalars() if not (s.meta or {}).get("management_archived")]


@router.get("/dlq")
def dlq(limit: int = 50, p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        rows = db.execute(select(DeadLetter).order_by(DeadLetter.last_failed_at.desc()).limit(limit)).scalars().all()
        return [{"id": r.dead_letter_id, "source": f"{r.source_kind}:{r.source_ref}",
                 "error": f"{r.error_class or 'error'}: {r.error_message or ''}"[:300], "attempts": r.attempts,
                 "status": r.status, "at": str(r.last_failed_at)} for r in rows]


@router.post("/{schedule_id}/run-now")
async def run_now(schedule_id: str, p: Principal = Depends(operator)) -> dict:
    from infra.scheduler.service import run_now as rn

    try:
        return {"run_id": await rn(schedule_id, user_id=p.user_id)}
    except KeyError:
        raise HTTPException(404, "Schedule not found")


@router.get("/runs/{run_id}")
def schedule_run(run_id: str, p: Principal = Depends(current_principal)) -> dict:
    with SessionLocal() as db:
        run = db.get(ScheduleRun, run_id)
        if run is None:
            raise HTTPException(404, "Schedule run not found")
        return {key: getattr(run, key) for key in ("run_id", "schedule_id", "status", "started_at", "finished_at",
                                                  "cost_usd", "result", "error", "workflow_run_id")}


@router.post('/runs/{run_id}/cancel')
def cancel_run(run_id: str, p: Principal = Depends(operator)) -> dict:
    with SessionLocal() as db:
        run = db.get(ScheduleRun, run_id, with_for_update=True)
        schedule = db.get(Schedule, run.schedule_id) if run else None
        if run is None or schedule is None or (schedule.target_kind == 'agent' and schedule.owner_user_id != p.user_id):
            raise HTTPException(404, 'Schedule run not found')
        if run.status in ('succeeded', 'failed', 'dead', 'cancelled', 'skipped'):
            return {'run_id': run_id, 'status': run.status, 'cancel_requested': False}
        run.status = 'cancelled' if run.status == 'queued' else 'cancel_requested'
        run.trace = [*(run.trace or []), {'step': 'cancel_requested', 'user_id': p.user_id}]
        db.commit()
        return {'run_id': run_id, 'status': run.status, 'cancel_requested': True,
            'qualification': 'In-flight provider requests may still incur cost; completed actions are retained.'}


@router.post("/{schedule_id}/{action}")
def pause_resume(schedule_id: str, action: str, p: Principal = Depends(operator)) -> dict:
    from infra.scheduler.service import set_active

    if action not in ("pause", "resume"):
        raise HTTPException(404)
    with SessionLocal() as db:
        s = db.get(Schedule, schedule_id)
        if s is None:
            raise HTTPException(404)
        if action == "resume" and (s.meta or {}).get("management_archived"):
            raise HTTPException(409, "Restore the archived automation before resuming it")
        set_active(db, s, action == "resume")
        db.commit()
    return {"id": schedule_id, "active": action == "resume"}
