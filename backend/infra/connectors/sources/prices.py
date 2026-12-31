"""Daily OHLCV bars for mapped tickers (event-study evaluation, not trading).

Providers, tried in the configured order per ticker until one answers:

* ``stooq``    CSV download. Free, but since early 2026 it needs an ``apikey``
  obtained through a CAPTCHA form on stooq.com. Without one Stooq returns an
  HTML page, which is treated as an auth error so the next provider is tried.
  US tickers map to ``<ticker>.us``; others need ``symbol_overrides``.
* ``yahoo``    the public chart JSON endpoint (no key). Unofficial and
  undocumented, so it may break or throttle; good as a fallback.
* ``tiingo``   Tiingo end-of-day API. Official and free with a key (about 50
  requests/hour, 1,000/day, 500 unique symbols/month on the free plan). US
  stocks and ETFs only; good clean adjusted closes for US names and benchmarks.
* ``massive``  Massive (formerly Polygon.io) aggregates API. ``massive_plan``
  ``free`` (default): the free Basic key, US only, end-of-day, 2 years of
  history, 5 requests/minute; paced locally, no budget counted. ``paid``:
  counted against ``monthly_request_cap`` (0 blocks every call).

One ``price_bar`` item per ticker per trading day. Each run re-reads from the
last stored bar (inclusive), so a partial bar from an intraday run is
corrected by the next run (the runtime re-upserts on content change).
"""

from __future__ import annotations

import csv
import io
import logging
from collections.abc import AsyncIterator
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorError,
    ConnectorSpec,
    ErrorClass,
    Item,
    NotConfigured,
    RateLimit,
    RawRecord,
    SourceConnector,
    StreamSpec,
    as_list,
    parse_datetime,
)
from infra.connectors.budget import BUDGET_SCHEMA, MonthlyBudget
from infra.connectors.registry import register

logger = logging.getLogger(__name__)

STOOQ = "https://stooq.com/q/d/l/"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
MASSIVE = "https://api.massive.com/v2/aggs/ticker/"
TIINGO = "https://api.tiingo.com/tiingo/daily/"
PROVIDERS = ("stooq", "tiingo", "yahoo", "massive")
# Local pacing per provider: (requests, per_seconds). Token bucket, so a burst
# of `requests` is allowed, then one every per_seconds/requests.
MASSIVE_FREE_PACE = (5, 60.0)
MASSIVE_FREE_HISTORY_DAYS = 730
TIINGO_FREE_PACE = (50, 3600.0)
BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def _bar(d: date, o: Any, h: Any, l: Any, c: Any, v: Any, adj: Any = None) -> dict[str, Any] | None:
    try:
        close = float(c)
    except (TypeError, ValueError):
        return None
    def f(x: Any) -> float | None:
        try:
            return float(x)
        except (TypeError, ValueError):
            return None
    return {
        "date": d.isoformat(),
        "open": f(o),
        "high": f(h),
        "low": f(l),
        "close": close,
        "adj_close": f(adj) if adj is not None else close,
        "volume": f(v),
    }


def parse_stooq_csv(body: bytes) -> list[dict[str, Any]]:
    text = body.decode("utf-8-sig", errors="replace").strip()
    if not text or text.lstrip().startswith("<") or "Date" not in text.splitlines()[0]:
        if "No data" in text[:50]:
            return []
        raise ConnectorError("Stooq returned no CSV (API key missing or invalid?)", ErrorClass.AUTH)
    bars = []
    for row in csv.DictReader(io.StringIO(text)):
        d = parse_datetime(row.get("Date"))
        if d:
            bar = _bar(d.date(), row.get("Open"), row.get("High"), row.get("Low"), row.get("Close"), row.get("Volume"))
            if bar:
                bars.append(bar)
    return bars


def parse_yahoo_chart(data: dict[str, Any]) -> list[dict[str, Any]]:
    chart = (data or {}).get("chart") or {}
    if chart.get("error"):
        err = chart["error"]
        code = ErrorClass.NOT_FOUND if "not found" in str(err).lower() else ErrorClass.PERMANENT
        raise ConnectorError(f"Yahoo chart error: {err}", code)
    result = (chart.get("result") or [None])[0] or {}
    stamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    adj = ((result.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose")
    offset = int((result.get("meta") or {}).get("gmtoffset") or 0)
    bars = []
    for i, ts in enumerate(stamps):
        d = datetime.fromtimestamp(int(ts) + offset, tz=timezone.utc).date()
        bar = _bar(
            d,
            (quote.get("open") or [None] * len(stamps))[i],
            (quote.get("high") or [None] * len(stamps))[i],
            (quote.get("low") or [None] * len(stamps))[i],
            (quote.get("close") or [None] * len(stamps))[i],
            (quote.get("volume") or [None] * len(stamps))[i],
            adj[i] if adj and i < len(adj) else None,
        )
        if bar:
            bars.append(bar)
    return bars


def parse_massive_aggs(data: dict[str, Any]) -> list[dict[str, Any]]:
    status = str((data or {}).get("status") or "").upper()
    if status in ("ERROR", "NOT_AUTHORIZED"):
        raise ConnectorError(f"Massive error: {data.get('error') or data.get('message')}", ErrorClass.AUTH)
    bars = []
    for r in (data or {}).get("results") or []:
        d = datetime.fromtimestamp(int(r["t"]) / 1000, tz=timezone.utc).date()
        bar = _bar(d, r.get("o"), r.get("h"), r.get("l"), r.get("c"), r.get("v"))
        if bar:
            bar["vwap"] = r.get("vw")
            bars.append(bar)
    return bars


def parse_tiingo_daily(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):  # errors come back as {"detail": "..."}
        detail = str(data.get("detail") or data)
        low = detail.lower()
        code = ErrorClass.AUTH if ("token" in low or "authent" in low) else ErrorClass.NOT_FOUND if "not found" in low else ErrorClass.PERMANENT
        raise ConnectorError(f"Tiingo error: {detail}"[:300], code)
    bars = []
    for r in data or []:
        d = parse_datetime(r.get("date"))
        if not d:
            continue
        bar = _bar(d.date(), r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("volume"), r.get("adjClose"))
        if bar:
            bars.append(bar)
    return bars


def _failures_error(failures: dict[str, str], attempted: list[str], classes: dict[str, set]) -> ConnectorError:
    """One error for the whole sync, so a run where tickers got no data is not reported as a success.

    * every ticker failed -> AUTH when all failures were auth (bad/missing keys), else
      RETRYABLE (rate limits, outages): the run is marked failed and alerts fire
    * some tickers failed -> PERMANENT: the run is marked partial, the connection degraded
    """
    failed = [t for t in attempted if t in failures]
    shown = ", ".join(failed[:10]) + (f" (+{len(failed) - 10} more)" if len(failed) > 10 else "")
    first = failures[failed[0]] if failed else ""
    if len(failed) < len(attempted):
        return ConnectorError(
            f"No data for {len(failed)} of {len(attempted)} tickers: {shown}. First error: {first}", ErrorClass.PERMANENT
        )
    all_classes = set().union(*(classes.get(t, set()) for t in failed)) if failed else set()
    error_class = ErrorClass.AUTH if all_classes == {ErrorClass.AUTH} else ErrorClass.RETRYABLE
    return ConnectorError(f"No data for any of the {len(attempted)} tickers ({shown}). First error: {first}", error_class)


@register
class PricesConnector(SourceConnector):
    spec = ConnectorSpec(
        type="prices",
        name="Daily prices",
        category=Category.SOURCE,
        description=(
            "Daily OHLCV bars per ticker from Stooq (free key), Tiingo (free key, US), Yahoo chart "
            "(no key, unofficial) or Massive/Polygon (free Basic or paid), with provider fallback. "
            "For event studies and evaluation."
        ),
        config_schema={
            "type": "object",
            "required": ["tickers"],
            "properties": {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Tickers",
                    "description": "Yahoo-style symbols, e.g. MU, 000660.KS, TSM, SOXX (benchmarks included).",
                },
                "providers": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(PROVIDERS)},
                    "title": "Providers (in order)",
                    "default": ["stooq", "yahoo"],
                },
                "symbol_overrides": {
                    "type": "array",
                    "title": "Symbol overrides",
                    "description": "Provider-specific symbols where the default mapping is wrong, e.g. 000660.KS on Stooq.",
                    "items": {
                        "type": "object",
                        "required": ["ticker"],
                        "properties": {
                            "ticker": {"type": "string", "title": "Ticker"},
                            "stooq": {"type": "string", "title": "Stooq symbol"},
                            "tiingo": {"type": "string", "title": "Tiingo symbol"},
                            "yahoo": {"type": "string", "title": "Yahoo symbol"},
                            "massive": {"type": "string", "title": "Massive symbol"},
                        },
                    },
                    "default": [],
                },
                "history_days": {
                    "type": "integer",
                    "title": "History on first run (days)",
                    "default": 400,
                    "minimum": 5,
                    "maximum": 7300,
                },
                "stooq_api_key": {
                    "type": "string",
                    "title": "Stooq API key",
                    "description": "Free; obtained via the CAPTCHA form on stooq.com (get_apikey).",
                    "default": "",
                    "secret": True,
                },
                "tiingo_api_key": {
                    "type": "string",
                    "title": "Tiingo API token",
                    "description": "Free account at tiingo.com; only used when 'tiingo' is in Providers.",
                    "default": "",
                    "secret": True,
                },
                "massive_api_key": {
                    "type": "string",
                    "title": "Massive (Polygon) API key",
                    "description": "Free Basic or paid key; only used when 'massive' is in Providers.",
                    "default": "",
                    "secret": True,
                },
                "massive_plan": {
                    "type": "string",
                    "enum": ["free", "paid"],
                    "title": "Massive plan",
                    "description": "free: 5 req/min, 2 years of history, no budget counted. paid: counted against the monthly cap.",
                    "default": "free",
                },
                **BUDGET_SCHEMA,
            },
        },
        streams=(
            StreamSpec(
                name="daily_bars",
                description="One bar per ticker per trading day",
                cursor_field="date",
                primary_key=("external_id",),
                item_kind="price_bar",
            ),
        ),
        auth="api_key",
        cursor="timestamp",
        default_cron="30 22 * * 1-5",
        rate_limit=RateLimit(1, 2, "A", "Polite default; Massive free is paced to 5 req/min and Tiingo free to 50 req/hour locally (S)"),
        cost="free (stooq, tiingo, yahoo, massive basic) / paid (massive)",
        docs_url="https://massive.com/docs/rest/stocks/aggregates/custom-bars",
        status="beta",
        supports_backfill=True,
        icon="chart",
    )

    def _overrides(self) -> dict[str, dict[str, str]]:
        raw = self.config.get("symbol_overrides") or []
        if isinstance(raw, dict):  # also accept {ticker: {provider: symbol}}
            return {k: dict(v or {}) for k, v in raw.items()}
        return {r["ticker"]: {k: v for k, v in r.items() if k != "ticker" and v} for r in raw if isinstance(r, dict) and r.get("ticker")}

    def _symbol(self, ticker: str, provider: str) -> str | None:
        override = (self._overrides().get(ticker) or {}).get(provider)
        if override:
            return override
        if provider == "stooq":
            if "." in ticker or "^" in ticker or "=" in ticker:
                return None  # non-US listing: needs an explicit override
            return f"{ticker.lower().replace('-', '.')}.us"
        if provider in ("massive", "tiingo"):
            return None if ("." in ticker or "^" in ticker or "=" in ticker) else ticker.upper()
        return ticker

    def _massive_free(self) -> bool:
        return (self.config.get("massive_plan") or "free") != "paid"

    async def _pace(self, provider: str, pace: tuple[int, float]) -> None:
        requests, per_seconds = pace
        http = self.ctx.http
        await http.limiter.acquire(f"{http.rate_key}:{provider}", requests / per_seconds, float(requests))

    async def _fetch(self, provider: str, symbol: str, start: date, end: date, budget: MonthlyBudget) -> list[dict[str, Any]]:
        if provider == "stooq":
            key = (self.secrets.get("stooq_api_key") or "").strip()
            params = {"s": symbol, "i": "d", "d1": start.strftime("%Y%m%d"), "d2": end.strftime("%Y%m%d")}
            if key:
                params["apikey"] = key
            res = await self.ctx.http.get(STOOQ, params=params)
            return parse_stooq_csv(res.content)
        if provider == "yahoo":
            p1 = int(datetime.combine(start, time.min, tzinfo=timezone.utc).timestamp())
            p2 = int(datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc).timestamp())
            res = await self.ctx.http.get(
                f"{YAHOO}{symbol}",
                params={"period1": p1, "period2": p2, "interval": "1d", "events": "div,split"},
                headers={"User-Agent": BROWSER_UA},
            )
            return parse_yahoo_chart(res.json())
        if provider == "tiingo":
            key = (self.secrets.get("tiingo_api_key") or "").strip()
            if not key:
                raise NotConfigured("Tiingo API token is not set", field="tiingo_api_key")
            await self._pace("tiingo", TIINGO_FREE_PACE)
            res = await self.ctx.http.get(
                f"{TIINGO}{symbol}/prices",
                params={"startDate": start.isoformat(), "endDate": end.isoformat(), "format": "json"},
                headers={"Authorization": f"Token {key}"},
            )
            return parse_tiingo_daily(res.json())
        if provider == "massive":
            key = (self.secrets.get("massive_api_key") or "").strip()
            if not key:
                raise NotConfigured("Massive API key is not set", field="massive_api_key")
            free = self._massive_free()
            if free:
                start = max(start, end - timedelta(days=MASSIVE_FREE_HISTORY_DAYS))
                await self._pace("massive", MASSIVE_FREE_PACE)
            else:
                budget.reserve(1)
            res = await self.ctx.http.get(
                f"{MASSIVE}{symbol}/range/1/day/{start.isoformat()}/{end.isoformat()}",
                params={"adjusted": "true", "sort": "asc", "limit": 50000, "apiKey": key},
            )
            if not free:
                budget.spend(1)
            return parse_massive_aggs(res.json())
        raise ConnectorError(f"Unknown provider '{provider}'", ErrorClass.INVALID)

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        if stream != "daily_bars":
            raise ConnectorError(f"Unknown stream '{stream}'", ErrorClass.INVALID)
        last: dict[str, str] = dict(cursor.get("last") or {})
        budget = MonthlyBudget("Massive", cursor, self.config, self.ctx.now)
        providers = [p for p in as_list(self.config.get("providers")) or ["stooq", "yahoo"] if p in PROVIDERS]
        today = self.ctx.now.date()
        history = int(self.config.get("history_days") or 400)
        failures: dict[str, str] = {}
        attempted = list(dict.fromkeys(t.strip() for t in as_list(self.config.get("tickers")) if t.strip()))
        classes: dict[str, set] = {}
        for ticker in attempted:
            prev = parse_datetime(last.get(ticker))
            start = prev.date() if prev else today - timedelta(days=history)
            if since is not None and (prev is None or since.date() < start):
                start = min(start, since.date())
            bars: list[dict[str, Any]] = []
            used: str | None = None
            errors: list[str] = []
            for provider in providers:
                symbol = self._symbol(ticker, provider)
                if not symbol:
                    continue
                try:
                    bars = await self._fetch(provider, symbol, start, today, budget)
                except ConnectorError as exc:  # includes BudgetExceeded: fall through to the next provider
                    errors.append(f"{provider}: {exc}"[:300])
                    classes.setdefault(ticker, set()).add(exc.error_class)
                    continue
                used = provider
                break
            if used is None:
                failures[ticker] = "; ".join(errors) or "no provider configured for this ticker"
                logger.warning("prices: no data for %s (%s)", ticker, failures[ticker])
                continue
            bars = [b for b in bars if b["date"] >= start.isoformat()]
            records = [
                RawRecord(stream, f"{ticker}@{b['date']}", {"ticker": ticker, "provider": used, "symbol": self._symbol(ticker, used), **b})
                for b in bars
            ]
            if bars:
                last[ticker] = max(b["date"] for b in bars)
            yield ChangeBatch(records=records, cursor={"last": dict(last), "usage": budget.snapshot(), "failures": failures})
        if failures:
            # Commit the cursor (incl. the per-ticker failures) first, then make the
            # sync report the problem instead of a silent success.
            yield ChangeBatch(records=[], cursor={"last": dict(last), "usage": budget.snapshot(), "failures": failures})
            raise _failures_error(failures, attempted, classes)

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        return [
            Item(
                kind="price_bar",
                external_id=record.external_id,
                title=f"{p.get('ticker')} {p.get('date')} close {p.get('close')}",
                published_at=parse_datetime(p.get("date")),
                meta={
                    k: p.get(k)
                    for k in ("ticker", "date", "open", "high", "low", "close", "adj_close", "volume", "vwap", "provider", "symbol")
                    if p.get(k) is not None
                },
            )
        ]
