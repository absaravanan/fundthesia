"""Procrastinate tasks for Scheduler v2 (run in the worker)."""

from __future__ import annotations

import logging
from typing import Any

from procrastinate import JobContext

from infra.jobs.app import app
from infra.jobs.execution import EXECUTION_KWARG, bind_execution
from infra.jobs.policy import POLICY_KWARG, JobPolicy, PlatformRetryStrategy
from infra.jobs.system_user import run_as_system
from infra.workspace import current_scope
from services.auth.service import workspace_service

logger = logging.getLogger(__name__)

_DEFAULT_RUN_POLICY = JobPolicy(max_retries=3, backoff_base_s=30, timeout_s=900)


@app.task(
    name="scheduler.execute_run",
    queue="default",
    pass_context=True,
    retry=PlatformRetryStrategy(_DEFAULT_RUN_POLICY),
)
async def execute_schedule_run(context: JobContext, *, run_id: str, **kwargs: Any) -> dict[str, Any]:
    with bind_execution(kwargs.get(EXECUTION_KWARG)):
        # The envelope first revalidates the schedule initiator. Shared source
        # monitoring then runs without access to that human's private material.
        # Owner-bound agent reviews retain the captured human identity; shared
        # collectors continue to use the separate workspace service identity.
        import asyncio

        from db.base import SessionLocal
        from db.platform_models import Schedule, ScheduleRun
        def is_agent():
            with SessionLocal() as db:
                run = db.get(ScheduleRun, run_id)
                schedule = db.get(Schedule, run.schedule_id) if run else None
                return schedule is not None and schedule.target_kind == 'agent'
        if await asyncio.to_thread(is_agent):
            return await _execute_schedule_run(context, run_id=run_id, **kwargs)
        with workspace_service(current_scope().workspace_id):
            return await _execute_schedule_run(context, run_id=run_id, **kwargs)


async def _execute_schedule_run(context: JobContext, *, run_id: str, **kwargs: Any) -> dict[str, Any]:
    from infra.scheduler.service import ConcurrencyLimited, execute_run

    policy = JobPolicy.from_kwargs(kwargs.get(POLICY_KWARG), _DEFAULT_RUN_POLICY)
    attempts_done = context.job.attempts if context.job else 0
    try:
        with run_as_system():
            return await execute_run(run_id, attempts_done=attempts_done, policy=policy)
    except ConcurrencyLimited as exc:
        # Not a failure: try again in a minute without spending a retry.
        logger.info("%s; re-deferring run %s", exc, run_id)
        await execute_schedule_run.configure(
            queue=context.job.queue if context.job else "default", schedule_in={"seconds": 60}
        ).defer_async(run_id=run_id, **{POLICY_KWARG: kwargs.get(POLICY_KWARG), EXECUTION_KWARG: kwargs.get(EXECUTION_KWARG)})
        return {"requeued": True}
