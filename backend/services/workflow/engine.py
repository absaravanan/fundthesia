"""Run presets: create the run record, compile, execute with the Postgres checkpointer, resume, cancel.

    run = await engine.run_preset("frontier", "frontier.events", clock=Clock.live(), params={...})
    run = await engine.resume_run(run_id)      # after a crash: continues from the last checkpoint
    engine.cancel(run_id)

``run_preset`` returns a plain dict (the ``workflow_runs`` row serialised).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from langchain_core.runnables import RunnableConfig

from db.base import SessionLocal
from db.types import new_id, now
from db.workflow_models import StepRun, WorkflowRun
from services.config.store import ConfigView
from services.llm import budget as budget_mod
from services.llm.types import Abstain
from services.workflow import runs as runs_mod
from services.workflow.trace import snapshot
from services.workflow.clock import Clock
from services.workflow.execution import RunCancelled, owned_run
from services.workflow.fingerprint import fingerprint
from services.workflow.preset import (
    Preset,
    PresetStep,
    RunState,
    compile_graph,
    decode,
    encode,
    fan_input_count,
    gather_input,
    load,
    resolve_block,
)
from services.workflow.step import CriticalStepError, DataError, StepContext, get_step, run_step

logger = logging.getLogger(__name__)



class RunBudgetExceeded(RuntimeError):
    """``caps.budget_usd`` reached between steps: the run stops (status ``failed``)."""


def _block_budget(rb: Any, ps: PresetStep) -> float | None:
    v = (rb.body or {}).get("budget_usd")
    if v is None and rb.spec is not None:
        v = rb.spec.budget_usd
    return float(v) if v is not None else None


def _cache_mode(rb: Any) -> str | None:
    if rb.spec is not None and not rb.spec.cacheable:
        return None
    return (rb.body or {}).get("cache")


def _input_key(block: str, version: int, inp: Any, params: dict[str, Any]) -> str:
    from db.types import sha256
    from infra.workspace import current_scope
    scope = current_scope()
    return sha256({"workspace": scope.workspace_id, "owner": scope.user_id, "configuration_revision": scope.configuration_revision, "config_pins": scope.config_pins, "block": block, "version": version, "input": encode(inp),
                   "params": {k: v for k, v in params.items() if k != "inputs"}})


def _cache_get(key: str) -> tuple[bool, Any]:
    from db.llm_models import BlockCache

    with SessionLocal() as db:
        row = db.get(BlockCache, key)
        if row is None:
            return False, None
        row.hits += 1
        out = row.output
        db.commit()
        return True, out


def _cache_put(key: str, block: str, version: int, value: Any, run_id: str) -> None:
    from sqlalchemy.dialects.postgresql import insert

    from db.llm_models import BlockCache

    with SessionLocal() as db:
        db.execute(insert(BlockCache).values(key=key, block=block, version=version, output=_json_safe(value),
                                             run_id=run_id).on_conflict_do_nothing(index_elements=["key"]))
        db.commit()


@dataclass
class RunEnv:
    run_id: str
    preset: Preset
    clock: Clock
    view: ConfigView
    params: dict[str, Any]
    trigger: str
    owner: Any = None
    cancelled: bool = False
    events: asyncio.Queue | None = None  # run viewer SSE (M7)
    models: dict[str, str] = field(default_factory=dict)


_ENVS: dict[tuple[str, str], RunEnv] = {}


def _env_key(run_id):
    from infra.workspace import current_scope
    return (current_scope().workspace_id, run_id)


def env(run_id: str) -> RunEnv | None:
    return _ENVS.get(_env_key(run_id))


def cancel_in_session(db, row, *, reason="cancelled by user") -> bool:
    """Close a workflow and running steps in the caller's locked transaction."""
    if row is None or row.status not in ("queued", "running", "interrupted"):
        return False
    from sqlalchemy import select
    row.status, row.ended_at, row.error, row.output = "cancelled", now(), reason, None
    for step_run in db.scalars(select(StepRun).where(StepRun.run_id == row.id, StepRun.status == 'running')):
        step_run.status, step_run.ended_at, step_run.error = 'cancelled', now(), reason
    return True


def cancel(run_id: str) -> bool:
    e = _ENVS.get(_env_key(run_id))
    if e is not None:
        e.cancelled = True
    with SessionLocal() as db:
        from sqlalchemy import select
        row = db.execute(select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update()).scalar_one_or_none()
        if cancel_in_session(db, row):
            db.commit()
            return True
    return False


def _emit(e: RunEnv, **event: Any) -> None:
    if e.events is not None:
        with contextlib.suppress(asyncio.QueueFull):
            e.events.put_nowait(event)


# ---------------------------------------------------------------------------
# Checkpointer
# ---------------------------------------------------------------------------


def _pg_url() -> str:
    from settings import DATABASE_URL

    return DATABASE_URL.replace("postgresql+psycopg://", "postgresql://").replace("postgresql+psycopg2://",
                                                                                   "postgresql://")


@contextlib.asynccontextmanager
async def postgres_checkpointer() -> AsyncIterator[Any]:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    async with AsyncPostgresSaver.from_conn_string(_pg_url()) as saver:
        await saver.setup()
        yield saver


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------


def make_node(ps: PresetStep, p: Preset, execution=None):
    async def node(state: RunState, config: RunnableConfig) -> dict:
        run_id = config["configurable"]["thread_id"]
        e = execution or _ENVS[_env_key(run_id)]
        with SessionLocal() as status_db:
            stored = status_db.get(WorkflowRun, run_id)
            cancelled = stored is not None and stored.status == "cancelled"
        if e.cancelled or cancelled:
            raise RunCancelled(run_id)
        run_cap = p.caps.get("budget_usd")
        run_left: float | None = None
        if run_cap is not None:
            with SessionLocal() as db:
                spent = runs_mod.run_cost(db, run_id)
            run_left = float(run_cap) - spent
            if run_left <= 0:
                raise RunBudgetExceeded(f"run cost {spent:.4f} reached caps.budget_usd={run_cap} before step {ps.id}")
        rb = resolve_block(e.view, ps)
        outputs = state.get("outputs") or {}
        if ps.fan_out:
            if state.get("fan_empty"):
                with SessionLocal() as db:
                    row = runs_mod.start_step(db, run_id, ps.id, rb.kind, items_in=0)
                    runs_mod.finish_step(db, row, status="skipped", detail={"reason": "empty fan-out input", "trace": {"version": 1, "input": snapshot([]), "output": snapshot([])}})
                    db.commit()
                return {"outputs": {ps.id: {"__fan_empty__": True}}}
            inp, idx = decode(state.get("fan_item")), state.get("fan_index", 0)
        else:
            inp, idx = gather_input(outputs, ps, p), None
        spec = rb.spec
        ctx = StepContext(run_id=run_id, workflow=p.ref, step_id=ps.id, clock=e.clock, view=e.view, spec=spec,
                          params={**e.params, **ps.params}, block=rb.body, fan_index=idx,
                          worker=os.getenv("HOSTNAME_WORKER", "local"), execution_owner=e.owner)
        if rb.forced:
            ctx.notes["policy"] = rb.forced
        ctx.notes["trace"] = {"version": 1, "input": snapshot(inp, spec.input), "output": {"recorded": False}}
        n_in = len(inp) if isinstance(inp, list) else (0 if inp is None else 1)
        with SessionLocal() as db:
            srow = runs_mod.start_step(db, run_id, ps.id, rb.kind, items_in=n_in, fan_index=idx)
            srow.detail = dict(ctx.notes)
            db.commit()
            srow_id = srow.id
        _emit(e, type="step_start", step=ps.id, fan_index=idx)
        critical = ps.critical if ps.critical is not None else None
        block_cap = _block_budget(rb, ps)
        if p.caps.get("step_budget_usd") is not None:
            block_cap = float(p.caps["step_budget_usd"])
        caps = [c for c in (block_cap, run_left) if c is not None]
        cap = min(caps) if caps else None
        cache_key = None
        # `cache: by_input_hash` — deterministic blocks: the engine skips the block when (block, version, input,
        # params) was computed before. llm / agent blocks: the input that matters is the rendered prompt (their
        # step inputs are usually ids whose content changes), so the gateway's response cache — keyed on the
        # rendered messages and resolved settings — is the input-hash cache; the engine does not skip them.
        if _cache_mode(rb) == "by_input_hash" and rb.kind == "deterministic":
            cache_key = _input_key(rb.block, ctx.unit_version(), inp, ctx.params)
        try:
            hit, cached = (await asyncio.to_thread(_cache_get, cache_key)) if cache_key else (False, None)
            if hit:
                out, attempts, err = decode(cached), 0, None
                ctx.notes["cache"] = "hit"
            else:
                with budget_mod.step_budget(cap, label=f"block {rb.block}") as sb:
                    out, attempts, err = await run_step(spec, ctx, inp, kind=rb.kind, critical=critical)
                    if isinstance(out, Abstain) and rb.fallback:
                        fb_kind, _, fb_name = rb.fallback.partition(":")
                        fb = get_step(fb_name or fb_kind)
                        ctx.notes["fallback"] = fb.name
                        out, a2, err = await run_step(fb, ctx, inp, kind=fb.kind, critical=critical)
                        attempts += a2
                if sb is not None:
                    ctx.notes["budget"] = {"cap_usd": round(sb.cap_usd, 6), "spent_usd": round(sb.spent_usd, 6),
                                           "refused_calls": sb.refused,
                                           "source": ("preset_step_override" if p.caps.get("step_budget_usd") is not None else "block") if cap == block_cap else "run"}
                    if sb.exceeded and not isinstance(out, Abstain):
                        out = Abstain("budget_exceeded", f"block spent {sb.spent_usd:.4f} > {sb.cap_usd}",
                                      degraded=True)
                if cache_key and not isinstance(out, Abstain) and err is None:
                    await asyncio.to_thread(_cache_put, cache_key, rb.block, ctx.unit_version(), encode(out), run_id)
                    ctx.notes["cache"] = "stored"
        except (CriticalStepError, DataError) as exc:
            with SessionLocal() as db:
                row = db.get(StepRun, srow_id)
                runs_mod.finish_step(db, row, status="failed", error=str(exc)[:2000], detail=ctx.notes)
                db.commit()
            _emit(e, type="step_end", step=ps.id, status="failed", error=str(exc)[:300])
            raise
        status = "abstained" if isinstance(out, Abstain) else "succeeded"
        n_out = len(out) if isinstance(out, list) else (0 if out is None or isinstance(out, Abstain) else 1)
        detail = dict(ctx.notes)
        detail["trace"] = {**detail["trace"], "output": snapshot(out, spec.output)}
        if ps.fan_out is False and isinstance(out, Abstain):
            detail["abstain"] = {"reason": out.reason, "detail": out.detail}
        with SessionLocal() as db:
            row = db.get(StepRun, srow_id)
            runs_mod.finish_step(db, row, status=status, items_out=n_out,
                                 abstained=1 if isinstance(out, Abstain) else int(detail.get("abstained", 0)),
                                 dropped=int(detail.get("dropped", 0)), error=err, attempts=attempts, detail=detail)
            db.commit()
        _emit(e, type="step_end", step=ps.id, status=status, fan_index=idx, items_out=n_out)
        value = encode(out)
        if ps.fan_out:
            return {"outputs": {ps.id: {"__fan__": idx, "v": value}}}
        return {"outputs": {ps.id: value}}

    return node


def _finalise_fan_steps(run_id: str, p: Preset) -> None:
    """One aggregate step_runs row per fan-out step (cost from llm_calls, counts from the fan rows)."""
    from sqlalchemy import select

    with SessionLocal() as db:
        for s in p.steps:
            if not s.fan_out:
                continue
            rows = db.execute(select(StepRun).where(StepRun.run_id == run_id, StepRun.step == s.id,
                                                    StepRun.fan_index.is_not(None))).scalars().all()
            agg = db.execute(select(StepRun).where(StepRun.run_id == run_id, StepRun.step == s.id,
                                                   StepRun.fan_index.is_(None))).scalars().first()
            if agg is None:
                agg = runs_mod.start_step(db, run_id, s.id, rows[0].kind if rows else "deterministic")
            status = "succeeded" if rows and all(r.status == "succeeded" for r in rows) else (
                "skipped" if not rows and agg.status == "skipped" else ("abstained" if rows else agg.status))
            runs_mod.finish_step(db, agg, status=status, items_out=sum(1 for r in rows if r.status == "succeeded"),
                                 abstained=sum(1 for r in rows if r.status == "abstained"),
                                 detail={**(agg.detail or {}), "fan_rows": len(rows)})
            agg.items_in = len(rows)
        db.commit()


# ---------------------------------------------------------------------------
# Run / resume
# ---------------------------------------------------------------------------


def _prepin(view: ConfigView, p: Preset) -> dict[str, str]:
    """Pin every block/prompt the preset references and resolve their models up front."""
    from services.llm.gateway import resolve_for

    models: dict[str, str] = {}
    for s in p.steps:
        try:
            rb = resolve_block(view, s)
        except KeyError:
            continue
        prompt_key = None
        if rb.body:
            prompt_key = rb.body["impl"].get("prompt")
        if rb.spec is not None:
            prompt_key = prompt_key or rb.spec.prompt
            for dep in rb.spec.config_deps:
                kind, key = dep.split("/", 1)
                if key == "*":
                    view.list(kind)
                elif view.has(kind, key):
                    view.get(kind, key)
        if prompt_key and view.has("prompt", prompt_key):
            view.get("prompt", prompt_key)
        if rb.kind in ("llm", "agent"):
            profile = (rb.spec.profile if rb.spec else None) or "extract"
            try:
                models[s.id] = resolve_for(profile, view=view,
                                           block_llm=(rb.body or {}).get("impl", {}).get("llm")).model
            except Exception:  # noqa: BLE001 - reported at call time
                pass
    return models


@owned_run
async def _execute(e: RunEnv, graph_input: Any, checkpointer: Any) -> dict[str, Any]:
    p = e.preset
    graph = compile_graph(p, lambda ps, preset: make_node(ps, preset, e), checkpointer=checkpointer)
    config = {"configurable": {"thread_id": e.run_id}, "recursion_limit": int(p.caps.get("max_rounds", 100))}
    _ENVS[_env_key(e.run_id)] = e
    status, error, output = "succeeded", None, None
    try:
        if p.caps.get("max_concurrency") is not None:
            concurrency = int(p.caps["max_concurrency"])
            if not 1 <= concurrency <= 64:
                raise ValueError("caps.max_concurrency must be between 1 and 64")
            config["max_concurrency"] = concurrency
        budget = p.caps.get("budget_usd")
        if p.caps.get("step_budget_usd") is not None:
            step_cap = float(p.caps["step_budget_usd"])
            if not math.isfinite(step_cap) or step_cap <= 0 or budget is None or step_cap > float(budget):
                raise ValueError("caps.step_budget_usd must be positive and no greater than the run cap")
        # Finish checkpoint persistence before starting the next superstep.
        # The async default can lose a completed predecessor on abrupt exit,
        # causing resume to repeat work and overwrite its original outputs.
        final = await graph.ainvoke(graph_input, config=config, durability="sync")
        outs = final.get("outputs") or {}
        terminal = [s.id for s in p.steps if not any(s.id in t.preds for t in p.steps)]
        output = {sid: outs.get(sid) for sid in terminal}
        if budget is not None:
            with SessionLocal() as db:
                if runs_mod.run_cost(db, e.run_id) > float(budget):
                    status, error = "degraded", f"run cost exceeded caps.budget_usd={budget}"
    except RunCancelled:
        status, error = "cancelled", "cancelled by user"
    except RunBudgetExceeded as exc:
        status, error = "failed", str(exc)[:2000]
    except (CriticalStepError, DataError) as exc:
        status, error = "failed", str(exc)[:2000]
    except Exception as exc:  # noqa: BLE001
        logger.exception("run %s crashed", e.run_id)
        status, error = "failed", f"{type(exc).__name__}: {exc}"[:2000]
    finally:
        _ENVS.pop(_env_key(e.run_id), None)
    if status != "cancelled":
        try:
            _finalise_fan_steps(e.run_id, p)
        except RunCancelled:
            status, error, output = "cancelled", "cancelled by user", None
    fp = fingerprint(preset=p.ref, pins=e.view.pins, models=e.models, inputs={"inputs": e.params.get("inputs"), "sources": e.params.get("_source_manifest", [])},
                     clock=e.clock.to_dict())
    with SessionLocal() as db:
        db.info["workflow_terminal"] = True
        row = runs_mod.finish_run(db, e.run_id, status=status, error=error, output=_json_safe(output),
                                  attempt_token=e.owner.attempt, fingerprint=fp, pins={"config": e.view.pins, "models": e.models, "sources": e.params.get("_source_manifest", [])})
        db.commit()
        result = _serialise(row)
    _emit(e, type="run_end", status=result["status"])
    return result


def _json_safe(v: Any) -> Any:
    import json

    try:
        json.dumps(v, default=str)
        return json.loads(json.dumps(v, default=str))
    except Exception:  # noqa: BLE001
        return {"repr": repr(v)[:2000]}


def _serialise(row: WorkflowRun) -> dict[str, Any]:
    return {"id": row.id, "preset": row.preset, "status": row.status, "fingerprint": row.fingerprint,
            "cost_usd": row.cost_usd, "error": row.error, "output": row.output, "clock": row.clock,
            "pins": row.pins, "trigger": row.trigger}


async def run_preset(pack: str, key: str, *, clock: Clock | None = None, params: dict[str, Any] | None = None,
                     trigger: str = "api", triggered_by: str | None = None, pins: dict[str, int] | None = None,
                     run_id: str | None = None, checkpointer: Any = None, schedule_run_id: str | None = None,
                     events: asyncio.Queue | None = None, preset_body: dict | None = None) -> dict[str, Any]:
    db = SessionLocal()
    view = ConfigView(db=db, pack=pack, pins=dict(pins or {}), frozen=pins is not None)
    try:
        from db.workspace_models import Workspace
        from infra.workspace import current_scope
        from services.auth.service import in_service_context
        from services.workspaces import active_config
        scope = current_scope()
        if scope.user_id:
            policy = active_config(db, db.get(Workspace, scope.workspace_id)).body["publication"]
            if not in_service_context() or not policy["scheduled_publication"] or policy["review_required"]:
                trigger, triggered_by = "agent", f"user:{scope.user_id}"
        elif scope.workspace_id != "frontier":
            raise PermissionError("workspace workflow execution requires an explicit actor")
        if preset_body is not None:
            from services.workflow.preset import from_body

            p = from_body(preset_body, pack=pack, version=0)
        else:
            p = load(view, key)
        if any(resolve_block(view, s).spec.requires_private_run for s in p.steps):
            from services.auth.service import execution_principal
            from services.investments import access
            from services.investments.workflow_previews import require_pack
            principal = execution_principal()
            access.writer(db, principal)
            require_pack(principal, pack)
            trigger, triggered_by = "agent", f"user:{scope.user_id}"
        models = _prepin(view, p)
        if clock is None and p.clock.get("mode", "live") == "live" and p.clock.get("ingest_before_clock") and not (params or {}).get("skip_sync"):
            from services.workspaces.monitor import sync_configured_sources
            # Pin configuration, finish ingestion, then start one immutable
            # analysis clock. Fresh source bytes are not backdated into a run
            # whose cutoff preceded their arrival. Replays never enter here.
            view.body("rules", "monitor")
            db.commit()
            prepared = await sync_configured_sources(view)
            params = {**(params or {}), "skip_sync": True, "prepared_sources": prepared}
        clock = clock or (Clock.live(window_days=int(p.clock.get("window_days", 1))))
        rid = run_id or new_id("run")
        fp = fingerprint(preset=p.ref, pins=view.pins, models=models, inputs=(params or {}).get("inputs"),
                         clock=clock.to_dict())
        runs_mod.create_run(db, preset=p.ref, clock=clock.to_dict(), fingerprint=fp,
                            pins={"config": view.pins, "models": models}, params=params or {}, trigger=trigger,
                            triggered_by=triggered_by, schedule_run_id=schedule_run_id, run_id=rid)
        task_id = (params or {}).get("background_task_id")
        if task_id:
            from sqlalchemy import select

            from db.background_models import BackgroundTask
            task = db.execute(select(BackgroundTask).where(BackgroundTask.id == task_id).with_for_update()).scalar_one()
            if task.cancel_requested_at:
                raise RunCancelled(task_id)
            if task.kind == 'investment_preview' and (task.status != 'running'
                    or task.attempt_token != (params or {}).get('background_task_attempt')):
                raise RunCancelled('investment preview background attempt is no longer active')
            task.workflow_run_id = rid
        if preset_body is not None:
            row = db.get(WorkflowRun, rid)
            row.params = {**(params or {}), "__preset_body__": preset_body}
        db.commit()
        e = RunEnv(run_id=rid, preset=p, clock=clock, view=view, params=params or {}, trigger=trigger, events=events,
                   models=models)
        if checkpointer is not None:
            return await _execute(e, {"outputs": {}, "log": []}, checkpointer)
        async with postgres_checkpointer() as cp:
            return await _execute(e, {"outputs": {}, "log": []}, cp)
    finally:
        db.close()


async def resume_run(run_id: str, *, checkpointer: Any = None, events: asyncio.Queue | None = None, queued_only: bool = False
                     ) -> dict[str, Any]:
    """Continue a killed/interrupted run from its last checkpoint with its original clock and pins."""
    db = SessionLocal()
    try:
        from sqlalchemy import select

        row = db.execute(select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update()).scalar_one_or_none()
        if row is None:
            raise KeyError(run_id)
        if queued_only and row.status != "queued":
            return {"id": run_id, "status": row.status, "skipped": True}
        pack, rest = row.preset.split("/", 1)
        name, _, version = rest.rpartition("@")
        params = dict(row.params or {})
        body = params.pop("__preset_body__", None)
        view = ConfigView(db=db, pack=pack, pins=dict((row.pins or {}).get("config") or {}), frozen=False)
        if body is not None:
            from services.workflow.preset import from_body

            p = from_body(body, pack=pack, version=0)
        else:
            from services.config.store import get_version
            from services.workflow.preset import from_body

            prow = get_version(db, pack, "preset", name, int(version))
            p = from_body(prow.body, pack=pack, version=prow.version)
        if row.status in ("cancelled", "succeeded", "degraded"):
            raise RunCancelled("terminal workflow cannot resume")
        db.commit()
        e = RunEnv(run_id=run_id, preset=p, clock=Clock.from_dict(row.clock), view=view, params=params,
                   trigger=row.trigger, events=events, models=dict((row.pins or {}).get("models") or {}))
        if checkpointer is not None:
            return await _execute(e, None, checkpointer)
        async with postgres_checkpointer() as cp:
            return await _execute(e, None, cp)
    finally:
        db.close()


def describe_fan(state_outputs: dict[str, Any], ps: PresetStep, p: Preset) -> dict[str, int]:
    n, capped = fan_input_count(state_outputs, ps, p)
    return {"inputs": n, "dispatched": capped, "capped": n - capped}
