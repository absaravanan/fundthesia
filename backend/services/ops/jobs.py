"""Periodic ops jobs: watchdog + heartbeat (5 min), canary inject (daily) and canary check (3 h later), daily
settlement (scorecards, reweight trials, decay watch), retention (weekly), Parquet export (nightly), outbox (1 min)."""

from __future__ import annotations

import asyncio
import os
from typing import Any

from infra.jobs.app import app
from infra.jobs.periodic import workspace_periodic


@app.periodic(cron="*/5 * * * *", periodic_id="ops-watchdog")
@app.task(name="ops.watchdog", queue=os.getenv("OPS_WATCHDOG_QUEUE", "default"), queueing_lock="ops.watchdog")
@workspace_periodic("ops.watchdog")
async def watchdog_job(timestamp: int) -> dict[str, Any]:
    from services.ops import heartbeat, watchdog

    def _beat() -> None:
        from db.base import SessionLocal

        with SessionLocal() as db:
            heartbeat.beat(db, "worker")
            db.commit()

    await asyncio.to_thread(_beat)
    res = await asyncio.to_thread(watchdog.run)
    heartbeat.ping("ok")
    return res


@app.periodic(cron="* * * * *", periodic_id="outbox")
@app.task(name="ops.outbox", queue="default", queueing_lock="ops.outbox")
@workspace_periodic("ops.outbox")
async def outbox_job(timestamp: int) -> dict[str, Any]:
    from db.base import SessionLocal
    from infra import outbox

    return await asyncio.to_thread(outbox.process, SessionLocal)


@app.periodic(cron="7 5 * * *", periodic_id="ops-canary")
@app.task(name="ops.canary", queue="default", queueing_lock="ops.canary")
@workspace_periodic("ops.canary")
async def canary_job(timestamp: int) -> dict[str, Any]:
    from services.ops import canary

    return {"canary": await asyncio.to_thread(canary.inject)}


@app.periodic(cron="30 2 * * *", periodic_id="ops-parquet")
@app.task(name="ops.parquet_export", queue="ml", queueing_lock="ops.parquet")
@workspace_periodic("ops.parquet_export")
async def parquet_job(timestamp: int) -> dict[str, Any]:
    from services.background.runner import data_root
    from services.files.export_parquet import export

    return await asyncio.to_thread(export, data_root())


@app.periodic(cron="7 8 * * *", periodic_id="ops-canary-check")
@app.task(name="ops.canary_check", queue="default", queueing_lock="ops.canary_check")
@workspace_periodic("ops.canary_check")
async def canary_check_job(timestamp: int) -> dict[str, Any]:
    from services.ops import canary

    return await asyncio.to_thread(canary.check_latest)


@app.periodic(cron="30 22 * * 1-5", periodic_id="evals-settlement")
@app.task(name="evals.settlement", queue="evals", queueing_lock="evals.settlement")
@workspace_periodic("evals.settlement")
async def settlement_job(timestamp: int) -> dict[str, Any]:
    from services.evals import settle

    return await asyncio.to_thread(settle.daily)


@app.periodic(cron="15 3 * * 0", periodic_id="ops-retention")
@app.task(name="ops.retention", queue="default", queueing_lock="ops.retention")
@workspace_periodic("ops.retention")
async def retention_job(timestamp: int) -> dict[str, Any]:
    from services.ops import compliance

    return await asyncio.to_thread(compliance.apply_retention)


@app.periodic(cron="* * * * *", periodic_id="delivery-outbox")
@app.task(name="ops.delivery_outbox", queue="default", queueing_lock="ops.delivery_outbox")
@workspace_periodic("ops.delivery_outbox")
async def delivery_outbox_job(timestamp: int) -> dict[str, Any]:
    from services.delivery.outbox import dispatch

    return await asyncio.to_thread(dispatch)
