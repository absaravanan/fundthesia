"""HTTP client for the browser service (JS-rendered pages for ``web_visit(render=True)`` and the deep dive).

The service renders a page in a headless browser and returns its HTML and visible text:

    POST {BROWSER_SERVICE_URL}/render  {"url": ..., "wait_ms": 1500}  →  {"url", "status", "html", "text"}

The transport is injectable (``httpx.MockTransport`` in tests), so nothing here needs the network offline. The
rendered text is untrusted: callers pass it through a tool-less reader before an analyst sees it.
"""

from __future__ import annotations

import os
from typing import Any

import httpx


class BrowserError(RuntimeError):
    pass


class BrowserClient:
    def __init__(self, base_url: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None,
                 timeout_s: float = 45.0):
        self.base_url = (base_url or os.getenv("BROWSER_SERVICE_URL", "http://browser-service:3000")).rstrip("/")
        self.transport, self.timeout_s = transport, timeout_s

    async def render(self, url: str, *, wait_ms: int = 1500) -> dict[str, Any]:
        from services.network_policy import UnsafeURL, validate_url

        try:
            validate_url(url, resolve=self.transport is None)
        except UnsafeURL as exc:
            raise BrowserError(str(exc)) from exc
        async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout_s) as client:
            try:
                r = await client.post(f"{self.base_url}/render", json={"url": url, "wait_ms": wait_ms})
            except httpx.HTTPError as exc:
                raise BrowserError(f"browser service unreachable: {exc}") from exc
        if r.status_code >= 400:
            raise BrowserError(f"browser service returned {r.status_code}")
        body = r.json()
        return {"url": body.get("url", url), "status": body.get("status"), "html": body.get("html") or "",
                "text": (body.get("text") or "")[:200_000], "untrusted": True}


# Swappable default (tests set a client with a MockTransport)
DEFAULT: dict[str, BrowserClient | None] = {"client": None}


def client() -> BrowserClient:
    return DEFAULT["client"] or BrowserClient()
