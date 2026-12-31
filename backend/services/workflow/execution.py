"""Live workspace/run ownership and commit fences; serialized IDs never restore an owner."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta
from functools import wraps

from sqlalchemy import event, select, text
from sqlalchemy.exc import SQLAlchemyError

from db.base import SessionLocal, engine
from db.types import new_id, now
from db.workflow_models import StepRun, WorkflowRun
from db.workspace import WorkspaceSession
from infra.workspace import current_scope


class RunCancelled(RuntimeError):
    pass


@dataclass
class Owner:
    run_id: str
    workspace_id: str
    attempt: str
    connection: object
    active: bool = True


_OWNER = ContextVar("native_workflow_owner", default=None)
_STEP = ContextVar("native_workflow_step", default=None)


def current_step():
    return _STEP.get()


def current_owner():
    return _OWNER.get()


@contextmanager
def bind_step(ctx):
    token = _STEP.set(ctx)
    try:
        yield
    finally:
        _STEP.reset(token)


def require_active(db, *, owner=None, allow_terminal=False, lock=False):
    owner = owner or _OWNER.get()
    if owner is None:
        return
    if (not owner.active or owner.workspace_id != current_scope().workspace_id
            or owner.connection.closed or owner.connection.invalidated):
        raise RunCancelled("workflow execution ownership unavailable")
    try:
        owner.connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        owner.active = False
        raise RunCancelled("workflow ownership connection was lost") from exc
    # Read columns rather than refreshing a dirty ORM row during before_commit.
    query = select(WorkflowRun.execution_attempt, WorkflowRun.status, WorkflowRun.params).where(
        WorkflowRun.workspace_id == owner.workspace_id, WorkflowRun.id == owner.run_id)
    with db.no_autoflush:
        row = db.execute(query.with_for_update() if lock else query).one_or_none()
    if row is None or row.execution_attempt != owner.attempt or (row.status != "running" and not (allow_terminal and row.status in ("cancelled", "succeeded", "failed", "degraded"))):
        raise RunCancelled("workflow cancelled, terminal or superseded")
    # New investment previews bind both the workflow executor and its owning
    # background attempt. A live workflow lease alone cannot outlast a fenced
    # or expired parent and publish late private calculation artifacts.
    parent_attempt = (row.params or {}).get('background_task_attempt')
    if parent_attempt is not None:
        from db.background_models import BackgroundTask
        parent_query = select(BackgroundTask.status, BackgroundTask.attempt_token,
            BackgroundTask.cancel_requested_at, BackgroundTask.started_at, BackgroundTask.timeout_s).where(
                BackgroundTask.workspace_id == owner.workspace_id,
                BackgroundTask.id == row.params.get('background_task_id'), BackgroundTask.kind == 'investment_preview')
        parent = db.execute(parent_query.with_for_update() if lock else parent_query).one_or_none()
        if (parent is None or parent.status != 'running' or parent.attempt_token != parent_attempt
                or parent.cancel_requested_at or parent.started_at is None
                or now() >= parent.started_at + timedelta(seconds=parent.timeout_s)):
            raise RunCancelled('investment preview background attempt cancelled, expired or superseded')


@event.listens_for(WorkspaceSession, "before_commit")
def _fence(db):
    if db.info.get("gateway_financial_observation"):
        return  # Only gateway settlement/logging paths set this after provider work occurred.
    owner = db.info.get("workflow_owner") or _OWNER.get()
    if owner is not None:
        require_active(db, owner=owner, allow_terminal=bool(db.info.get("workflow_terminal")), lock=True)


def owned_run(fn):
    @wraps(fn)
    async def wrapped(e, *args, **kwargs):
        wid = current_scope().workspace_id
        connection = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        connection.detach()
        key = "fundthesia.workflow:" + wid + ":" + e.run_id
        acquired = False
        owner, token = None, None
        try:
            acquired = bool(connection.execute(text("SELECT pg_try_advisory_lock(hashtextextended(:key, 0))"), {"key": key}).scalar_one())
            if not acquired:
                raise RuntimeError("workflow already has an active executor")
            with SessionLocal() as db:
                row = db.execute(select(WorkflowRun).where(WorkflowRun.id == e.run_id).with_for_update()).scalar_one()
                if row.status not in ("queued", "running", "interrupted", "failed"):
                    raise RunCancelled("terminal workflow cannot start a new attempt")
                attempt = new_id("attempt")
                row.execution_attempt, row.status, row.error, row.output, row.ended_at = attempt, "running", None, None, None
                for previous in db.scalars(select(StepRun).where(StepRun.run_id == e.run_id, StepRun.status == "running")):
                    previous.status, previous.ended_at = "interrupted", now()
                    previous.error = "Previous execution interrupted before resume"
                db.commit()
            owner = Owner(e.run_id, wid, attempt, connection)
            e.owner = owner
            token = _OWNER.set(owner)
            return await fn(e, *args, **kwargs)
        finally:
            if owner is not None:
                owner.active = False
            if token is not None:
                _OWNER.reset(token)
            try:
                if acquired and not connection.closed and not connection.invalidated:
                    connection.execute(text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"), {"key": key})
            finally:
                connection.close()
    return wrapped


def origin(owner):
    if owner is None:
        return None
    return {"workspace_id": owner.workspace_id, "run_id": owner.run_id, "attempt": owner.attempt}


def require_origin(db, receipt, *, lock=False):
    """Validate inert batch provenance without restoring a live execution capability."""
    if receipt is None:
        return
    if (not isinstance(receipt, dict) or set(receipt) != {"workspace_id", "run_id", "attempt"}
            or receipt["workspace_id"] != current_scope().workspace_id):
        raise RunCancelled("batch execution origin unavailable")
    query = select(WorkflowRun.status, WorkflowRun.execution_attempt).where(WorkflowRun.id == receipt["run_id"],
        WorkflowRun.workspace_id == receipt["workspace_id"])
    row = db.execute(query.with_for_update() if lock else query).one_or_none()
    if row is None or row.status != "running" or row.execution_attempt != receipt["attempt"]:
        raise RunCancelled("batch workflow is terminal or superseded")
