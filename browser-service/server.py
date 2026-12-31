"""HTTP rendering service for BrowserClient. Run: uvicorn server:app --host 0.0.0.0 --port 3000."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, field_validator


class RenderRequest(BaseModel):
    url: str = Field(max_length=2000)
    wait_ms: int = Field(default=1500, ge=0, le=10000)

    @field_validator("url")
    @classmethod
    def http_url(cls, value: str) -> str:
        try:
            parsed = urlsplit(value)
            valid = parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username
            _ = parsed.port
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("url must be an http(s) URL without credentials")
        return value


async def render_page(browser, request: RenderRequest) -> dict:
    # A fresh context keeps cookies and page storage isolated between requests.
    context = await browser.new_context(accept_downloads=False, service_workers="block")
    try:
        # Guard every navigation and subresource, including redirects, inside the renderer too.
        # Browser DNS is independent of the API client; deny private targets before network dispatch.
        if hasattr(context, "route"):
            async def guard(route):
                import ipaddress
                import socket

                target = urlsplit(route.request.url)
                if target.scheme not in ("http", "https") or not target.hostname or target.username:
                    await route.abort()
                    return
                try:
                    addresses = await asyncio.to_thread(socket.getaddrinfo, target.hostname,
                                                         target.port or 443, 0, socket.SOCK_STREAM)
                    allowed = bool(addresses) and all(ipaddress.ip_address(a[4][0]).is_global for a in addresses)
                except (OSError, ValueError):
                    allowed = False
                if not allowed:
                    await route.abort()
                else:
                    await route.continue_()
            await context.route("**/*", guard)
        page = await context.new_page()
        response = await page.goto(request.url, wait_until="domcontentloaded", timeout=20000)
        if request.wait_ms:
            await page.wait_for_timeout(request.wait_ms)
        return {"url": page.url, "status": response.status if response else None,
                "html": (await page.content())[:200000],
                "text": (await page.locator("body").inner_text())[:200000]}
    finally:
        await context.close()


def build_app(renderer: Callable[[RenderRequest], Awaitable[dict]] | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        if renderer is not None:
            yield
            return
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            app.state.browser = browser
            try:
                yield
            finally:
                await browser.close()

    app = FastAPI(lifespan=lifespan)
    semaphore = asyncio.Semaphore(4)

    @app.get("/health")
    async def health():
        return {"ok": True}

    @app.post("/render")
    async def render(request: RenderRequest):
        try:
            async with semaphore:
                async with asyncio.timeout(35):
                    return await renderer(request) if renderer else await render_page(app.state.browser, request)
        except TimeoutError:
            raise HTTPException(504, "page rendering timed out")
        except Exception:
            raise HTTPException(502, "page rendering failed")

    return app


app = build_app()
