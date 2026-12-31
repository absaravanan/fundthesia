"""Scheduler v2 service: CRUD validation, the tick, run execution."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.base import SessionLocal
from db.platform_models import Connection, Schedule, ScheduleRun
from infra.jobs.policy import JobPolicy
from infra.scheduler.cron import CATCHUP_POLICIES, CronError, next_fire, normalize_cron, plan_fires, resolve_tz
from infra.scheduler.pipelines import RunContext, get_pipeline

logger = logging.getLogger(__name__)

TARGET_KINDS = ("pipeline", "agent", "connector")
CONTEXT_MODES = ("fresh", "continue")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-") or "schedule"


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class ScheduleValidationError(ValueError):
    pass


def validate_schedule_fields(data: dict[str, Any], db: Session | None = None) -> dict[str, Any]:
    """Normalise + validate a create/update payload. Raises ScheduleValidationError."""
    out = dict(data)
    if "cron" in out:
        try:
            out["cron"] = normalize_cron(out["cron"])
        except CronError as exc:
            raise ScheduleValidationError(str(exc)) from exc
    if "timezone" in out:
        try:
            resolve_tz(out["timezone"])
        except CronError as exc:
            raise ScheduleValidationError(str(exc)) from exc
    if "catchup" in out and out["catchup"] not in CATCHUP_POLICIES:
        raise ScheduleValidationError(f"catchup must be one of {CATCHUP_POLICIES}")
    if "context_mode" in out and out["context_mode"] not in CONTEXT_MODES:
        raise ScheduleValidationError(f"context_mode must be one of {CONTEXT_MODES}")
    for key, lo, hi in (("max_concurrency", 1, 50), ("timeout_s", 10, 86400), ("retry_max", 0, 20), ("retry_backoff_s", 1, 86400)):
        if key in out and out[key] is not None and not (lo <= int(out[key]) <= hi):
            raise ScheduleValidationError(f"{key} must be between {lo} and {hi}")
    kind = out.get("target_kind")
    if kind is not None:
        if kind not in TARGET_KINDS:
            raise ScheduleValidationError(f"target_kind must be one of {TARGET_KINDS}")
        target = (out.get("target") or "").strip()
        if not target:
            raise ScheduleValidationError("target is required")
        args = out.get("target_args") or {}
        if kind == "pipeline":
            try:
                get_pipeline(target)
            except KeyError as exc:
                raise ScheduleValidationError(str(exc)) from exc
        elif kind == "agent":
            if not (args.get("prompt_template") or "").strip():
                raise ScheduleValidationError("target_args.prompt_template is required for agent schedules")
            from services.investments.agent_schedules import validate
            try:
                body = validate(target, args)
                if body.trigger_topics and int(out.get('max_concurrency', 1)) != 1:
                    raise ValueError('Event-triggered supervisor schedules require max_concurrency=1')
            except (ValueError, PermissionError) as exc:
                raise ScheduleValidationError(str(exc)) from exc
        elif kind == "connector" and db is not None:
            if db.get(Connection, target) is None:
                raise ScheduleValidationError(f"Unknown connection '{target}'")
    return out


def compute_initial_next_run(row: Schedule, now: datetime | None = None) -> None:
    now = now or utcnow()
    row.next_run_at = next_fire(row.cron, row.timezone, now)
    row.last_fire_at = None
    meta = dict(row.meta or {})
    meta["anchor_at"] = now.isoformat()
    row.meta = meta


def _anchor(row: Schedule) -> datetime:
    raw = (row.meta or {}).get("anchor_at")
    if raw:
        try:
            dt = datetime.fromisoformat(raw)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    created = row.created_at or utcnow()
    return created if created.tzinfo else created.replace(tzinfo=timezone.utc)


def policy_for(row: Schedule) -> JobPolicy:
    return JobPolicy(
        max_retries=int(row.retry_max or 0),
        backoff_base_s=float(row.retry_backoff_s or 30),
        timeout_s=float(row.timeout_s or 900),
    )


def queue_for(row: Schedule) -> str:
    if row.target_kind == "connector":
        return "connectors"
    if row.target_kind == "agent":
        return "default"
    try:
        return get_pipeline(row.target).queue
    except KeyError:
        return "default"


# ---------------------------------------------------------------------------
# Tick: find due schedules, create runs, defer jobs
# ---------------------------------------------------------------------------


def _plan_due(now: datetime, limit: int) -> list[dict[str, Any]]:
    """Lock due schedules, create run rows, advance next_run_at. Returns runs to defer."""
    to_defer: list[dict[str, Any]] = []
    db = SessionLocal()
    try:
        rows = (
            db.query(Schedule)
            .filter(Schedule.is_active.is_(True), Schedule.next_run_at <= now)
            .order_by(Schedule.next_run_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .all()
        )
        for row in rows:
            try:
                plan = plan_fires(
                    cron=row.cron, tz=row.timezone, catchup=row.catchup,
                    last_fire_at=row.last_fire_at, anchor=_anchor(row), now=now,
                )
            except CronError as exc:
                logger.error("Schedule %s has an invalid cron, pausing: %s", row.schedule_id, exc)
                row.is_active = False
                row.last_status = "invalid"
                continue
            for fire, trigger in plan.fires:
                run_id = str(uuid.uuid4())
                res = db.execute(
                    insert(ScheduleRun)
                    .values(run_id=run_id, schedule_id=row.schedule_id, trigger=trigger, scheduled_for=fire, status="queued")
                    .on_conflict_do_nothing(constraint="uq_schedule_runs_fire")
                    .returning(ScheduleRun.run_id)
                )
                if res.scalar() is not None:
                    to_defer.append(_defer_spec(row, run_id))
            for fire in plan.skipped[-20:]:
                db.execute(
                    insert(ScheduleRun)
                    .values(
                        run_id=str(uuid.uuid4()), schedule_id=row.schedule_id, trigger="cron",
                        scheduled_for=fire, status="skipped", error="missed (catchup policy)",
                        finished_at=now,
                    )
                    .on_conflict_do_nothing(constraint="uq_schedule_runs_fire")
                )
            row.last_fire_at = plan.last_fire_at or row.last_fire_at
            row.next_run_at = plan.next_run_at
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return to_defer


def _defer_spec(row: Schedule, run_id: str) -> dict[str, Any]:
    from infra.jobs.execution import capture_execution
    from infra.workspace import current_scope, workspace_scope

    actor = current_scope().user_id or row.owner_user_id
    with workspace_scope(row.workspace_id, actor):
        execution = capture_execution()
    return {
        "execution": execution,
        "run_id": run_id,
        "schedule_id": row.schedule_id,
        "queue": queue_for(row),
        "policy": policy_for(row).to_kwargs(),
        "lock": f"workspace:{row.workspace_id}:schedule:{row.schedule_id}" if (row.max_concurrency or 1) == 1 else None,
    }


async def defer_run(spec: dict[str, Any]) -> int | None:
    from infra.jobs.app import ensure_open
    from infra.jobs.execution import EXECUTION_KWARG
    from infra.jobs.policy import POLICY_KWARG
    from infra.scheduler.tasks import execute_schedule_run

    await ensure_open()
    options: dict[str, Any] = {"queue": spec["queue"]}
    if spec.get("lock"):
        options["lock"] = spec["lock"]
    job_id = await execute_schedule_run.configure(**options).defer_async(
        run_id=spec["run_id"], **{POLICY_KWARG: spec["policy"], EXECUTION_KWARG: spec["execution"]}
    )

    def _save():
        db = SessionLocal()
        try:
            run = db.get(ScheduleRun, spec["run_id"])
            if run is not None:
                run.job_id = job_id
                db.commit()
        finally:
            db.close()

    await asyncio.to_thread(_save)
    return job_id


async def tick(now: datetime | None = None, limit: int = 100) -> dict[str, int]:
    now = now or utcnow()
    specs = await asyncio.to_thread(_plan_due, now, limit)
    deferred = 0
    for spec in specs:
        try:
            await defer_run(spec)
            deferred += 1
        except Exception:
            logger.exception("Could not defer schedule run %s", spec["run_id"])
            await asyncio.to_thread(_mark_run, spec["run_id"], status="failed", error="could not enqueue")
    return {"deferred": deferred}


async def run_now(schedule_id: str, *, user_id: str | None = None) -> str:
    import os
    def _create():
        db = SessionLocal()
        try:
            row = db.get(Schedule, schedule_id)
            if row is None:
                raise KeyError(schedule_id)
            run_id = str(uuid.uuid4())
            db.add(
                ScheduleRun(
                    run_id=run_id, schedule_id=schedule_id, trigger="manual",
                    scheduled_for=utcnow(), status="queued",
                    trace=[{"at": utcnow().isoformat(), "step": "manual", "user_id": user_id}],
                )
            )
            db.commit()
            spec = _defer_spec(row, run_id)
            if os.getenv("INTERACTIVE_QUEUE"):
                spec["queue"] = os.environ["INTERACTIVE_QUEUE"]
            return spec
        finally:
            db.close()

    spec = await asyncio.to_thread(_create)
    try:
        await defer_run(spec)
    except Exception:
        await asyncio.to_thread(_mark_run, spec["run_id"], status="failed", error="could not enqueue", finished_at=utcnow())
        raise
    return spec["run_id"]


def set_active(db: Session, row: Schedule, active: bool) -> Schedule:
    row.is_active = active
    if active:
        # Resume: never replay fires from the paused period beyond the catchup rule's view.
        now = utcnow()
        meta = dict(row.meta or {})
        meta["anchor_at"] = now.isoformat()
        row.meta = meta
        row.last_fire_at = None
        row.next_run_at = next_fire(row.cron, row.timezone, now)
    db.commit()
    db.refresh(row)
    return row


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def _mark_run(run_id: str, **values: Any) -> None:
    db = SessionLocal()
    try:
        run = db.get(ScheduleRun, run_id)
        if run is None:
            return
        for k, v in values.items():
            setattr(run, k, v)
        db.commit()
    finally:
        db.close()


def _load_for_run(run_id: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    db = SessionLocal()
    try:
        run = db.get(ScheduleRun, run_id)
        if run is None:
            return None
        row = db.get(Schedule, run.schedule_id)
        if row is None:
            return None
        sched = {c.name: getattr(row, c.name) for c in Schedule.__table__.columns}
        r = {c.name: getattr(run, c.name) for c in ScheduleRun.__table__.columns}
        return sched, r
    finally:
        db.close()


def _running_count(schedule_id: str, exclude_run: str) -> int:
    db = SessionLocal()
    try:
        return (
            db.query(ScheduleRun)
            .filter(ScheduleRun.schedule_id == schedule_id, ScheduleRun.status == "running", ScheduleRun.run_id != exclude_run)
            .count()
        )
    finally:
        db.close()


def render_prompt(template: str, variables: dict[str, Any]) -> str:
    """``{name}`` placeholders; unknown names are left as-is."""
    def repl(m: re.Match) -> str:
        key = m.group(1)
        return str(variables[key]) if key in variables else m.group(0)

    return re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", repl, template)


def _usage_from_messages(messages: Any) -> tuple[int, int]:
    tin = tout = 0
    for m in messages or []:
        usage = None
        if isinstance(m, dict):
            usage = m.get("usage_metadata") or (m.get("response_metadata") or {}).get("usage")
        else:
            usage = getattr(m, "usage_metadata", None)
        if isinstance(usage, dict):
            tin += int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
            tout += int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
    return tin, tout


async def _execute_target(sched: dict[str, Any], run: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    kind = sched["target_kind"]
    args = dict(sched.get("target_args") or {})
    if kind == "pipeline":
        spec = get_pipeline(sched["target"])
        ctx.log("pipeline.start", pipeline=spec.name)
        result = await spec.func(ctx, **args)
        return result if isinstance(result, dict) else {"result": result}

    if kind == "connector":
        from infra.connectors.runtime import sync_connection

        ctx.log("connector.sync", connection_id=sched["target"])
        return await sync_connection(
            sched["target"],
            trigger="schedule",
            schedule_run_id=run["run_id"],
            streams=args.get("streams") or None,
            backfill_days=args.get("backfill_days"),
            max_records=args.get("max_records"),
        )

    if kind == "agent":
        from services.investments.agent_schedules import execute
        return await execute(sched, run)
    raise ValueError(f"Unknown target_kind {kind}")


def _finish(sched_id: str, run_id: str, status: str, *, started: float, result: dict | None, error: str | None,
            trace: list, attempt: int) -> None:
    now = utcnow()
    db = SessionLocal()
    try:
        run = db.get(ScheduleRun, run_id)
        row = db.get(Schedule, sched_id)
        run.status = status
        run.finished_at = now
        run.duration_ms = int((time.monotonic() - started) * 1000)
        run.error = error[:10000] if error else None
        run.attempt = attempt
        run.trace = list(run.trace or []) + trace
        if result is not None:
            run.result = _json_safe(result)
            run.artifacts = _json_safe(result.get("artifacts") or [])
            run.tokens_in = result.get("tokens_in")
            run.tokens_out = result.get("tokens_out")
            run.cost_usd = result.get("cost_usd")
        if row is not None and status != "retrying":
            row.last_run_at = now
            row.last_status = status
            if status == "succeeded":
                row.last_success_at = now
                row.consecutive_failures = 0
            elif status in ("failed", "dead"):
                row.consecutive_failures = (row.consecutive_failures or 0) + 1
        db.commit()
    finally:
        db.close()


def _json_safe(value: Any) -> Any:
    import json

    return json.loads(json.dumps(value, default=str))


class ConcurrencyLimited(Exception):
    """Schedule is at max_concurrency; the job retries shortly."""


class ScheduleCancelled(Exception):
    """A human cancelled this execution through the owned run endpoint."""


async def _cancellable_target(sched, run, ctx):
    async def watch():
        while True:
            await asyncio.sleep(0.5)
            loaded = await asyncio.to_thread(_load_for_run, run['run_id'])
            if loaded is None or loaded[1]['status'] in ('cancel_requested', 'cancelled'):
                return

    work = asyncio.create_task(_execute_target(sched, run, ctx))
    cancellation = asyncio.create_task(watch())
    try:
        done, _ = await asyncio.wait((work, cancellation), return_when=asyncio.FIRST_COMPLETED)
        if cancellation in done:
            raise ScheduleCancelled('Scheduled execution stopped by its owner')
        return await work
    finally:
        for task in (work, cancellation):
            if not task.done():
                task.cancel()
        await asyncio.gather(work, cancellation, return_exceptions=True)


async def execute_run(run_id: str, *, attempts_done: int, policy: JobPolicy) -> dict[str, Any]:
    """Run one schedule fire. Raises on failure so the job runtime can retry."""
    from infra.jobs.policy import should_retry
    from infra.jobs.runtime import record_dead_letter

    loaded = await asyncio.to_thread(_load_for_run, run_id)
    if loaded is None:
        logger.warning("Schedule run %s vanished; nothing to do", run_id)
        return {"skipped": "missing"}
    sched, run = loaded
    if run["status"] in ("succeeded", "cancelled", "skipped"):
        return {"skipped": run["status"]}
    if run['status'] == 'cancel_requested':
        await asyncio.to_thread(_mark_run, run_id, status='cancelled', finished_at=utcnow())
        return {'skipped': 'cancelled'}
    if run["trigger"] != "manual" and not sched["is_active"]:
        await asyncio.to_thread(_mark_run, run_id, status="cancelled", error="schedule paused", finished_at=utcnow())
        return {"skipped": "paused"}
    if (sched.get("max_concurrency") or 1) > 1:
        if await asyncio.to_thread(_running_count, sched["schedule_id"], run_id) >= sched["max_concurrency"]:
            raise ConcurrencyLimited(f"{sched['name']} at max_concurrency={sched['max_concurrency']}")

    started = time.monotonic()
    attempt = attempts_done + 1
    await asyncio.to_thread(_mark_run, run_id, status="running", started_at=utcnow(), attempt=attempt, error=None)
    ctx = RunContext(
        schedule_id=sched["schedule_id"],
        run_id=run_id,
        scheduled_for=run["scheduled_for"],
        trigger=run["trigger"],
        last_success_at=sched.get("last_success_at"),
    )
    from infra.notifications import notification_context

    notify_cfg = notify_settings(sched)
    notif_token = notification_context.set(
        {
            "schedule_id": sched["schedule_id"],
            "run_id": run_id,
            "schedule_name": sched["name"],
            "audience": notify_cfg["audience"],
            "user_id": notify_cfg["user_id"],
        }
    )
    try:
        if policy.timeout_s:
            result = await asyncio.wait_for(_cancellable_target(sched, run, ctx), timeout=policy.timeout_s)
        else:
            result = await _cancellable_target(sched, run, ctx)
    except ScheduleCancelled as exc:
        notification_context.reset(notif_token)
        await asyncio.to_thread(_finish, sched['schedule_id'], run_id, 'cancelled',
            started=started, result=None, error=str(exc), trace=ctx.trace, attempt=attempt)
        return {'run_id': run_id, 'status': 'cancelled'}
    except Exception as exc:
        notification_context.reset(notif_token)
        if isinstance(exc, asyncio.TimeoutError):
            err = f"Timed out after {policy.timeout_s:.0f}s"
        else:
            err = f"{type(exc).__name__}: {exc}"
        retry = should_retry(policy, exc, attempts_done)
        status = "retrying" if retry else "dead"
        ctx.log("error", error=err, will_retry=retry)
        await asyncio.to_thread(
            _finish, sched["schedule_id"], run_id, status,
            started=started, result=None, error=err, trace=ctx.trace, attempt=attempt,
        )
        if not retry:
            await asyncio.to_thread(
                record_dead_letter,
                source_kind="job",
                source_ref=f"schedule:{sched['schedule_id']}",
                external_id=run_id,
                payload={"schedule": sched["name"], "run_id": run_id, "target": sched["target"]},
                error=err,
                attempts=attempt,
            )
            await asyncio.to_thread(post_run_notification, sched, run_id, "dead", None, err)
        raise
    notification_context.reset(notif_token)
    await asyncio.to_thread(
        _finish, sched["schedule_id"], run_id, "succeeded",
        started=started, result=result, error=None, trace=ctx.trace, attempt=attempt,
    )
    await asyncio.to_thread(post_run_notification, sched, run_id, "succeeded", result, None)
    return {"run_id": run_id, "status": "succeeded"}


# ---------------------------------------------------------------------------
# Notifications (Inbox)
# ---------------------------------------------------------------------------

NEGATIVE_FINDINGS_PATTERNS = (
    "no findings",
    "nothing to report",
    "nothing new",
    "no issues found",
    "no issue found",
    "all clear",
    "no action needed",
    "no anomalies detected",
    "no changes",
)


def notify_settings(sched: dict[str, Any]) -> dict[str, Any]:
    """Resolve a schedule's ``notify`` config with defaults.

    ``on_success``: never | findings | always (agents default to findings,
    pipelines and syncs to never); ``on_failure``: bool (default true);
    ``audience``: who sees broadcasts (default "admins"); ``user_id``: a person.
    """
    cfg = dict(sched.get("notify") or {})
    default_success = "findings" if sched.get("target_kind") == "agent" else "never"
    on_success = cfg.get("on_success") or default_success
    if on_success not in ("never", "findings", "always"):
        on_success = default_success
    user_id = cfg.get("user_id") or None
    return {
        "on_success": on_success,
        "on_failure": cfg.get("on_failure", True) is not False,
        "audience": None if user_id else (cfg.get("audience") or "admins"),
        "user_id": user_id,
    }


def has_findings(result: dict[str, Any] | None, summary: str) -> bool:
    explicit = (result or {}).get("has_findings")
    if isinstance(explicit, bool):
        return explicit
    text = (summary or "").strip().lower()
    return bool(text) and not any(p in text for p in NEGATIVE_FINDINGS_PATTERNS)


def post_run_notification(sched: dict[str, Any], run_id: str, status: str, result: dict | None, error: str | None) -> str | None:
    """One Inbox entry per run at most; skipped when the agent already notified during the run."""
    from db.platform_models import Notification
    from infra.notifications import notify

    cfg = notify_settings(sched)
    common = dict(
        user_id=cfg["user_id"],
        audience=cfg["audience"],
        source_kind="schedule",
        source_ref=sched["schedule_id"],
        source_name=sched["name"],
        schedule_id=sched["schedule_id"],
        run_id=run_id,
        agent_id=sched["target"] if sched.get("target_kind") == "agent" else None,
    )
    if status == "dead":
        if not cfg["on_failure"]:
            return None
        return notify(
            f"{sched['name']} failed",
            f"The run failed after all retries and was moved to the dead-letter queue.\n\n```\n{(error or '')[:2000]}\n```",
            kind="failure",
            severity="warning",
            dedupe_key=f"run-failed:{run_id}",
            **common,
        )
    if cfg["on_success"] == "never":
        return None
    db = SessionLocal()
    try:
        if db.query(Notification.notification_id).filter(Notification.run_id == run_id).first():
            return None  # the agent posted its own notification(s)
    finally:
        db.close()
    result = result or {}
    explicit = result.get("notification") if isinstance(result.get("notification"), dict) else None
    summary = (explicit or {}).get("body") or result.get("summary") or ""
    if cfg["on_success"] == "findings":
        flagged = result.get("has_findings")
        found = flagged if isinstance(flagged, bool) else (bool(explicit) or has_findings(result, summary))
        if not found:
            return None
    if explicit:
        return notify(
            explicit.get("title") or sched["name"],
            explicit.get("body") or "",
            kind=explicit.get("kind") or "report",
            severity=explicit.get("severity") or "info",
            data=explicit.get("data") or {},
            dedupe_key=f"run:{run_id}",
            **common,
        )
    if not summary:
        keys = {k: v for k, v in result.items() if isinstance(v, (int, float, str)) and k not in ("run_id",)}
        summary = "\n".join(f"- **{k}**: {v}" for k, v in list(keys.items())[:12]) or "Run completed."
    return notify(
        sched["name"],
        summary,
        kind="report" if sched.get("target_kind") == "agent" else "message",
        severity="info",
        dedupe_key=f"run:{run_id}",
        **common,
    )


def serialize_schedule(row: Schedule) -> dict[str, Any]:
    from infra.scheduler.health import schedule_health

    data = {c.name: getattr(row, c.name) for c in Schedule.__table__.columns}
    for k, v in list(data.items()):
        if isinstance(v, datetime):
            data[k] = v.isoformat()
    data["health"] = schedule_health(row)
    return data


def serialize_run(run: ScheduleRun) -> dict[str, Any]:
    data = {c.name: getattr(run, c.name) for c in ScheduleRun.__table__.columns}
    for k, v in list(data.items()):
        if isinstance(v, datetime):
            data[k] = v.isoformat()
    return data
