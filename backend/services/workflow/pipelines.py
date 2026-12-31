"""Presets as scheduler pipelines: schedules, retries, DLQ and run history are reused as they are.

A schedule targets pipeline ``workflow.preset`` with args ``{pack, preset, params, window_days}``;
the schedule run links to the workflow run through ``schedule_runs.workflow_run_id``.
"""

from __future__ import annotations

from typing import Any

from infra.scheduler.pipelines import RunContext, register_pipeline


@register_pipeline(
    "workflow.preset",
    description="Run a workflow preset from a pack (YAML preset compiled to LangGraph).",
    params_schema={
        "type": "object",
        "required": ["pack", "preset"],
        "properties": {
            "pack": {"type": "string", "title": "Pack"},
            "preset": {"type": "string", "title": "Preset key"},
            "params": {"type": "object", "title": "Run params"},
            "window_days": {"type": "integer", "title": "Window (days)"},
        },
    },
    queue="pipelines",
)
async def run_preset_pipeline(ctx: RunContext, *, pack: str, preset: str, params: dict[str, Any] | None = None,
                              window_days: int | None = None) -> dict[str, Any]:
    from db.base import SessionLocal
    from db.platform_models import ScheduleRun
    from services.workflow import engine
    from services.workflow.clock import Clock

    clock = Clock.live(window_days=window_days) if window_days else None
    run = await engine.run_preset(pack, preset, clock=clock, params=params or {}, trigger="schedule",
                                  triggered_by=ctx.schedule_id, schedule_run_id=ctx.run_id)
    with SessionLocal() as db:
        sr = db.get(ScheduleRun, ctx.run_id)
        if sr is not None:
            sr.workflow_run_id = run["id"]
            db.commit()
    ctx.log("workflow.done", workflow_run_id=run["id"], status=run["status"])
    if run["status"] == "failed":
        raise RuntimeError(f"workflow run {run['id']} failed: {run['error']}")
    return {"workflow_run_id": run["id"], "status": run["status"], "fingerprint": run["fingerprint"],
            "cost_usd": run["cost_usd"], "summary": f"{preset}: {run['status']}"}
