"""A 429 retry must wait at least the source's declared interval; faster retries are rejected again."""
import asyncio

import httpx

from infra.connectors import http as http_mod
from infra.connectors.base import RateLimit
from infra.connectors.http import ConnectorHttp


class _NoLimiter:
    async def acquire(self, *args, **kwargs):
        return None


def test_rate_limited_retry_waits_for_the_declared_interval(monkeypatch):
    calls, sleeps = [], []

    def handler(request):
        calls.append(request)
        return httpx.Response(429 if len(calls) < 3 else 200, json={})

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(http_mod.asyncio, "sleep", fake_sleep)
    client = ConnectorHttp(rate_key="t", rate_limit=RateLimit(1, 5), limiter=_NoLimiter(),
                           transport=httpx.MockTransport(handler))
    res = asyncio.run(client.get("https://api.example.test/doc"))
    assert res.status_code == 200 and len(calls) == 3
    assert sleeps[0] >= 5 and sleeps[1] >= 10
