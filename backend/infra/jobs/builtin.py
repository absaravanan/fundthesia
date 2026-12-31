"""Built-in platform jobs: watchdog and housekeeping (periodic, independent of schedules)."""

from __future__ import annotations

import asyncio
from typing import Any

from infra.jobs.app import app
from infra.jobs.periodic import workspace_periodic


@app.periodic(cron="*/15 * * * *", periodic_id="platform-watchdog")
@app.task(name="platform.watchdog", queue="default", queueing_lock="platform.watchdog")
@workspace_periodic("platform.watchdog")
async def watchdog_job(timestamp: int) -> dict[str, Any]:
    from infra.scheduler.health import run_watchdog

    return await asyncio.to_thread(run_watchdog)


@app.periodic(cron="17 3 * * *", periodic_id="platform-housekeeping")
@app.task(name="platform.housekeeping", queue="default", queueing_lock="platform.housekeeping")
@workspace_periodic("platform.housekeeping")
async def housekeeping_job(timestamp: int) -> dict[str, Any]:
    from infra.scheduler.health import prune

    return await asyncio.to_thread(prune)
