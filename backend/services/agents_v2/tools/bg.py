"""``bg`` (4): background tasks — non-blocking; the result is injected into the conversation when it ends."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import HTTPException
from pydantic import Field

from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool
from services.background import runner

B = dict(family="bg", provider="background tasks", evidence=False)


MAX_TASK_BUDGET_USD = 2.0


class SpawnReq(Req):
    kind: Literal["tool", "workflow", "agent", "cmd"]
    target: str
    args: dict[str, Any] = Field(default_factory=dict)
    timeout_s: int = Field(default=1800, ge=10, le=6 * 3600)
    label: str | None = None
    budget_usd: float | None = Field(default=None, ge=0, le=MAX_TASK_BUDGET_USD,
                                     description="cost cap for this task (checked by the operation budget)")


def deny(msg: str):
    raise ToolError(msg, code="denied", retry="never")


def _check_spawn(ctx: ToolContext, req: SpawnReq) -> None:
    """Who may spawn what: the task runs as the caller (stored principal + tier), never as SYSTEM."""
    from services.agents_v2 import policy, tiers
    from services.agents_v2.tools.base import TOOLS, load_all

    p = ctx.principal
    if req.kind == "cmd":
        if ctx.tier != "operator" or not p.at_least("operator"):
            deny("cmd tasks need the operator tier and role (and approval)")
        from services.background import sandbox

        try:
            sandbox.validate_argv(req.args.get("argv") or req.target)
            sandbox.network_mode(req.args.get("network") or [])
        except sandbox.SandboxError as exc:
            raise ToolError(str(exc), code="invalid_args", retry="change_request")
    elif req.kind == "workflow":
        # same gate as workflow_run: operator role and operator tier
        if ctx.tier != "operator" or not p.at_least("operator"):
            deny("workflow tasks need the operator role and tier (same as workflow_run)")
        if "/" not in req.target:
            raise ToolError("workflow target is pack/preset", code="invalid_args", retry="change_request")
    elif req.kind == "agent":
        from services.agents_v2 import spec as spec_mod

        try:
            target = spec_mod.load(req.target, ctx.pack)
        except KeyError:
            raise ToolError(f"unknown agent {req.target}", code="invalid_args", retry="change_request")
        if not tiers.at_most(target.trust_tier, ctx.tier):
            deny(f"agent {req.target} ({target.trust_tier}) outranks the spawning tier {ctx.tier}")
    elif req.kind == "tool":
        load_all()
        spec = TOOLS.get(req.target)
        if spec is None or spec.family == "bg":
            raise ToolError(f"cannot spawn tool {req.target}", code="invalid_args", retry="change_request")
        d = policy.decide(spec, ctx, args=req.args)
        if not d.allowed:
            deny(d.reason)
        if d.hitl:
            deny(f"{req.target} needs approval: call it directly, not in the background")


@tool("bg_spawn", request=SpawnReq, description="Start work without blocking this turn (a tool call, workflow, agent, or "
      "a sandboxed cmd). You get a task id now and a <task-notification> when it ends; never claim its result before.",
      tier="core", read_only=False, hitl=False, **B)
async def bg_spawn(ctx: ToolContext, req: SpawnReq):
    _check_spawn(ctx, req)
    args = {k: v for k, v in req.args.items() if not k.startswith("__")}
    try:
        tid = await runner.spawn(kind=req.kind, target=req.target, args=args, thread_id=ctx.thread_id,
                                 spawned_by=ctx.principal.actor, user_id=ctx.principal.user_id, timeout_s=req.timeout_s,
                                 principal=ctx.principal, tier=ctx.tier, budget_usd=req.budget_usd, pack=ctx.pack, clock=ctx.clock)
    except runner.BackgroundError as exc:
        raise ToolError(str(exc), code="cap", retry="later")
    return ToolResult(data={"task_id": tid, "status": "queued", "note": "result arrives as a task-notification"},
                      provenance=ctx.prov("background tasks"))


class ListReq(Req):
    status: str | None = None


@tool("bg_list", request=ListReq, description="List this thread's background tasks and their status. Use instead of "
      "guessing whether a task finished.", tier="core", **B)
def bg_list(ctx: ToolContext, req: ListReq):
    rows = runner.list_tasks(thread_id=ctx.thread_id, user_id=ctx.principal.user_id)
    return ToolResult(data=[r for r in rows if not req.status or r["status"] == req.status], provenance=ctx.prov("tasks"))


class OutReq(Req):
    task_id: str
    path: str | None = None
    tail: int | None = Field(default=None, ge=1, le=20000)


def _owned_task(ctx: ToolContext, task_id: str) -> None:
    from db.background_models import BackgroundTask
    from db.base import SessionLocal

    with SessionLocal() as db:
        task = db.get(BackgroundTask, task_id)
        if task is None or task.user_id != ctx.principal.user_id:
            raise ToolError("task not found", code="no_data", retry="never")


@tool("bg_output", request=OutReq, description="Read a finished background task's summary/output (optionally the tail). "
      "Returns status only while it runs.", tier="core", **B)
def bg_output(ctx: ToolContext, req: OutReq):
    _owned_task(ctx, req.task_id)
    try:
        out = runner.output(req.task_id, max_chars=req.tail or 8000)
    except runner.BackgroundError as exc:
        raise ToolError(str(exc), code="no_data", retry="never")
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        raise ToolError('Task output is unavailable under current source access', code='no_data', retry='never') from exc
    return ToolResult(data=out, provenance=ctx.prov("tasks", subject=req.task_id))


class CancelReq(Req):
    task_id: str


@tool("bg_cancel", request=CancelReq, description="Cancel a queued or running background task (and its workflow run).",
      tier="core", read_only=False, hitl=False, **B)
def bg_cancel(ctx: ToolContext, req: CancelReq):
    _owned_task(ctx, req.task_id)
    return ToolResult(data={"cancelled": runner.cancel(req.task_id)}, provenance=ctx.prov("tasks"))
