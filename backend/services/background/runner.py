"""Background tasks: ``bg_spawn`` / ``bg_list`` / ``bg_output`` / ``bg_cancel`` (v3, TOOLS §2.15).

Kinds:
* ``workflow``: run a preset (``target = pack/preset``) as the spawning user;
* ``tool``: call an operation from the registry (M5) without blocking the agent turn;
* ``agent``: run an agent (deep dive, research) to completion;
* ``cmd``: a command in the sandbox container (operator tier + HITL, checked by the policy layer).

Each task writes ``/data/tasks/<id>/summary.json`` and, on completion, a task notification
that the thread receives exactly once (mid-turn drain or idle wake-up).
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text

from db.background_models import BackgroundTask
from db.base import SessionLocal
from db.types import new_id, now
from infra.jobs.policy import JobPolicy
from infra.jobs.runtime import platform_task
from infra.workspace import current_scope, workspace_scope

MAX_RUNNING_PER_THREAD = int(os.getenv("BG_MAX_PER_THREAD", "4"))
MAX_RUNNING_PER_USER = int(os.getenv("BG_MAX_PER_USER", "8"))
KINDS = ("tool", "workflow", "agent", "cmd", "investment_preview", "portfolio_import")
PRINCIPAL_KEY = "__principal__"
CURRENT_TASK = contextvars.ContextVar("current_background_task", default=None)

# Executors for kinds owned by other packages (agents_v2 registers tool/agent; wake handler too).
EXECUTORS: dict[str, Callable[[BackgroundTask], Awaitable[dict[str, Any]]]] = {}
WAKE_HANDLER: dict[str, Callable[[str, list[str]], Awaitable[Any]]] = {}


class BackgroundError(ValueError):
    pass


def data_root() -> Path:
    return Path(os.getenv("DATA_ROOT", os.getenv("BLOB_DIR", "/tmp/frontier-intel-data")))


def task_dir(task_id: str) -> Path:
    import re

    from db.types import sha256
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", task_id):
        raise BackgroundError("invalid task identity")
    root = data_root() / "tasks"
    if current_scope().workspace_id != "frontier":
        root = root / "workspaces" / sha256(current_scope().workspace_id)[:24]
    d = root / task_id
    for parent in (d, *d.parents):
        if parent == data_root():
            break
        if parent.is_symlink():
            raise BackgroundError("task directory cannot contain symlinks")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _running(db, **flt) -> int:
    q = select(func.count()).select_from(BackgroundTask).where(BackgroundTask.status.in_(("queued", "running", "cancel_requested")))
    for k, v in flt.items():
        q = q.where(getattr(BackgroundTask, k) == v)
    return db.execute(q).scalar_one()


# operations that were authorised (role + HITL) by the policy layer and spawn a workflow on the caller's behalf
WORKFLOW_VIA = {"action_request_deep_dive"}


def principal_record(principal: Any, tier: str, via: str | None = None) -> dict[str, Any]:
    """What a task stores about who spawned it: it runs as that principal at that tier, never as SYSTEM."""
    return {"workspace_id": principal.workspace_id, "user_id": principal.user_id, "role": principal.role, "read_only": bool(principal.read_only),
            "audiences": list(principal.audiences or ()), "scopes": list(principal.scopes or ()), "tier": tier, "via": via}


def principal_of(task: BackgroundTask) -> tuple[Any, str]:
    """The principal and trust tier a task runs as (stored at spawn time). Tasks without one are refused."""
    from services.auth import Principal

    rec = (task.args or {}).get(PRINCIPAL_KEY)
    if not rec:
        raise BackgroundError(f"task {task.id} has no stored principal; refusing to run it")
    p = Principal(user_id=rec["user_id"], role=rec["role"], audiences=tuple(rec.get("audiences") or ()),
                  read_only=bool(rec.get("read_only")), scopes=tuple(rec.get("scopes") or ()), workspace_id=rec.get("workspace_id", task.workspace_id))
    from db.auth_models import ROLES, User
    with SessionLocal() as db:
        user = db.get(User, p.user_id)
        if user is None and rec.get("persisted_user"):
            raise BackgroundError("initiating user no longer exists")
        if user is not None:
            from services.auth import intersect_scopes, workspace_principal
            try:
                member = workspace_principal(db, p, task.workspace_id)
            except Exception as exc:
                raise BackgroundError("initiating user no longer has workspace access") from exc
            # Global account roles cannot override workspace grants.
            role = min((p.role, member.role), key=ROLES.index)
            p = Principal(user_id=p.user_id, role=role, read_only=p.read_only or member.read_only,
                          audiences=tuple(set(p.audiences) & set(member.audiences)), scopes=intersect_scopes(p.scopes, member.scopes), workspace_id=task.workspace_id)
    return p, rec.get("tier") or "analyst"


def user_args(task: BackgroundTask) -> dict[str, Any]:
    return {k: v for k, v in (task.args or {}).items() if not k.startswith("__")}


async def _spawn(*, kind: str, target: str, args: dict[str, Any] | None = None, thread_id: str | None = None,
                spawned_by: str, user_id: str | None = None, timeout_s: int = 3600, inline: bool | None = None,
                principal: Any = None, tier: str = "analyst", via: str | None = None,
                budget_usd: float | None = None, pack: str | None = None, clock: Any = None,
                config_pins: dict | None = None, idempotency_key: str | None = None,
                request_hash: str | None = None) -> str:
    if kind not in KINDS:
        raise BackgroundError(f"kind must be one of {KINDS}")
    if principal is None:
        # code callers that do not say whom they act for get no privileges (viewer, reader tier)
        from services.auth import Principal

        principal, tier = Principal(user_id=user_id or "anonymous", role="viewer", read_only=True), "reader"
    args = {k: v for k, v in (args or {}).items() if not k.startswith("__")}  # callers cannot forge the principal
    args[PRINCIPAL_KEY] = principal_record(principal, tier, via)
    if idempotency_key is not None:
        if not request_hash or not 8 <= len(idempotency_key) <= 200:
            raise BackgroundError("Idempotent tasks need a bounded request key and hash")
        args['__request_key__'], args['__request_hash__'] = idempotency_key, request_hash
    if budget_usd is not None:
        import math

        if not math.isfinite(budget_usd) or not 0 <= budget_usd <= 2.0:
            raise BackgroundError("task budget must be finite and between $0 and $2")
    args["__budget_usd__"] = budget_usd
    from services.workspaces.runtime import default_pack
    pack = pack or default_pack()
    args["__pack__"] = pack
    from services.config.store import ConfigView
    from services.workflow.clock import Clock
    inherited_clock = clock or Clock.live()
    args["__clock__"] = inherited_clock.to_dict()
    with SessionLocal() as config_db:
        from db.auth_models import User
        args[PRINCIPAL_KEY]["persisted_user"] = config_db.get(User, principal.user_id) is not None
        args["__config_pins__"] = config_pins or ConfigView(config_db, pack).pins
    user_id = user_id or principal.user_id
    tid = None
    with SessionLocal() as db:
        from db.types import sha256
        db.execute(text("select pg_advisory_xact_lock(:k)"), {"k": int(sha256("bg:" + user_id)[:15], 16)})
        if idempotency_key is not None:
            previous = db.scalar(select(BackgroundTask).where(BackgroundTask.kind == kind, BackgroundTask.target == target,
                BackgroundTask.user_id == user_id, BackgroundTask.args['__request_key__'].astext == idempotency_key)
                .order_by(BackgroundTask.created_at.desc()).limit(1))
            if previous is not None:
                if previous.args.get('__request_hash__') != request_hash:
                    raise BackgroundError("Task request key was used for different inputs")
                if previous.status != 'queued' or previous.job_id is not None:
                    return previous.id
                # A retained request whose queue dispatch failed can be retried
                # with the same key. Running or completed tasks are never reset.
                tid = previous.id
        parent_id = CURRENT_TASK.get()
        if parent_id:
            parent = db.get(BackgroundTask, parent_id)
            if parent is None or parent.cancel_requested_at or parent.status != "running":
                raise BackgroundError("parent task is no longer active")
        if tid is None and thread_id and _running(db, thread_id=thread_id) >= MAX_RUNNING_PER_THREAD:
            raise BackgroundError(f"at most {MAX_RUNNING_PER_THREAD} running tasks per thread")
        if tid is None and user_id and _running(db, user_id=user_id) >= MAX_RUNNING_PER_USER:
            raise BackgroundError(f"at most {MAX_RUNNING_PER_USER} running tasks per user")
        if tid is None:
            tid = new_id("bg")
            db.add(BackgroundTask(id=tid, kind=kind, target=target, args=args or {}, thread_id=thread_id,
                                  spawned_by=spawned_by, user_id=user_id, parent_task_id=parent_id, timeout_s=timeout_s, status="queued"))
        db.commit()
    run_inline = inline if inline is not None else os.getenv("JOBS_IN_MEMORY") == "1"
    if run_inline:
        asyncio.get_running_loop().create_task(execute(tid))
    else:
        from infra.jobs.runtime import defer

        try:
            # Every retained task needs its native queue reference, including
            # previews launched without a caller-supplied request key.
            job_id = await defer(run_background_task, task_id=tid, queue=os.getenv("INTERACTIVE_QUEUE") or None,
                queueing_lock=f'bg-task:{tid}', idempotency_key=f'bg-task:{tid}')
            with SessionLocal() as db:
                row = db.scalar(select(BackgroundTask).where(BackgroundTask.id == tid).with_for_update())
                if job_id is not None:
                    row.job_id = job_id
                if row.status == 'queued':
                    row.error = None
                db.commit()
        except Exception as exc:
            with SessionLocal() as db:
                row = db.get(BackgroundTask, tid)
                if row.status == 'queued':
                    row.error = 'Queue dispatch did not complete. The task is retained; inspect dispatch before retrying.'
                    db.commit()
            raise BackgroundError(f'Task {tid} is retained; queue dispatch did not complete. Inspect the task before retrying.') from exc
    return tid


async def spawn(**kwargs) -> str:
    """Bind all preparation, persistence and deferral to the spawning principal."""
    from services.auth import Principal
    principal = kwargs.get("principal") or Principal(user_id=kwargs.get("user_id") or "anonymous", role="viewer", read_only=True)
    if kwargs.get("user_id") not in (None, principal.user_id):
        raise BackgroundError("task owner must be the spawning principal")
    kwargs["principal"] = principal
    from infra.workspace import WorkspaceAuthority
    with workspace_scope(principal.workspace_id, principal.user_id, authority=WorkspaceAuthority.for_principal(principal)):
        return await _spawn(**kwargs)


async def _exec_workflow(task: BackgroundTask) -> dict[str, Any]:
    from services.workflow import engine
    from services.workflow.clock import Clock

    p, tier = principal_of(task)
    via = ((task.args or {}).get(PRINCIPAL_KEY) or {}).get("via")
    if p.read_only or not ((p.at_least("operator") and tier == "operator") or via in WORKFLOW_VIA):
        raise BackgroundError("workflow tasks need the operator role and tier (same as workflow_run)")
    pack, preset = task.target.split("/", 1)
    a = user_args(task)
    clock = Clock.from_dict(task.args.get("__clock__") or {})
    if a.get("replay_as_of"):
        requested = Clock.replay(a["replay_as_of"], window_days=a.get("window_days", 1))
        if requested.as_of > clock.as_of:
            raise BackgroundError("child cannot move beyond inherited clock")
        clock = requested
    from copy import deepcopy

    from services.config.store import ConfigView

    with SessionLocal() as db:
        body = deepcopy(ConfigView(db=db, pack=pack, pins=task.args.get("__config_pins__") or {}, frozen=True).body("preset", preset))
    caps = body.setdefault("caps", {})
    cap = task.args.get("__budget_usd__")
    caps["budget_usd"] = min(float(caps.get("budget_usd", 2.0)), 2.0 if cap is None else float(cap))
    run = await engine.run_preset(pack, preset, clock=clock, params={**(a.get("params") or {}), "background_task_id": task.id},
                                  pins=task.args.get("__config_pins__"), trigger="agent",
                                  triggered_by=task.spawned_by, preset_body=body)
    memo = ((run.get("output") or {}).get("memo") or {}) if preset == "deep_dive" else {}
    blocked = memo.get("status") == "blocked"
    summary = "Research memo blocked by checks" if blocked else f"workflow {task.target} {run['status']}"
    return {"summary": f"{summary} (run {run['id']}, ${run['cost_usd']:.4f})",
            "result": run, "workflow_run_id": run["id"], "cost_usd": run["cost_usd"],
            "failed": blocked or run["status"] != "succeeded",
            "error": "; ".join((memo.get("lint") or {}).get("problems") or ["Research memo failed checks"]) if blocked else run.get("error")}


async def _exec_cmd(task: BackgroundTask) -> dict[str, Any]:
    from services.background import sandbox

    p, tier = principal_of(task)
    if p.read_only or not p.at_least("operator") or tier != "operator":
        raise BackgroundError("cmd tasks need the operator role and tier")
    a = user_args(task)
    from services.files.export_parquet import scoped_view
    from services.workflow.clock import Clock
    from services.workspaces.runtime import default_pack
    inherited = Clock.from_dict(task.args.get("__clock__") or {})
    tables = scoped_view(data_root(), task_dir(task.id) / "inputs", packs=[task.args.get("__pack__") or default_pack()],
                         as_of=inherited.as_of)
    res = await sandbox.run(task.id, a.get("argv") or task.target, timeout_s=task.timeout_s, data_root=data_root(), output_dir=task_dir(task.id),
                            network=a.get("network") or [], cpus=a.get("cpus"), memory_mb=a.get("memory_mb"), tables_root=tables)
    from services.files.safe_paths import write_text
    write_text(data_root(), task_dir(task.id) / "stdout.log", res.stdout)
    return {"summary": f"exit {res.exit_code}; stdout tail: {res.stdout[-400:]}",
            "result": {"exit_code": res.exit_code, "stderr": res.stderr[-2000:]}, "failed": res.exit_code != 0,
            "timed_out": res.timed_out}


async def execute(task_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        task = db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id)
                          .with_for_update()).scalar_one_or_none()
        if task is None or task.status not in ("queued",):
            return {"skipped": True}
        task.status, task.started_at = "running", now()
        task.attempt_token = new_id("attempt")
        db.commit()
        db.expunge(task)
    token = CURRENT_TASK.set(task.id)
    try:
        if task.thread_id:
            from services.agents_v2 import memory

            memory.initialize()  # before notification/wake transactions acquire snapshots
        if task.kind == "workflow":
            coro = _exec_workflow(task)
        elif task.kind == "investment_preview":
            from services.investments.workflow_previews import execute_preview
            coro = execute_preview(task)
        elif task.kind == "portfolio_import":
            from services.portfolio.import_jobs import execute_import
            coro = execute_import(task)
        elif task.kind == "cmd":
            coro = _exec_cmd(task)
        elif task.kind in EXECUTORS:
            coro = EXECUTORS[task.kind](task)
        else:
            raise BackgroundError(f"no executor for kind {task.kind} (agent runtime not loaded)")
        out = await asyncio.wait_for(coro, timeout=task.timeout_s)
        status = "timed_out" if out.get("timed_out") else ("failed" if out.get("failed") else "succeeded")
        error = out.get("error")
    except TimeoutError:
        out, status, error = {"summary": f"timed out after {task.timeout_s}s"}, "timed_out", "timeout"
    except asyncio.CancelledError:
        out, status, error = {"summary": "cancelled"}, "cancelled", "cancelled"
    except Exception as exc:  # noqa: BLE001
        out, status, error = {"summary": f"failed: {type(exc).__name__}: {exc}"[:1000]}, "failed", str(exc)[:2000]
    finally:
        CURRENT_TASK.reset(token)
    summary = {"task_id": task_id, "kind": task.kind, "target": task.target, "status": status,
               "summary": out.get("summary"), "result": out.get("result"), "error": error}
    from services.files.safe_paths import write_text
    write_text(data_root(), task_dir(task_id) / "summary.json", json.dumps(summary, indent=2, default=str))
    with SessionLocal() as db:
        t = db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id)
                       .with_for_update()).scalar_one()
        if t.attempt_token != task.attempt_token:
            return {"skipped": True, "reason": "stale attempt"}
        if t.kind == 'portfolio_import' and t.status == 'succeeded' and t.result is not None:
            # Reconciliation commits its terminal result atomically with the
            # stage. A late wrapper timeout must not hide that committed result.
            out, status, error = {'summary': t.summary, 'result': t.result}, 'succeeded', None
        if t.cancel_requested_at or t.status == "cancelled":
            status, error = "cancelled", "cancellation requested"
            out = {"summary": "cancelled; no result committed"}
        t.status, t.ended_at, t.summary, t.error = status, now(), out.get("summary"), error
        t.result = json.loads(json.dumps(out.get("result"), default=str)) if out.get("result") is not None else None
        t.output_ref = f"/data/tasks/{task_id}/summary.json"
        t.workflow_run_id = out.get("workflow_run_id")
        t.cost_usd = float(out.get("cost_usd") or 0.0)
        db.commit()
    if task.kind == 'portfolio_import':
        summary = {**summary, 'status': status, 'summary': out.get('summary'), 'result': out.get('result'), 'error': error}
        write_text(data_root(), task_dir(task_id) / 'summary.json', json.dumps(summary, indent=2, default=str))
    from services.background.notifier import notify

    await notify(task_id)
    return summary


def finalize_denied_execution(envelope, arguments, job_id):
    """Close only this queued job's ownership-checked metadata, without its payload."""
    from sqlalchemy.orm import load_only

    if not isinstance(envelope, dict) or envelope.get('version') != 1 or not isinstance(job_id, int):
        return
    workspace, owner, identifier = envelope.get('workspace_id'), envelope.get('user_id'), arguments.get('task_id')
    if not all(isinstance(value, str) and 0 < len(value) <= 200 for value in (workspace, owner, identifier)) or owner.startswith('__'):
        return
    with workspace_scope(workspace, owner), SessionLocal() as db:
        columns = ('id', 'workspace_id', 'user_id', 'job_id', 'status', 'started_at',
            'attempt_token', 'cancel_requested_at', 'workflow_run_id')
        row = db.scalar(select(BackgroundTask).options(load_only(*(getattr(BackgroundTask, key) for key in columns))).where(
            BackgroundTask.id == identifier, BackgroundTask.job_id == job_id,
            BackgroundTask.user_id == owner).with_for_update())
        if row is None or row.status not in ('queued', 'cancel_requested') or row.started_at or row.attempt_token or row.workflow_run_id:
            return
        cancelled = bool(row.cancel_requested_at or row.status == 'cancel_requested')
        row.status, row.ended_at = ('cancelled' if cancelled else 'failed'), now()
        row.summary = 'Queued work did not execute because its retained authority is no longer available.'
        row.error = None if cancelled else 'Execution authority changed before this queued task started. Review current access and create a new task.'
        db.commit()


@platform_task(name="bg.run", queue="bg", policy=JobPolicy(max_retries=0, timeout_s=None),
    on_execution_denied=finalize_denied_execution)
async def run_background_task(*, task_id: str) -> dict[str, Any]:
    return await execute(task_id)


@platform_task(name="bg.wake", queue="agents", policy=JobPolicy(max_retries=1, timeout_s=1800))
async def wake_thread(*, thread_id: str) -> dict[str, Any]:
    from services.background import notifier

    with SessionLocal() as db:
        if not notifier.wake_guard(db, thread_id):
            db.commit()
            return {"woke": False}
        # Persist to the durable inbox before calling the agent. A failed/checkpoint-lost
        # turn rehydrates the same stable message IDs on its next model call.
        rows = notifier.drain(db, thread_id, via="wake_up")
        db.commit()
    handler = WAKE_HANDLER.get("run")
    if handler is None:
        return {"woke": False, "reason": "no agent runtime"}
    await handler(thread_id, [notifier.render(r) for r in rows])
    return {"woke": True, "notifications": len(rows)}


async def defer_wakeup(thread_id: str) -> None:
    if os.getenv("JOBS_IN_MEMORY") == "1":
        await wake_thread.original_func(thread_id=thread_id)
        return
    from infra.jobs.runtime import defer

    await defer(wake_thread, thread_id=thread_id, queueing_lock=f"wake:{thread_id}")


def list_tasks(*, thread_id: str | None = None, user_id: str | None = None, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        q = select(BackgroundTask).order_by(BackgroundTask.created_at.desc(), BackgroundTask.id.desc()).offset(offset).limit(limit)
        if thread_id:
            q = q.where(BackgroundTask.thread_id == thread_id)
        if user_id:
            q = q.where(BackgroundTask.user_id == user_id)
        return [serialise(t) for t in db.execute(q).scalars()]


def serialise(t: BackgroundTask) -> dict[str, Any]:
    return {"id": t.id, "kind": t.kind, "target": t.target, "status": t.status, "summary": t.summary,
            "thread_id": t.thread_id, "created_at": t.created_at.isoformat() if t.created_at else None,
            "ended_at": t.ended_at.isoformat() if t.ended_at else None, "cost_usd": t.cost_usd,
            "output_ref": t.output_ref, "workflow_run_id": t.workflow_run_id}


def output(task_id: str, *, max_chars: int = 8000) -> dict[str, Any]:
    with SessionLocal() as db:
        t = db.get(BackgroundTask, task_id)
        if t is None:
            raise BackgroundError(f"unknown task {task_id}")
        from services.evidence.access import require_workflow_sources
        require_workflow_sources(db, t.workflow_run_id)
        base = serialise(t)
        base.update(result=t.result, error=t.error, progress=t.progress)
    p = task_dir(task_id) / "summary.json"
    if p.is_symlink():
        raise BackgroundError("invalid task output path")
    from services.files.safe_paths import read_text
    base["output"] = read_text(data_root(), p, max_chars) if p.exists() else None
    return base


def cancel(task_id: str) -> bool:
    workflows = []
    with SessionLocal() as db:
        root = db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id).with_for_update()).scalar_one_or_none()
        if root is None or root.status not in ("queued", "running", "cancel_requested"):
            return False
        pending = [root]
        while pending:
            task = pending.pop()
            task.cancel_requested_at = task.cancel_requested_at or now()
            task.status = "cancel_requested" if task.status in ("running", "cancel_requested") else "cancelled"
            task.ended_at = now() if task.status == "cancelled" else None
            if task.workflow_run_id:
                workflows.append(task.workflow_run_id)
            pending.extend(db.execute(select(BackgroundTask).where(BackgroundTask.parent_task_id == task.id,
                BackgroundTask.status.in_(("queued", "running"))).with_for_update()).scalars())
        db.commit()
    from services.workflow import engine
    for run_id in workflows:
        engine.cancel(run_id)
    return True
