"""Background jobs for connections: manual sync, check, discover."""

from __future__ import annotations

from typing import Any

from infra.jobs.policy import JobPolicy
from infra.jobs.runtime import platform_task


@platform_task(
    name="connectors.sync",
    queue="connectors",
    policy=JobPolicy(max_retries=3, backoff_base_s=60, timeout_s=3600),
)
async def sync_connection_job(
    *,
    connection_id: str,
    trigger: str = "manual",
    streams: list[str] | None = None,
    backfill_days: int | None = None,
    max_records: int | None = None,
) -> dict[str, Any]:
    from infra.connectors.runtime import sync_connection

    return await sync_connection(
        connection_id, trigger=trigger, streams=streams, backfill_days=backfill_days, max_records=max_records
    )


@platform_task(name="connectors.discover", queue="connectors", policy=JobPolicy(max_retries=1, timeout_s=300))
async def discover_connection_job(*, connection_id: str) -> dict[str, Any]:
    from infra.connectors.runtime import discover_connection

    streams = await discover_connection(connection_id)
    return {"streams": len(streams)}
