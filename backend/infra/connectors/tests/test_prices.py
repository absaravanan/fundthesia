from datetime import datetime, timezone

import httpx
import pytest

from infra.connectors.base import ConnectorError, ErrorClass
from infra.connectors.sources.prices import PricesConnector, parse_stooq_csv
from infra.connectors.testing import collect, make_connector, mock_transport

NOW = datetime(2026, 11, 12, 22, 30, tzinfo=timezone.utc)
STOOQ = "https://stooq.com/q/d/l/"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
MASSIVE = "https://api.massive.com/v2/aggs/ticker/"

STOOQ_CSV = "Date,Open,High,Low,Close,Volume\n2026-11-10,100,105,99,104,1000\n2026-11-11,104,106,101,102.5,1200\n"


def yahoo_chart(closes: list[float]) -> dict:
    base = int(datetime(2026, 11, 10, 14, 30, tzinfo=timezone.utc).timestamp())
    stamps = [base + i * 86400 for i in range(len(closes))]
    return {
        "chart": {
            "result": [
                {
                    "meta": {"gmtoffset": 32400},
                    "timestamp": stamps,
                    "indicators": {
                        "quote": [{"open": closes, "high": closes, "low": closes, "close": closes, "volume": [1] * len(closes)}],
                        "adjclose": [{"adjclose": [c * 0.99 for c in closes]}],
                    },
                }
            ],
            "error": None,
        }
    }


def test_stooq_html_means_auth():
    with pytest.raises(ConnectorError) as exc:
        parse_stooq_csv(b"<html>Get your apikey</html>")
    assert exc.value.error_class == ErrorClass.AUTH
    assert parse_stooq_csv(b"No data") == []
    assert parse_stooq_csv(STOOQ_CSV.encode())[1]["close"] == 102.5


async def test_fallback_and_overrides_and_cursor():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.host == "stooq.com":
            assert request.url.params["apikey"] == "sk"
            assert request.url.params["s"] == "mu.us"
            return httpx.Response(200, text=STOOQ_CSV)
        if request.url.path.endswith("/000660.KS"):
            return httpx.Response(200, json=yahoo_chart([210000.0, 212000.0]))
        return httpx.Response(404)

    cfg = {"tickers": ["MU", "000660.KS"], "providers": ["stooq", "yahoo"]}
    conn = make_connector(PricesConnector, cfg, secrets={"stooq_api_key": "sk"}, transport=mock_transport(handler), now=NOW)
    _, items, cursor = await collect(conn, "daily_bars")
    by_id = {i.external_id: i for i in items}
    assert set(by_id) == {"MU@2026-11-10", "MU@2026-11-11", "000660.KS@2026-11-10", "000660.KS@2026-11-11"}
    assert by_id["MU@2026-11-11"].meta["provider"] == "stooq"
    assert by_id["000660.KS@2026-11-10"].meta["provider"] == "yahoo"  # no stooq symbol for .KS
    assert by_id["000660.KS@2026-11-10"].meta["adj_close"] == pytest.approx(207900.0)
    assert cursor["last"] == {"MU": "2026-11-11", "000660.KS": "2026-11-11"}
    assert not any("stooq.com" in c and "000660" in c for c in calls)

    # Next run starts from the last bar (inclusive) so a partial bar gets corrected.
    def handler2(request: httpx.Request) -> httpx.Response:
        if request.url.host == "stooq.com":
            assert request.url.params["d1"] == "20261111"
            return httpx.Response(200, text="Date,Open,High,Low,Close,Volume\n2026-11-11,104,106,101,103,1300\n")
        return httpx.Response(200, json=yahoo_chart([212000.0]))

    conn2 = make_connector(PricesConnector, {**cfg, "symbol_overrides": [{"ticker": "000660.KS", "stooq": "000660.kr"}]},
                           secrets={"stooq_api_key": "sk"}, transport=mock_transport(handler2), now=NOW)
    _, items2, _ = await collect(conn2, "daily_bars", cursor=cursor)
    mu = [i for i in items2 if i.meta["ticker"] == "MU"]
    assert [i.external_id for i in mu] == ["MU@2026-11-11"] and mu[0].meta["close"] == 103.0


async def test_massive_budget_blocks_then_falls_back():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host != "api.massive.com", "cap 0 must block paid calls"
        return httpx.Response(200, json=yahoo_chart([50.0]))

    cfg = {"tickers": ["NVDA"], "providers": ["massive", "yahoo"], "massive_plan": "paid", "monthly_request_cap": 0}
    conn = make_connector(PricesConnector, cfg, secrets={"massive_api_key": "mk"}, transport=mock_transport(handler), now=NOW)
    _, items, cursor = await collect(conn, "daily_bars")
    assert items[0].meta["provider"] == "yahoo"


async def test_massive_paid_counts_usage():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["apiKey"] == "mk"
        assert "/NVDA/range/1/day/" in request.url.path
        t = int(datetime(2026, 11, 11, tzinfo=timezone.utc).timestamp() * 1000)
        return httpx.Response(200, json={"status": "OK", "results": [{"t": t, "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 10, "vw": 1.4}]})

    cfg = {"tickers": ["NVDA"], "providers": ["massive"], "massive_plan": "paid", "monthly_request_cap": 10, "cost_per_request_usd": 0.01}
    conn = make_connector(PricesConnector, cfg, secrets={"massive_api_key": "mk"}, transport=mock_transport(handler), now=NOW)
    _, items, cursor = await collect(conn, "daily_bars")
    assert items[0].meta["vwap"] == 1.4
    assert cursor["usage"] == {"month": "2026-11", "requests": 1, "est_cost_usd": 0.01}


async def test_massive_free_ignores_budget_and_clamps_history():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        t = int(datetime(2026, 11, 11, tzinfo=timezone.utc).timestamp() * 1000)
        return httpx.Response(200, json={"status": "OK", "results": [{"t": t, "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 10}]})

    # Default plan is free: the cap of 0 does not block it, and nothing is counted.
    cfg = {"tickers": ["NVDA", "000660.KS"], "providers": ["massive"], "history_days": 2000}
    conn = make_connector(PricesConnector, cfg, secrets={"massive_api_key": "mk"}, transport=mock_transport(handler), now=NOW)
    batches, err = await _drain(conn)
    assert err is not None and "000660.KS" in str(err)  # US only on Massive
    assert len(seen) == 1 and "/NVDA/range/1/day/2024-11-12/2026-11-12" in seen[0]  # 2-year free history
    assert batches[-1].cursor["usage"]["requests"] == 0


async def test_tiingo_adjusted_closes_and_errors():
    rows = [
        {"date": "2026-11-10T00:00:00.000Z", "open": 50, "high": 52, "low": 49, "close": 51, "volume": 900, "adjClose": 50.5},
        {"date": "2026-11-11T00:00:00.000Z", "open": 51, "high": 53, "low": 50, "close": 52, "volume": 950, "adjClose": 51.5},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Token tk"
        if request.url.path == "/tiingo/daily/SOXX/prices":
            assert request.url.params["startDate"] == "2026-10-13" and request.url.params["endDate"] == "2026-11-12"
            return httpx.Response(200, json=rows)
        return httpx.Response(200, json={"detail": "Error: Ticker 'NOPE' not found"})

    cfg = {"tickers": ["SOXX", "NOPE", "^NDX"], "providers": ["tiingo"], "history_days": 30}
    conn = make_connector(PricesConnector, cfg, secrets={"tiingo_api_key": "tk"}, transport=mock_transport(handler), now=NOW)
    batches, err = await _drain(conn)
    items = [it for b in batches for r in b.records for it in conn.normalize(r)]
    assert [i.external_id for i in items] == ["SOXX@2026-11-10", "SOXX@2026-11-11"]
    assert items[1].meta["adj_close"] == 51.5 and items[1].meta["provider"] == "tiingo"
    assert err is not None and err.error_class == ErrorClass.PERMANENT
    assert batches[-1].cursor["failures"].keys() == {"NOPE", "^NDX"}
    assert "not found" in batches[-1].cursor["failures"]["NOPE"]


async def test_tiingo_missing_token_falls_back_to_yahoo():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host != "api.tiingo.com"
        return httpx.Response(200, json=yahoo_chart([10.0]))

    cfg = {"tickers": ["QQQ"], "providers": ["tiingo", "yahoo"]}
    conn = make_connector(PricesConnector, cfg, transport=mock_transport(handler), now=NOW)
    _, items, _ = await collect(conn, "daily_bars")
    assert items[0].meta["provider"] == "yahoo"


async def _drain(conn):
    """Collect batches until the generator finishes or raises; return (batches, error)."""
    batches = []
    try:
        async for batch in conn.list_changes("daily_bars", since=None, cursor={}):
            batches.append(batch)
    except ConnectorError as exc:
        return batches, exc
    return batches, None


async def test_all_tickers_failing_raises_after_recording():
    """Every ticker failing must not look like a successful sync (auth -> AUTH)."""
    conn = make_connector(PricesConnector, {"tickers": ["ZZZZ"], "providers": ["stooq"]}, transport=mock_transport({STOOQ: "<html>key</html>"}), now=NOW)
    batches, err = await _drain(conn)
    assert err is not None and err.error_class == ErrorClass.AUTH
    assert "ZZZZ" in str(err)
    assert batches and "ZZZZ" in batches[-1].cursor["failures"]  # cursor committed before the raise


async def test_rate_limited_everywhere_is_retryable():
    conn = make_connector(PricesConnector, {"tickers": ["NVDA", "AMD"], "providers": ["yahoo"]},
                          transport=mock_transport(lambda r: httpx.Response(429)), now=NOW)
    batches, err = await _drain(conn)
    assert err is not None and err.error_class == ErrorClass.RETRYABLE
    assert "any of the 2 tickers" in str(err)


async def test_some_tickers_failing_is_partial_and_keeps_good_data():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/NVDA"):
            return httpx.Response(200, json=yahoo_chart([100.0, 101.0]))
        return httpx.Response(404)

    conn = make_connector(PricesConnector, {"tickers": ["NVDA", "NOPE"], "providers": ["yahoo"]}, transport=mock_transport(handler), now=NOW)
    batches, err = await _drain(conn)
    assert err is not None and err.error_class == ErrorClass.PERMANENT
    assert "1 of 2 tickers: NOPE" in str(err)
    assert sum(len(b.records) for b in batches) == 2
    assert batches[-1].cursor["last"]["NVDA"]
