"""Periodic jobs for planes 1–3 (data plane, register, LLM gateway). Imported by the worker via
``infra.jobs.app.TASK_MODULES``; job bodies live in their own modules so they are testable without a queue."""

from __future__ import annotations

import asyncio
from typing import Any

from infra.jobs.app import app
from infra.jobs.periodic import workspace_periodic


@app.periodic(cron="5 * * * *", periodic_id="llm-replay-held")
@app.task(name="llm.replay_held", queue="default", queueing_lock="llm.replay_held", lock="llm.replay_held")
@workspace_periodic("llm.replay_held")
async def replay_held_job(timestamp: int) -> dict[str, Any]:
    """Budget ``hold``: replay queued LLM calls once their budget period has reset."""
    from services.llm.gateway import replay_held

    return await replay_held()


@app.periodic(cron="40 1 * * *", periodic_id="kg-reconcile-nightly")
@app.task(name="kg.reconcile_nightly", queue="default", queueing_lock="kg.reconcile", lock="kg.reconcile")
@workspace_periodic("kg.reconcile_nightly")
async def reconcile_job(timestamp: int) -> dict[str, Any]:
    """Nightly reconcile: connections, schedules, WebSub subscriptions, stream filters."""
    from services.kg.reconcile import nightly

    return await asyncio.to_thread(nightly)


@app.periodic(cron="*/5 * * * *", periodic_id="llm-collect-batches")
@app.task(name="llm.collect_batches", queue="default", queueing_lock="llm.collect_batches", lock="llm.collect_batches")
@workspace_periodic("llm.collect_batches")
async def collect_batches_job(timestamp: int) -> dict[str, Any]:
    from services.llm.batches import collect_pending
    return await collect_pending()


@app.periodic(cron="20 2 * * *", periodic_id="push-websub-sync")
@app.task(name="push.websub_sync", queue="connectors", queueing_lock="push.websub_sync")
@workspace_periodic("push.websub_sync")
async def websub_job(timestamp: int) -> dict[str, Any]:
    """Subscribe pending WebSub topics, unsubscribe retired ones, renew leases expiring within 48 h."""
    from infra.push import sync_websub

    return await sync_websub()


@app.periodic(cron="*/10 * * * *", periodic_id="push-jetstream")
@app.task(name="push.jetstream", queue="bg", queueing_lock="push.jetstream", lock="push.jetstream")
@workspace_periodic("push.jetstream")
async def jetstream_job(timestamp: int) -> dict[str, Any]:
    """Long-running Bluesky Jetstream consumer; the 10-minute tick restarts it if it died (lock: one at a time)."""
    from infra.push import jetstream_worker

    return await jetstream_worker()


@app.periodic(cron="50 3 * * *", periodic_id="kg-resolve")
@app.task(name="kg.resolve", queue="default", queueing_lock="kg.resolve", lock="kg.resolve")
@workspace_periodic("kg.resolve")
async def resolve_job(timestamp: int) -> dict[str, Any]:
    """Entity resolution over the register, then an LLM pass over the unclear middle band of the review queue.

    Strong anchors merge in code; the adjudicator only decides queued pairs (no-op unless the LLM mode is live), and
    whatever it leaves unsure stays queued for the register agent."""
    from db.base import SessionLocal
    from services.kg.adjudicate import run_adjudication_job
    from services.kg.resolve import run_resolution
    from services.kg.semantic import enabled, resolve_register

    with SessionLocal() as db:
        if enabled(db):
            out = await resolve_register(db)
            db.commit()
            return out

    def _run() -> dict[str, Any]:
        with SessionLocal() as db:
            out = run_resolution(db)
            db.commit()
            return out

    out = await asyncio.to_thread(_run)
    out["adjudication"] = await run_adjudication_job()
    return out


@app.periodic(cron="20 4 * * *", periodic_id="kg-contributors")
@app.task(name="kg.contributors", queue="default", queueing_lock="kg.contributors", lock="kg.contributors")
@workspace_periodic("kg.contributors")
async def contributors_job(timestamp: int) -> dict[str, Any]:
    """Daily contributor scores (register rules a + c) from the latest GitHub contributor stats; key unregistered
    people become register candidates for the register agent. Deterministic, no model call."""
    from db.base import SessionLocal
    from services.kg.contributors import compute_async

    with SessionLocal() as db:
        out = await compute_async(db)
        db.commit()
        return out


@app.periodic(cron="10 4 * * 0", periodic_id="kg-id-recheck")
@app.task(name="kg.id_recheck", queue="connectors", queueing_lock="kg.id_recheck")
@workspace_periodic("kg.id_recheck")
async def id_recheck_job(timestamp: int) -> dict[str, Any]:
    """Weekly S2 / OpenAlex external-ID recheck (merges and remaps)."""
    from db.base import SessionLocal
    from services.kg.resolve import recheck_external_ids

    def _run() -> dict[str, Any]:
        with SessionLocal() as db:
            out = recheck_external_ids(db)
            db.commit()
            return out

    return await asyncio.to_thread(_run)


@app.periodic(cron="30 6 * * *", periodic_id="ingest-fundamentals")
@app.task(name="ingest.fundamentals", queue="connectors", queueing_lock="ingest.fundamentals")
@workspace_periodic("ingest.fundamentals")
async def fundamentals_job(timestamp: int) -> dict[str, Any]:
    from services.ingest.fundamentals_sync import sync_fundamentals

    return await sync_fundamentals()


@app.periodic(cron="45 6 * * *", periodic_id="ingest-form-d")
@app.task(name="ingest.form_d", queue="connectors", queueing_lock="ingest.form_d")
@workspace_periodic("ingest.form_d")
async def form_d_job(timestamp: int) -> dict[str, Any]:
    from services.ingest.form_d import ingest_form_d

    return await ingest_form_d()


@app.periodic(cron="15 5 * * *", periodic_id="ingest-discovery-daily")
@app.task(name="ingest.discovery_daily", queue="connectors", queueing_lock="ingest.discovery_daily")
@workspace_periodic("ingest.discovery_daily")
async def discovery_daily_job(timestamp: int) -> dict[str, Any]:
    from services.ingest.discovery_jobs import run_discovery

    return await run_discovery(("hf_trending", "openrouter", "coauthors", "card_contributors"))


@app.periodic(cron="25 5 * * 1", periodic_id="ingest-discovery-weekly")
@app.task(name="ingest.discovery_weekly", queue="connectors", queueing_lock="ingest.discovery_weekly")
@workspace_periodic("ingest.discovery_weekly")
async def discovery_weekly_job(timestamp: int) -> dict[str, Any]:
    from services.ingest.discovery_jobs import run_discovery

    return await run_discovery(("epoch",))
