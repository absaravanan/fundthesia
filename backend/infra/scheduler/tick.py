"""Periodic scheduler registration, loaded only by the full scheduler deployment."""
from typing import Any

from infra.jobs.app import app
from infra.jobs.execution import active_workspace_ids
from infra.workspace import workspace_scope


@app.periodic(cron="* * * * *", periodic_id="scheduler-tick")
@app.task(name="scheduler.tick", queue="scheduler", queueing_lock="scheduler.tick", pass_context=False)
async def scheduler_tick(timestamp: int) -> dict[str, Any]:
    """Every minute: enqueue due (and missed, per catchup policy) schedule fires."""
    import asyncio

    from infra.scheduler.service import tick
    deferred = 0
    for wid in await asyncio.to_thread(active_workspace_ids):
        with workspace_scope(wid):
            deferred += (await tick())["deferred"]
    return {"deferred": deferred}

