"""Job runtime (P2): every background job gets retry with exponential backoff,
a timeout, a dead-letter record, an optional idempotency key, and runs as the
system user.

Usage::

    from infra.jobs.runtime import platform_task, JobPolicy

    @platform_task(name="frontier.rescore", queue="default",
                   policy=JobPolicy(max_retries=5, timeout_s=600))
    async def rescore(*, story_id: str) -> dict: ...

    await defer(rescore, story_id="s1", idempotency_key="rescore:s1")
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from procrastinate import JobContext

from infra.jobs.app import app, ensure_open
from infra.jobs.execution import EXECUTION_KWARG, bind_execution, capture_execution
from infra.jobs.policy import (
    POLICY_KWARG,
    JobPolicy,
    JobTimeout,
    PermanentJobError,
    PlatformRetryStrategy,
    should_retry,
)
from infra.jobs.system_user import run_as_system
from infra.workspace import current_scope, workspace_id

logger = logging.getLogger(__name__)

IDEMPOTENCY_KWARG = "_idempotency_key"
_RESERVED = {POLICY_KWARG, IDEMPOTENCY_KWARG, EXECUTION_KWARG}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Persistence helpers (sync SQLAlchemy, run in a thread)
# ---------------------------------------------------------------------------


def _idempotency_done(key: str) -> dict[str, Any] | None:
    from db.base import SessionLocal
    from db.platform_models import JobIdempotency

    db = SessionLocal()
    try:
        row = db.get(JobIdempotency, _owned_idempotency_key(key))
        if row is None:
            if current_scope().user_id and not key.startswith("actor:"):
                from sqlalchemy import select
                old = db.connection().execute(select(JobIdempotency.key).where(
                    JobIdempotency.workspace_id == workspace_id(), JobIdempotency.key == key)).first()
                if old is not None:
                    raise PermanentJobError("legacy idempotency ownership is unverified; review before retrying")
            return None
        if row.expires_at and row.expires_at < _now():
            db.delete(row)
            db.commit()
            return None
        return {"result": row.result, "completed_at": row.completed_at.isoformat()}
    finally:
        db.close()


def _idempotency_record(key: str, task_name: str, result: Any, ttl: timedelta | None) -> None:
    from sqlalchemy.dialects.postgresql import insert

    from db.base import SessionLocal
    from db.platform_models import JobIdempotency

    db = SessionLocal()
    try:
        stmt = insert(JobIdempotency).values(
            key=_owned_idempotency_key(key),
            task_name=task_name,
            result=_jsonable(result),
            completed_at=_now(),
            expires_at=(_now() + ttl) if ttl else None,
        )
        db.execute(stmt.on_conflict_do_nothing(index_elements=["key"]))
        db.commit()
    finally:
        db.close()


def _owned_idempotency_key(key: str) -> str:
    from db.types import sha256
    scope = current_scope()
    return "actor:" + sha256([scope.workspace_id, scope.user_id, key]) if scope.user_id else key


def record_dead_letter(
    *,
    source_kind: str,
    source_ref: str,
    payload: dict[str, Any],
    error: BaseException | str,
    attempts: int = 1,
    stream: str | None = None,
    external_id: str | None = None,
    error_class: str | None = None,
) -> str:
    """Insert or bump an open dead letter for the same (kind, ref, stream, external_id)."""
    from db.base import SessionLocal
    from db.platform_models import DeadLetter

    message = str(error) if not isinstance(error, str) else error
    cls_name = error_class or (type(error).__name__ if not isinstance(error, str) else None)
    db = SessionLocal()
    try:
        existing = None
        if external_id is not None:
            existing = (
                db.query(DeadLetter)
                .filter(
                    DeadLetter.source_kind == source_kind,
                    DeadLetter.source_ref == source_ref,
                    DeadLetter.stream == stream,
                    DeadLetter.external_id == external_id,
                    DeadLetter.status == "open",
                )
                .first()
            )
        if existing:
            existing.attempts = (existing.attempts or 0) + attempts
            existing.last_failed_at = _now()
            existing.error_message = message[:10000]
            existing.error_class = cls_name
            dl_id = existing.dead_letter_id
        else:
            dl_id = str(uuid.uuid4())
            db.add(
                DeadLetter(
                    dead_letter_id=dl_id,
                    source_kind=source_kind,
                    source_ref=source_ref,
                    stream=stream,
                    external_id=external_id,
                    payload=_jsonable(payload),
                    error_class=cls_name,
                    error_message=message[:10000],
                    attempts=attempts,
                )
            )
        db.commit()
        return dl_id
    finally:
        db.close()


def _jsonable(value: Any) -> Any:
    import json

    try:
        return json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return {"repr": repr(value)}


# ---------------------------------------------------------------------------
# Decorator
# ---------------------------------------------------------------------------


def platform_task(
    *,
    name: str,
    queue: str = "default",
    policy: JobPolicy | None = None,
    lock: str | None = None,
    queueing_lock: str | None = None,
    idempotency_ttl: timedelta | None = timedelta(days=30),
    on_dead_letter: Callable[[dict[str, Any], BaseException], Any] | None = None,
    on_execution_denied: Callable[[dict | None, dict[str, Any], int | None], Any] | None = None,
):
    """Register an async function as a durable, retried, time-limited job."""

    default_policy = policy or JobPolicy()

    def decorator(fn: Callable[..., Awaitable[Any]]):
        if not inspect.iscoroutinefunction(fn):
            raise TypeError(f"platform_task {name} must be async")

        @functools.wraps(fn)
        async def run_scoped(context: JobContext, **kwargs: Any) -> Any:
            job_policy = JobPolicy.from_kwargs(kwargs.pop(POLICY_KWARG, None), default_policy)
            idem_key = kwargs.pop(IDEMPOTENCY_KWARG, None)
            attempts_done = context.job.attempts if context and context.job else 0

            if idem_key:
                done = await asyncio.to_thread(_idempotency_done, idem_key)
                if done is not None:
                    logger.info("Job %s skipped: idempotency key %s already completed", name, idem_key)
                    return {"skipped": "idempotent", **done}

            try:
                with run_as_system():
                    coro = fn(**kwargs)
                    if job_policy.timeout_s:
                        try:
                            result = await asyncio.wait_for(coro, timeout=job_policy.timeout_s)
                        except TimeoutError as exc:
                            raise JobTimeout(f"{name} exceeded {job_policy.timeout_s}s") from exc
                    else:
                        result = await coro
            except Exception as exc:
                final = not should_retry(job_policy, exc, attempts_done)
                logger.warning(
                    "Job %s attempt %s failed (%s: %s)%s",
                    name,
                    attempts_done + 1,
                    type(exc).__name__,
                    exc,
                    " — dead-lettered" if final else " — will retry",
                )
                if final and job_policy.dead_letter:
                    payload = {"task": name, "kwargs": kwargs, "job_id": getattr(context.job, "id", None)}
                    try:
                        await asyncio.to_thread(
                            record_dead_letter,
                            source_kind="job",
                            source_ref=name,
                            payload=payload,
                            error=exc,
                            attempts=attempts_done + 1,
                        )
                        if on_dead_letter:
                            res = on_dead_letter(payload, exc)
                            if inspect.isawaitable(res):
                                await res
                    except Exception:  # never mask the original error
                        logger.exception("Failed to record dead letter for %s", name)
                raise

            if idem_key:
                await asyncio.to_thread(_idempotency_record, idem_key, name, result, idempotency_ttl)
            return result

        @functools.wraps(fn)
        async def runner(context: JobContext, **kwargs: Any) -> Any:
            envelope = kwargs.pop(EXECUTION_KWARG, None)
            # Bind before idempotency, retry, errors and result persistence.
            entered = False
            try:
                with bind_execution(envelope):
                    entered = True
                    return await run_scoped(context, **kwargs)
            except PermanentJobError:
                if not entered and on_execution_denied:
                    try:
                        result = on_execution_denied(envelope, kwargs, getattr(context.job, 'id', None))
                        if inspect.isawaitable(result):
                            await result
                    except Exception:
                        logger.warning('Unable to finalize denied task metadata for %s', name)
                raise

        task = app.task(
            name=name,
            queue=queue,
            pass_context=True,
            retry=PlatformRetryStrategy(default_policy),
            lock=lock,
            queueing_lock=queueing_lock,
        )(runner)
        task.platform_policy = default_policy  # type: ignore[attr-defined]
        task.original_func = fn  # type: ignore[attr-defined]
        return task

    return decorator


async def defer(
    task,
    *,
    idempotency_key: str | None = None,
    policy: JobPolicy | dict[str, Any] | None = None,
    queueing_lock: str | None = None,
    lock: str | None = None,
    schedule_in_s: float | None = None,
    priority: int | None = None,
    queue: str | None = None,
    **kwargs: Any,
) -> int | None:
    """Defer a platform task. Returns the job id, or None when the queueing lock is taken."""
    from procrastinate.exceptions import AlreadyEnqueued

    for key in _RESERVED:
        kwargs.pop(key, None)
    kwargs[EXECUTION_KWARG] = await asyncio.to_thread(capture_execution)
    if idempotency_key:
        kwargs[IDEMPOTENCY_KWARG] = idempotency_key
    if policy is not None:
        kwargs[POLICY_KWARG] = policy.to_kwargs() if isinstance(policy, JobPolicy) else dict(policy)
    options: dict[str, Any] = {}
    if queue:
        options["queue"] = queue
    if queueing_lock:
        options["queueing_lock"] = f"workspace:{workspace_id()}:{queueing_lock}"
    if lock:
        options["lock"] = f"workspace:{workspace_id()}:{lock}"
    if schedule_in_s:
        options["schedule_in"] = {"seconds": int(schedule_in_s)}
    if priority is not None:
        options["priority"] = priority
    await ensure_open()
    try:
        return await task.configure(**options).defer_async(**kwargs)
    except AlreadyEnqueued:
        logger.info("Job %s not deferred: queueing lock %s held", task.name, queueing_lock)
        return None


__all__ = [
    "JobPolicy",
    "JobTimeout",
    "PermanentJobError",
    "defer",
    "platform_task",
    "record_dead_letter",
]
