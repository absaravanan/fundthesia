"""Periodic insight-plane jobs. Registered with the worker by listing this module in ``infra.jobs.app.TASK_MODULES``."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from typing import Any

from infra.jobs.app import app
from infra.jobs.periodic import workspace_periodic


@app.periodic(cron="15 * * * *", periodic_id="insights-expire-followups")
@app.task(name="insights.expire_followups", queue=os.getenv("WATCH_MAINTENANCE_QUEUE", "default"), queueing_lock="insights.expire_followups")
@workspace_periodic("insights.expire_followups")
async def expire_followups_job(timestamp: int) -> dict[str, Any]:
    from services.insights.followups import expire_due_followups, maintain_personal_watches

    at = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    personal = await asyncio.to_thread(maintain_personal_watches, at)
    return {"expired": await asyncio.to_thread(expire_due_followups, at), "personal": personal}


@app.periodic(cron="40 * * * *", periodic_id="insights-retract-deleted")
@app.task(name="insights.retract_deleted", queue="default", queueing_lock="insights.retract_deleted")
@workspace_periodic("insights.retract_deleted")
async def retract_deleted_job(timestamp: int) -> dict[str, Any]:
    from db.base import SessionLocal
    from services.insights.revise import retract_deleted_sources

    def run() -> list[str]:
        with SessionLocal() as db:
            out = retract_deleted_sources(db, as_of=datetime.fromtimestamp(timestamp, tz=timezone.utc))
            db.commit()
            return out

    return {"retracted": await asyncio.to_thread(run)}
