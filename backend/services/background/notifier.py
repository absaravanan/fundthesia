"""Task notifications: exactly-once delivery into a conversation thread.

* Mid-turn: ``BackgroundTaskMiddleware`` calls :func:`drain` before each model call and appends
  ``<task-notification>`` messages.
* Idle thread: :func:`notify` defers a wake-up job (``queueing_lock = thread_id``, so concurrent
  completions on one thread produce one wake-up) that runs one agent turn with the notifications.

Delivery is claimed with ``UPDATE … WHERE delivered_at IS NULL … RETURNING`` so a notification can
never be delivered twice, whichever path gets there first. The wake-up guard caps wake-ups per
notification. The never-fabricate lint (:func:`fabrication_lint`) flags agent text that claims a
task result for a task that has not finished.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.background_models import BackgroundTask, TaskNotification, ThreadActivity, ThreadMessage
from db.types import new_id, now
from infra.workspace import current_scope

MAX_WAKEUPS = 3


def render(n: TaskNotification) -> str:
    return (f'<task-notification task_id="{n.task_id}" status="{n.status}">\n{n.summary}\n'
            f"Full output: read /data/tasks/{n.task_id}/summary.json\n</task-notification>")


def enqueue(db: Session, task: BackgroundTask) -> TaskNotification | None:
    if not task.thread_id:
        return None
    nid = db.execute(insert(TaskNotification).values(
        id=new_id("tn"), task_id=task.id, thread_id=task.thread_id, status=task.status,
        summary=(task.summary or task.error or task.status)[:4000], user_id=task.user_id or "__legacy_unattributed__",
    ).on_conflict_do_nothing(constraint="uq_task_terminal_notification")
      .returning(TaskNotification.id)).scalar_one_or_none()
    return db.get(TaskNotification, nid) if nid else None


def drain(db: Session, thread_id: str, *, via: str = "mid_turn") -> list[TaskNotification]:
    """Claim every undelivered notification for the thread (exactly once)."""
    rows = db.execute(
        update(TaskNotification)
        .where(TaskNotification.thread_id == thread_id, TaskNotification.delivered_at.is_(None))
        .values(delivered_at=now(), delivered_via=via)
        .returning(TaskNotification)
    ).scalars().all()
    for row in rows:
        db.execute(insert(ThreadMessage).values(id=row.id, thread_id=row.thread_id, task_id=row.task_id,
                                               body=render(row), user_id=row.user_id).on_conflict_do_nothing(index_elements=["id"]))
    db.flush()
    return sorted(rows, key=lambda r: r.created_at)


def pending(db: Session, thread_id: str) -> list[TaskNotification]:
    return list(db.execute(select(TaskNotification).where(TaskNotification.thread_id == thread_id,
                                                          TaskNotification.delivered_at.is_(None))).scalars())


def set_busy(db: Session, thread_id: str, busy: bool, *, agent_id: str | None = None, user_id: str | None = None):
    actor = user_id or current_scope().user_id
    db.execute(insert(ThreadActivity).values(thread_id=thread_id, busy=busy, agent_id=agent_id, user_id=actor, updated_at=now())
               .on_conflict_do_update(index_elements=["thread_id"], set_={"busy": busy,
                    "agent_id": func.coalesce(agent_id, ThreadActivity.agent_id),
                    "user_id": func.coalesce(actor, ThreadActivity.user_id), "updated_at": now()}))


def is_busy(db: Session, thread_id: str) -> bool:
    row = db.get(ThreadActivity, thread_id)
    return bool(row and row.busy)


async def notify(task_id: str) -> dict[str, Any]:
    """Called when a task ends: enqueue the notification and wake the thread if it is idle."""
    from db.base import SessionLocal

    with SessionLocal() as db:
        task = db.get(BackgroundTask, task_id)
        if task is None:
            return {"notified": False}
        if task.user_id:
            from infra.notifications import notify as inbox_notify

            inbox_notify("Research task finished" if task.status == "succeeded" else f"Research task {task.status}",
                         task.summary or task.error or task.status, user_id=task.user_id,
                         kind="report" if task.status == "succeeded" else "failure",
                         severity="success" if task.status == "succeeded" else "warning",
                         data={"links": [{"label": "Open task", "url": f"/admin/tasks/{task.id}"}]},
                         dedupe_key=f"background:{task.id}:{task.status}", db=db)
        if not task.thread_id:
            db.commit()
            return {"notified": bool(task.user_id), "via": "inbox"}
        n = enqueue(db, task)
        busy = is_busy(db, task.thread_id)
        db.commit()
    if busy or n is None:
        return {"notified": True, "via": "mid_turn"}
    from services.background.runner import defer_wakeup

    await defer_wakeup(task.thread_id)
    return {"notified": True, "via": "wake_up"}


def wake_guard(db: Session, thread_id: str) -> bool:
    """True if a wake-up may run (not busy, and no notification exceeded MAX_WAKEUPS)."""
    if is_busy(db, thread_id):
        return False
    rows = pending(db, thread_id)
    if not rows:
        return False
    from services.agents_v2 import memory

    state = memory.kv_get(("thread_wakeups",), thread_id) or {}
    count = int(state.get("count", 0))
    if count >= MAX_WAKEUPS:
        return False
    memory.kv_put(("thread_wakeups",), thread_id, {"count": count + 1})
    for r in rows:
        r.wakeups += 1
    db.flush()
    return True


def reset_wakeups(thread_id: str) -> None:
    """A user turn starts a new automatic-wake allowance for this thread."""
    from services.agents_v2 import memory

    memory.kv_put(("thread_wakeups",), thread_id, {"count": 0})


_CLAIM = re.compile(r"\b(task|background (?:job|task))\s+(bg_[0-9a-f]{6,})\b[^.]{0,80}\b(finished|completed|returned|"
                    r"result|found|shows)\b", re.IGNORECASE)


def fabrication_lint(db: Session, text_out: str) -> list[str]:
    """Never-fabricate lint: agent text must not report results of tasks that have not finished."""
    problems = []
    for m in _CLAIM.finditer(text_out or ""):
        tid = m.group(2)
        task = db.get(BackgroundTask, tid)
        if task is None or task.status not in ("succeeded", "failed", "cancelled", "timed_out"):
            problems.append(f"claims a result for {tid}, which is {task.status if task else 'unknown'}")
    return problems


def messages(db: Session, thread_id: str) -> list[ThreadMessage]:
    return list(db.execute(select(ThreadMessage).where(ThreadMessage.thread_id == thread_id)
                           .order_by(ThreadMessage.created_at).limit(300)).scalars())


def serialized_turn(fn):
    """One live turn per thread across API processes and wake-up workers.

    The session advisory lock is held on a dedicated connection, without a long DB transaction.
    A lost worker connection releases it. Connection-pool return always follows explicit unlock.
    """
    import functools
    import inspect

    @functools.wraps(fn)
    async def wrapped(*args, **kwargs):
        from db.base import engine
        from db.types import sha256

        bound = inspect.signature(fn).bind(*args, **kwargs)
        tid = bound.arguments.get("thread_id") or new_id("thr")
        bound.arguments["thread_id"] = tid
        key = int(sha256("turn:" + tid)[:15], 16)
        with engine.connect() as connection:
            locked = connection.execute(text("select pg_try_advisory_lock(:key)"), {"key": key}).scalar_one()
            connection.commit()
            if not locked:
                raise RuntimeError("thread already has an active turn")
            try:
                return await fn(*bound.args, **bound.kwargs)
            finally:
                connection.execute(text("select pg_advisory_unlock(:key)"), {"key": key})
                connection.commit()
    return wrapped
