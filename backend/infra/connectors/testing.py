"""Offline helpers for connector tests: run a connector against a mock transport."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx

from infra.connectors.base import (
    ChangeBatch,
    ConnectorContext,
    Item,
    MemorySnapshots,
    SourceConnector,
)
from infra.connectors.http import ConnectorHttp
from infra.connectors.ratelimit import RateLimiter


def mock_transport(routes: dict[str, Any] | Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    """``routes`` maps a URL prefix (scheme+host+path, no query) to a response.

    A value can be ``bytes``/``str`` (200), a ``dict``/``list`` (JSON 200), an
    ``httpx.Response``, or a callable ``request -> Response``.
    """
    if callable(routes):
        return httpx.MockTransport(routes)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?")[0]
        for prefix in sorted(routes, key=len, reverse=True):
            if url.startswith(prefix):
                value = routes[prefix]
                if callable(value):
                    return value(request)
                if isinstance(value, httpx.Response):
                    return value
                if isinstance(value, (dict, list)):
                    return httpx.Response(200, json=value)
                if isinstance(value, str):
                    value = value.encode()
                return httpx.Response(200, content=value)
        return httpx.Response(404, content=b"not mocked: " + url.encode())

    return httpx.MockTransport(handler)


def make_connector(
    cls: type[SourceConnector],
    config: dict[str, Any],
    *,
    secrets: dict[str, Any] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    snapshots: MemorySnapshots | None = None,
    now: datetime | None = None,
) -> SourceConnector:
    http = ConnectorHttp(
        rate_key=f"test:{cls.spec.type}",
        rate_limit=None,
        transport=transport,
        limiter=RateLimiter(None),
        max_retries=0,
    )
    ctx = ConnectorContext(connection_id="test", http=http, snapshots=snapshots or MemorySnapshots())
    if now is not None:
        ctx.now = now
    return cls(config, secrets or {}, ctx)


async def collect(
    connector: SourceConnector,
    stream: str,
    *,
    since: datetime | None = None,
    cursor: dict[str, Any] | None = None,
) -> tuple[list[ChangeBatch], list[Item], dict[str, Any]]:
    """Run one incremental pass; returns batches, normalized items and the final cursor."""
    batches: list[ChangeBatch] = []
    items: list[Item] = []
    final = dict(cursor or {})
    snaps = connector.ctx.snapshots
    async for batch in connector.list_changes(stream, since=since, cursor=dict(cursor or {})):
        batches.append(batch)
        for record in batch.records:
            items.extend(connector.normalize(record))
        if isinstance(snaps, MemorySnapshots):
            snaps.apply(stream, batch)
        final = batch.cursor
    return batches, items, final
