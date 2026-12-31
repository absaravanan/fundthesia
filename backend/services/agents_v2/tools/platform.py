"""Platform operations (18): ``connector`` (4), ``workflow`` (7 incl. graph, plan_run), ``schedule`` (7), wrapping
the copied scheduler and connector code. Writes are operator-tier and behind HITL."""

from __future__ import annotations

from typing import Any

from pydantic import Field
from sqlalchemy import select

from db.base import SessionLocal
from db.platform_models import Connection, Schedule, ScheduleRun
from db.workflow_models import StepRun, WorkflowRun
from services.agents_v2.tools.base import TRUST_OPERATOR, Req, ToolContext, ToolError, ToolResult, tool
from services.workflow.clock import parse_dt

R = dict(provider="platform", evidence=False)
W = dict(provider="platform", evidence=False, read_only=False, trust_tiers=TRUST_OPERATOR)


class ConnListReq(Req):
    type: str | None = None
    pack: str | None = None


@tool("connector_list", request=ConnListReq, family="connector", description="List configured source connections "
      "(type, entity, enabled, health). Read-only; use connector_status for one source.", **R)
def connector_list(ctx: ToolContext, req: ConnListReq):
    from infra.connectors.runtime import connection_health

    with SessionLocal() as db:
        q = select(Connection).where(Connection.category != "mcp")
        if req.type:
            q = q.where(Connection.connector_type == req.type)
        rows = db.execute(q).scalars().all()
    rows = [r for r in rows if not req.pack or req.pack in (r.tags or [])]
    return ToolResult(data=[{"id": r.connection_id, "type": r.connector_type, "name": r.name, "enabled": r.is_enabled,
                             "entity": (r.meta or {}).get("entity"), "health": connection_health(r)} for r in rows],
                      provenance=ctx.prov("connections"))


class SrcReq(Req):
    source_id: str


@tool("connector_status", request=SrcReq, family="connector", description="One connection's health: last sync, last "
      "item, failures, expected cadence vs reality. Read-only.", **R)
def connector_status(ctx: ToolContext, req: SrcReq):
    from infra.connectors.runtime import connection_health

    with SessionLocal() as db:
        r = db.get(Connection, req.source_id)
        if r is None:
            raise ToolError("unknown source", code="no_data", retry="never")
        return ToolResult(data={"id": r.connection_id, "type": r.connector_type, "health": connection_health(r),
                                "last_success_at": str(r.last_success_at), "last_item_at": str(r.last_item_at),
                                "consecutive_failures": r.consecutive_failures}, provenance=ctx.prov("connections"))


class RunReq(Req):
    source_id: str
    since: str | None = None
    until: str | None = None


@tool("connector_run", request=RunReq, family="connector", description="Sync (or backfill from `since`) one connection "
      "now as a background job. Side effect: costs requests and possibly money; needs approval.", async_=True, **W)
async def connector_run(ctx: ToolContext, req: RunReq):
    from infra.connectors.tasks import sync_connection_job
    from infra.jobs.runtime import defer

    days = (ctx.as_of - parse_dt(req.since)).days if req.since else None
    job = await defer(sync_connection_job, connection_id=req.source_id, trigger="agent", backfill_days=days)
    return ToolResult(data={"job_id": job, "source_id": req.source_id}, provenance=ctx.prov("jobs"))


class TestReq(Req):
    source_config: dict[str, Any]


@tool("connector_test", request=TestReq, family="connector", description="Dry-run a source config (connector type + "
      "config) without saving it: check() plus one batch preview. Used by pack_builder before proposing a source.", **R)
async def connector_test(ctx: ToolContext, req: TestReq):
    from infra.connectors.runtime import check_config

    sc = req.source_config
    res = await check_config(sc["connector_type"], sc.get("config") or {}, {})
    return ToolResult(data={"ok": res.ok, "message": res.message}, provenance=ctx.prov("connector check"))


class WfListReq(Req):
    pack: str | None = None


@tool("workflow_list", request=WfListReq, family="workflow", description="List workflow presets (active) per pack with "
      "their steps. Read-only.", **R)
def workflow_list(ctx: ToolContext, req: WfListReq):
    from services.config.store import list_objects

    with SessionLocal() as db:
        rows = list_objects(db, req.pack, "preset")
    return ToolResult(data=[{"pack": r.pack, "preset": r.key, "version": r.version,
                             "steps": [s["id"] for s in r.body["steps"]]} for r in rows], provenance=ctx.prov("config"))


class WfRunReq(Req):
    preset: str = Field(description="pack/preset")
    params: dict[str, Any] = Field(default_factory=dict)
    clock: str = Field(default="live", description="live | replay(<iso date>[,days])")


@tool("workflow_run", request=WfRunReq, family="workflow", description="Start a preset run (live or replay) as a "
      "background job; returns the run id. Side effect; needs approval.", async_=True, **W)
async def workflow_run(ctx: ToolContext, req: WfRunReq):
    from infra.jobs.runtime import defer
    from services.workflow.tasks import run_preset_task

    pack, preset = req.preset.split("/", 1)
    replay, days = None, None
    if req.clock.startswith("replay("):
        inner = req.clock[7:-1].split(",")
        replay, days = inner[0], int(inner[1]) if len(inner) > 1 else 1
    from db.types import new_id

    rid = new_id("run")
    await defer(run_preset_task, pack=pack, preset=preset, params=req.params, run_id=rid, trigger="agent",
                triggered_by=ctx.principal.actor, replay_as_of=replay, window_days=days)
    return ToolResult(data={"run_id": rid}, provenance=ctx.prov("workflow engine"))


class RunIdReq(Req):
    run_id: str


@tool("workflow_status", request=RunIdReq, family="workflow", description="Status of a workflow run: steps, items in/out, "
      "cost, errors, fingerprint. Read-only.", **R)
def workflow_status(ctx: ToolContext, req: RunIdReq):
    with SessionLocal() as db:
        r = db.get(WorkflowRun, req.run_id)
        if r is None:
            raise ToolError("unknown run", code="no_data", retry="never")
        steps = db.execute(select(StepRun).where(StepRun.run_id == r.id, StepRun.fan_index.is_(None))).scalars().all()
    return ToolResult(data={"id": r.id, "preset": r.preset, "status": r.status, "cost_usd": r.cost_usd,
                            "fingerprint": r.fingerprint, "error": r.error,
                            "steps": [{"step": s.step, "status": s.status, "in": s.items_in, "out": s.items_out,
                                       "cost": s.cost_usd} for s in steps]}, provenance=ctx.prov("workflow runs"))


@tool("workflow_graph", request=RunIdReq, family="workflow", description="The run's step graph as Mermaid, coloured by "
      "step status (run viewer). Read-only; use workflow_status for numbers.", **R)
def workflow_graph(ctx: ToolContext, req: RunIdReq):
    from services.config.store import get_version
    from services.workflow.preset import from_body, mermaid

    with SessionLocal() as db:
        r = db.get(WorkflowRun, req.run_id)
        if r is None:
            raise ToolError("unknown run", code="no_data", retry="never")
        pack, rest = r.preset.split("/", 1)
        name, _, ver = rest.rpartition("@")
        body = (r.params or {}).get("__preset_body__") or get_version(db, pack, "preset", name, int(ver)).body
        status = {s.step: s.status for s in db.execute(select(StepRun).where(StepRun.run_id == r.id,
                                                                             StepRun.fan_index.is_(None)).order_by(StepRun.started_at, StepRun.id)).scalars()}
    return ToolResult(data={"mermaid": mermaid(from_body(body, pack=pack), status)}, provenance=ctx.prov("workflow runs"))


@tool("workflow_cancel", request=RunIdReq, family="workflow", description="Cancel a running workflow. Side effect; "
      "needs approval.", **W)
def workflow_cancel(ctx: ToolContext, req: RunIdReq):
    from services.workflow import engine

    return ToolResult(data={"cancelled": engine.cancel(req.run_id)}, provenance=ctx.prov("workflow engine"))


class ResumeReq(Req):
    run_id: str
    approval: dict[str, Any] | None = None


@tool("workflow_resume", request=ResumeReq, family="workflow", description="Resume a killed or interrupted run from its "
      "checkpoint (optionally with an approval payload). Side effect; needs approval.", async_=True, **W)
async def workflow_resume(ctx: ToolContext, req: ResumeReq):
    from infra.jobs.runtime import defer
    from services.workflow.tasks import resume_task

    await defer(resume_task, run_id=req.run_id)
    return ToolResult(data={"resumed": req.run_id}, provenance=ctx.prov("workflow engine"))


class SchedListReq(Req):
    target_kind: str | None = None


@tool("schedule_list", request=SchedListReq, family="schedule", description="List schedules (cron, target, next fire, "
      "last status). Read-only.", **R)
def schedule_list(ctx: ToolContext, req: SchedListReq):
    from infra.scheduler.service import serialize_schedule

    with SessionLocal() as db:
        q = select(Schedule)
        if req.target_kind:
            q = q.where(Schedule.target_kind == req.target_kind)
        return ToolResult(data=[serialize_schedule(s) for s in db.execute(q).scalars()], provenance=ctx.prov("scheduler"))


class HistReq(Req):
    schedule_id: str | None = None
    since: str | None = None
    status: str | None = None


@tool("schedule_history", request=HistReq, family="schedule", description="Recent schedule runs (status, duration, cost, "
      "error), filterable. Read-only.", **R)
def schedule_history(ctx: ToolContext, req: HistReq):
    from infra.scheduler.service import serialize_run

    with SessionLocal() as db:
        q = select(ScheduleRun).order_by(ScheduleRun.created_at.desc()).limit(100)
        if req.schedule_id:
            q = q.where(ScheduleRun.schedule_id == req.schedule_id)
        if req.status:
            q = q.where(ScheduleRun.status == req.status)
        if req.since:
            q = q.where(ScheduleRun.created_at >= parse_dt(req.since))
        return ToolResult(data=[serialize_run(r) for r in db.execute(q).scalars()], provenance=ctx.prov("scheduler"))


class CreateReq(Req):
    cron: str
    tz: str = "UTC"
    target_kind: str = "pipeline"
    target: str
    target_args: dict[str, Any] = Field(default_factory=dict)
    catchup: str = "once"
    retry: int = 3
    timeout_s: int = 900
    notify: dict[str, Any] = Field(default_factory=dict)
    name: str | None = None


@tool("schedule_create", request=CreateReq, family="schedule", description="Create a cron schedule for a pipeline or "
      "connector. Side effect; validated by the scheduler; needs approval.", **W)
def schedule_create(ctx: ToolContext, req: CreateReq):
    from db.types import new_id
    from infra.scheduler.service import compute_initial_next_run, validate_schedule_fields

    data = validate_schedule_fields({"cron": req.cron, "timezone": req.tz, "target_kind": req.target_kind,
                                     "target": req.target, "target_args": req.target_args, "catchup": req.catchup,
                                     "retry_max": req.retry, "timeout_s": req.timeout_s, "notify": req.notify,
                                     "name": req.name or f"{req.target} {req.cron}"})
    sid = new_id("sched")
    with SessionLocal() as db:
        row = Schedule(schedule_id=sid, slug=sid, owner_user_id=ctx.principal.user_id, **{k: v for k, v in data.items()
                                                                                          if hasattr(Schedule, k)})
        compute_initial_next_run(row)
        db.add(row)
        db.commit()
    return ToolResult(data={"schedule_id": sid}, provenance=ctx.prov("scheduler"))


class UpdReq(Req):
    schedule_id: str
    changes: dict[str, Any]


@tool("schedule_update", request=UpdReq, family="schedule", description="Change a schedule's cron, args, retry or notify "
      "settings. Side effect; needs approval.", **W)
def schedule_update(ctx: ToolContext, req: UpdReq):
    allowed = {"cron", "timezone", "target_args", "catchup", "retry_max", "timeout_s", "notify", "name"}
    bad = set(req.changes) - allowed
    if bad:
        raise ToolError(f"cannot change {sorted(bad)}", code="invalid_args", retry="change_request")
    with SessionLocal() as db:
        row = db.get(Schedule, req.schedule_id)
        if row is None:
            raise ToolError("unknown schedule", code="no_data", retry="never")
        for k, v in req.changes.items():
            setattr(row, k, v)
        db.commit()
    return ToolResult(data={"updated": req.schedule_id}, provenance=ctx.prov("scheduler"))


class SidReq(Req):
    schedule_id: str
    active: bool = False


@tool("schedule_pause", request=SidReq, family="schedule", description="Pause a schedule (active=true resumes; prefer "
      "schedule_resume). Side effect; needs approval.", **W)
def schedule_pause(ctx: ToolContext, req: SidReq):
    from infra.scheduler.service import set_active

    with SessionLocal() as db:
        row = db.get(Schedule, req.schedule_id)
        if row is None:
            raise ToolError("unknown schedule", code="no_data", retry="never")
        set_active(db, row, req.active)
        db.commit()
    return ToolResult(data={"schedule_id": req.schedule_id, "active": req.active}, provenance=ctx.prov("scheduler"))


class NowReq(Req):
    schedule_id: str


@tool("schedule_run_now", request=NowReq, family="schedule", description="Fire a schedule once now (manual trigger). "
      "Side effect; needs approval.", async_=True, **W)
async def schedule_run_now(ctx: ToolContext, req: NowReq):
    from infra.scheduler.service import run_now

    rid = await run_now(req.schedule_id, user_id=ctx.principal.user_id)
    return ToolResult(data={"run_id": rid}, provenance=ctx.prov("scheduler"))


class ResumeSchedReq(Req):
    schedule_id: str


@tool("schedule_resume", request=ResumeSchedReq, family="schedule", description="Resume a paused schedule; the next "
      "fire is recomputed from now (no burst of missed runs beyond its catch-up policy). Side effect; needs approval.",
      **W)
def schedule_resume(ctx: ToolContext, req: ResumeSchedReq):
    from infra.scheduler.service import set_active

    with SessionLocal() as db:
        row = db.get(Schedule, req.schedule_id)
        if row is None:
            raise ToolError("unknown schedule", code="no_data", retry="never")
        set_active(db, row, True)
        db.commit()
    return ToolResult(data={"schedule_id": req.schedule_id, "active": True}, provenance=ctx.prov("scheduler"))


class PlanRunReq(Req):
    goal: str = Field(max_length=2000)
    pack: str | None = None
    budget_usd: float = Field(default=1.0, gt=0, le=3.0)
    save_as: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_.]{2,60}$")
    run: bool = True


@tool("workflow_plan_run", request=PlanRunReq, family="workflow", description="Planner preset: the planner agent "
      "builds a DAG over the block catalog for an open-ended goal; code validates types, budget and hard limits; the "
      "engine runs it like any preset; optionally saved as a preset draft. Side effect and cost; needs approval.",
      async_=True, **W)
async def workflow_plan_run(ctx: ToolContext, req: PlanRunReq):
    from services.workflow.planner import plan_and_run

    out = await plan_and_run(req.goal, pack=req.pack or ctx.pack, budget_usd=req.budget_usd, save_as=req.save_as,
                             principal=ctx.principal, run=req.run)
    if out.get("error"):
        raise ToolError(f"{out['error']}: {'; '.join(out.get('problems') or [])}"[:800], code="invalid_plan",
                        retry="change_request")
    run = out.get("run") or {}
    return ToolResult(data={"plan": out["plan"], "run_id": run.get("id"), "status": run.get("status"),
                            "draft_id": out.get("draft_id")}, provenance=ctx.prov("planner"))
