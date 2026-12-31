"""HTTP helper for connectors: rate limits, conditional requests, retries."""

from __future__ import annotations

import asyncio
import logging
import os
import random
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit

import httpx

from infra.connectors.base import ConnectorError, ErrorClass, RateLimit, Unavailable
from infra.connectors.ratelimit import RateLimiter, get_rate_limiter

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "fundthesia/0.1 (research crawler)"


def x_request_upper(url: str, params: dict[str, Any], envelope: Any) -> float:
    """Operator-priced endpoint upper bound, never above the configured request envelope.

    Unknown endpoints/expansions retain the full envelope. These are liabilities, not claimed invoices.
    Unit prices are deployment settings, deliberately not agent-editable connection config.
    """
    from infra.connectors.base import BudgetExceeded

    post_price = os.getenv("CONNECTOR_UNIT_USD_X_POST")
    user_price = os.getenv("CONNECTOR_UNIT_USD_X_USER")
    try:
        bound = Decimal(str(envelope))
        if not bound.is_finite() or bound <= 0:
            raise ValueError("invalid request envelope")
        if post_price is None or user_price is None:
            return float(bound)
        post, user = Decimal(post_price), Decimal(user_price)
        if not all(v.is_finite() and v > 0 for v in (post, user)):
            raise ValueError("invalid unit price")
        path = urlsplit(url).path
        expansions = set(str(params.get("expansions") or "").split(",")) - {""}
        if path == "/2/users/by":
            amount = user * len([v for v in str(params.get("usernames") or "").split(",") if v])
        elif path.startswith("/2/users/by/username/"):
            amount = user
        elif (path.startswith("/2/users/") and path.endswith("/tweets")) or path in (
                "/2/tweets/search/all", "/2/tweets/search/recent"):
            if expansions - {"author_id"}:
                return float(bound)
            size = int(params.get("max_results", 10))
            if not 1 <= size <= 500:
                raise ValueError("invalid X page size")
            amount = size * (post + (user if "author_id" in expansions else 0))
        else:
            return float(bound)
        if amount <= 0 or amount > bound:
            raise BudgetExceeded("X request's priced maximum exceeds the operator request envelope")
        return float(amount)
    except (ValueError, TypeError, InvalidOperation) as exc:
        raise BudgetExceeded("Invalid operator X billing bounds") from exc


@dataclass
class HttpResult:
    status_code: int
    headers: dict[str, str]
    content: bytes
    url: str

    @property
    def not_modified(self) -> bool:
        return self.status_code == 304

    @property
    def etag(self) -> str | None:
        return self.headers.get("etag")

    @property
    def last_modified(self) -> str | None:
        return self.headers.get("last-modified")

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        import json

        return json.loads(self.content or b"null")


class ConnectorHttp:
    """Thin async client used by every connector.

    * waits on the token bucket for ``rate_key`` before each request
    * sends ``If-None-Match`` / ``If-Modified-Since`` when given
    * retries 429 / 5xx / transport errors with backoff, honouring Retry-After
    """

    def __init__(
        self,
        *,
        rate_key: str,
        rate_limit: RateLimit | None,
        user_agent: str | None = None,
        timeout_s: float = 30.0,
        max_retries: int = 3,
        limiter: RateLimiter | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.rate_key = rate_key
        self.rate_limit = rate_limit
        self.user_agent = user_agent or DEFAULT_USER_AGENT
        # crawlers (crawl, page_diff, site_map) set this: GETs then obey robots.txt (shared cache)
        self.respect_robots = False
        self.max_retries = max_retries
        self.limiter = limiter or get_rate_limiter()
        self.request_count = 0
        self.billing = None
        self._mock_transport = transport is not None
        self.max_response_bytes = int(os.getenv("FETCH_MAX_RESPONSE_BYTES", "8000000"))
        self._client = httpx.AsyncClient(
            timeout=timeout_s,
            follow_redirects=True,
            headers={"User-Agent": user_agent or DEFAULT_USER_AGENT},
            transport=transport,
            event_hooks={"request": [self._guard_url]},
        )

    async def _guard_url(self, request: httpx.Request) -> None:
        from services.network_policy import UnsafeURL, validate_url

        try:
            # The hook runs on every redirect. Only explicitly injected test transports omit DNS.
            await asyncio.to_thread(validate_url, str(request.url), resolve=not self._mock_transport)
        except UnsafeURL as exc:
            raise ConnectorError(str(exc), ErrorClass.PERMANENT) from exc

    async def _bounded_request(self, method, url, **kwargs):
        # Verify the target before charging a request that will never be sent.
        await self._guard_url(httpx.Request(method, url))
        if self.billing:
            from db.base import SessionLocal
            from infra.connectors.base import BudgetExceeded
            from services.llm import budget

            amount, rate = self.billing.get("upper_usd"), os.getenv("USD_TO_EUR")
            if amount is None or rate is None:
                raise BudgetExceeded("paid connector requires an operator-verified request upper bound and USD_TO_EUR")
            if self.billing.get("category") == "connector:x":
                amount = x_request_upper(url, kwargs.get("params") or {}, amount)
            try:
                with SessionLocal() as charge_db:
                    liability = budget.reserve(charge_db, estimate_usd=float(amount),
                                               ref={"source": self.billing["source"]},
                                               category=self.billing["category"], fx_usd_eur=float(rate))
                    # Billing may be per item and reported later: retain the upper bound until receipt reconciliation.
                    budget.settle(charge_db, liability.id, uncertain=True)
                    charge_db.commit()
            except budget.BudgetError as exc:
                raise BudgetExceeded(str(exc)) from exc
        async with self._client.stream(method, url, **kwargs) as response:
            content = bytearray()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > self.max_response_bytes:
                    raise ConnectorError("decoded response exceeds fetch size limit", ErrorClass.PERMANENT)
            headers = {k: v for k, v in response.headers.items() if k.lower() not in ("content-encoding", "content-length")}
            return httpx.Response(response.status_code, headers=headers, content=bytes(content), request=response.request)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json: Any = None,
        data: Any = None,
        etag: str | None = None,
        last_modified: str | None = None,
        allow_status: tuple[int, ...] = (),
        _skip_robots: bool = False,
    ) -> HttpResult:
        if self.respect_robots and not _skip_robots and method == "GET":
            from infra.connectors import robots

            if not await robots.allowed(self, url, self.user_agent):
                raise ConnectorError(f"robots.txt disallows {url}", ErrorClass.NOT_FOUND)
        hdrs = dict(headers or {})
        if etag:
            hdrs["If-None-Match"] = etag
        if last_modified:
            hdrs["If-Modified-Since"] = last_modified
        attempt = 0
        while True:
            if self.rate_limit:
                await self.limiter.acquire(self.rate_key, self.rate_limit.rate, max(1.0, self.rate_limit.requests))
            try:
                self.request_count += 1
                resp = await self._bounded_request(method, url, params=params, headers=hdrs, json=json, data=data)
            except httpx.TransportError as exc:  # includes timeouts
                if attempt >= self.max_retries:
                    raise Unavailable(f"{method} {url}: {type(exc).__name__}: {exc}") from exc
                await asyncio.sleep(self._backoff(attempt))
                attempt += 1
                continue

            code = resp.status_code
            if code == 304 or code < 400 or code in allow_status:
                return HttpResult(code, {k.lower(): v for k, v in resp.headers.items()}, resp.content, str(resp.url))

            retry_after = _retry_after_seconds(resp)
            # GitHub (and others) answer an exhausted quota with 403 + remaining=0.
            if code == 403 and resp.headers.get("x-ratelimit-remaining") == "0":
                code = 429
            if code == 429 or code >= 500:
                if attempt < self.max_retries:
                    delay = retry_after if retry_after is not None else self._backoff(attempt)
                    if code == 429 and self.rate_limit:
                        # A throttled source rejects retries sent faster than its declared interval (GDELT: 5 s).
                        delay = max(delay, (attempt + 1) / self.rate_limit.rate)
                    logger.info("HTTP %s on %s, retrying in %.1fs", code, url, delay)
                    await asyncio.sleep(min(delay, 120))
                    attempt += 1
                    continue
            error_class = (
                ErrorClass.RATE_LIMITED
                if code == 429
                else ErrorClass.AUTH
                if code in (401, 403)
                else ErrorClass.NOT_FOUND
                if code in (404, 410)
                else ErrorClass.RETRYABLE
                if code >= 500
                else ErrorClass.PERMANENT
            )
            snippet = resp.text[:300] if resp.content else ""
            if code >= 500:  # provider down: typed so a fallback chain moves to the next provider
                raise Unavailable(f"HTTP {code} for {url}: {snippet}", retry_after=retry_after, status_code=code)
            raise ConnectorError(f"HTTP {code} for {url}: {snippet}", error_class, retry_after=retry_after)

    async def get(self, url: str, **kwargs: Any) -> HttpResult:
        return await self.request("GET", url, **kwargs)

    async def get_json(self, url: str, **kwargs: Any) -> Any:
        return (await self.get(url, **kwargs)).json()

    @staticmethod
    def _backoff(attempt: int) -> float:
        return min(60.0, (2**attempt) + random.uniform(0, 1))


def _retry_after_seconds(resp: httpx.Response) -> float | None:
    value = resp.headers.get("retry-after")
    if value:
        try:
            return float(value)
        except ValueError:
            from datetime import datetime, timezone
            from email.utils import parsedate_to_datetime

            try:
                dt = parsedate_to_datetime(value)
                return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError):
                return None
    reset = resp.headers.get("x-rate-limit-reset") or resp.headers.get("x-ratelimit-reset")
    if reset:
        try:
            import time

            return max(0.0, float(reset) - time.time())
        except ValueError:
            return None
    return None
