"""Opt-in cadence checks through the existing durable worker and scheduler."""
import asyncio

from procrastinate import RetryStrategy

from infra.jobs.app import app
from infra.jobs.periodic import workspace_periodic


@app.periodic(cron="*/2 * * * *", periodic_id="investments-maintenance")
@app.task(name="investments.maintenance", queue="default", queueing_lock="investments.maintenance",
          lock="investments.maintenance", retry=RetryStrategy(max_attempts=3, wait=30))
@workspace_periodic("investments.maintenance")
async def maintenance_job(timestamp: int):
    from services.investments.maintenance import sweep
    await asyncio.to_thread(sweep)
    # Shared job telemetry must never reveal private monitor IDs or activity.
    return {"status": "completed"}
