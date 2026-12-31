"""Procrastinate tasks for workflow runs deferred from the API, agents or the UI."""

from __future__ import annotations

from typing import Any

from infra.jobs.policy import JobPolicy
from infra.jobs.runtime import platform_task


@platform_task(name="workflow.run_preset", queue="pipelines", policy=JobPolicy(max_retries=0, timeout_s=6 * 3600))
async def run_preset_task(*, pack: str, preset: str, params: dict[str, Any] | None = None,
                          run_id: str | None = None, trigger: str = "api", triggered_by: str | None = None,
                          replay_as_of: str | None = None, window_days: int | None = None) -> dict[str, Any]:
    from services.workflow import engine
    from services.workflow.clock import Clock

    clock = None
    if replay_as_of:
        clock = Clock.replay(replay_as_of, window_days=window_days or 1)
    elif window_days:
        clock = Clock.live(window_days=window_days)
    return await engine.run_preset(pack, preset, clock=clock, params=params or {}, run_id=run_id, trigger=trigger,
                                   triggered_by=triggered_by)


@platform_task(name="workflow.resume", queue="pipelines", policy=JobPolicy(max_retries=0, timeout_s=6 * 3600))
async def resume_task(*, run_id: str) -> dict[str, Any]:
    from services.workflow import engine

    try:
        return await engine.resume_run(run_id, queued_only=True)
    except Exception as exc:
        from db.base import SessionLocal
        from db.types import now
        from db.workflow_models import WorkflowRun

        with SessionLocal() as db:
            row = db.get(WorkflowRun, run_id)
            if row is not None and row.status in ("queued", "running"):
                row.status, row.error, row.ended_at = "failed", str(exc)[:2000], now()
                db.commit()
        raise
