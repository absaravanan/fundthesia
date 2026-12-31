from datetime import datetime, timezone

import httpx
import pytest

from infra.connectors.base import ConnectorError, ErrorClass
from infra.connectors.sources.gdelt import GdeltConnector, canonical_url
from infra.connectors.testing import collect, make_connector, mock_transport

NOW = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)
API = "https://api.gdeltproject.org/api/v2/doc/doc"

ARTICLES = {
    "articles": [
        {
            "url": "https://news.example.com/ai/anthropic-model?utm_source=x",
            "url_mobile": "",
            "title": "Anthropic ships a model",
            "seendate": "20261112T101500Z",
            "socialimage": "https://news.example.com/img.jpg",
            "domain": "news.example.com",
            "language": "English",
            "sourcecountry": "United States",
        },
        {
            "url": "https://other.example.org/openai-deal/",
            "url_mobile": "",
            "title": "OpenAI signs deal",
            "seendate": "20261112T091500Z",
            "socialimage": "",
            "domain": "other.example.org",
            "language": "English",
            "sourcecountry": "United Kingdom",
        },
    ]
}

CONFIG = {"queries": [{"name": "labs", "query": '"Anthropic" OR "OpenAI"'}], "source_lang": "english"}


async def test_gdelt_reads_and_normalizes():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=ARTICLES)

    conn = make_connector(GdeltConnector, CONFIG, transport=mock_transport({API: handler}), now=NOW)
    _, items, cursor = await collect(conn, "articles")
    p = seen[0].url.params
    assert p["query"] == '("Anthropic" OR "OpenAI") sourcelang:english'
    assert p["mode"] == "ArtList" and p["format"] == "json" and p["sort"] == "DateDesc"
    assert p["startdatetime"] == "20261111120000" and p["enddatetime"] == "20261112120000"
    assert p["maxrecords"] == "75"

    assert [i.title for i in items] == ["Anthropic ships a model", "OpenAI signs deal"]
    first = items[0]
    assert first.kind == "news"
    assert len(first.external_id) == 32
    assert first.published_at == datetime(2026, 11, 12, 10, 15, tzinfo=timezone.utc)
    assert first.meta["seendate"] == "20261112T101500Z"
    assert first.meta["query_name"] == "labs"
    assert first.meta["domain"] == "news.example.com"
    assert cursor["queries"]["labs"]["last_seendate"] == "2026-11-12T10:15:00+00:00"


async def test_gdelt_incremental_overlap_dedupes():
    conn = make_connector(GdeltConnector, CONFIG, transport=mock_transport({API: ARTICLES}), now=NOW)
    _, _, cursor = await collect(conn, "articles")

    newer = {"articles": ARTICLES["articles"] + [
        {"url": "https://third.example.net/x", "title": "New", "seendate": "20261112T113000Z", "domain": "third.example.net"},
        # same article, tracking param differs -> same canonical url
        {"url": "https://NEWS.example.com/ai/anthropic-model#top", "title": "dup", "seendate": "20261112T101500Z"},
    ]}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=newer)

    later = datetime(2026, 11, 12, 13, 0, tzinfo=timezone.utc)
    conn2 = make_connector(GdeltConnector, CONFIG, transport=mock_transport({API: handler}), now=later)
    _, items, cursor2 = await collect(conn2, "articles", cursor=cursor)
    assert seen[0].url.params["startdatetime"] == "20261112100000"  # last seendate - 15 min
    assert [i.title for i in items] == ["New"]
    assert cursor2["queries"]["labs"]["last_seendate"] == "2026-11-12T11:30:00+00:00"


async def test_gdelt_non_json_is_retryable_error():
    transport = mock_transport({API: httpx.Response(200, content=b"Your query was too short or too long.")})
    conn = make_connector(GdeltConnector, CONFIG, transport=transport, now=NOW)
    with pytest.raises(ConnectorError) as err:
        await collect(conn, "articles")
    assert err.value.error_class == ErrorClass.RETRYABLE


async def test_gdelt_rate_limit_text_and_empty_object():
    transport = mock_transport({API: httpx.Response(200, content=b"Please limit requests to one every 5 seconds")})
    conn = make_connector(GdeltConnector, CONFIG, transport=transport, now=NOW)
    with pytest.raises(ConnectorError) as err:
        await collect(conn, "articles")
    assert err.value.error_class == ErrorClass.RATE_LIMITED

    conn = make_connector(GdeltConnector, {"queries": ["Anthropic"]}, transport=mock_transport({API: {}}), now=NOW)
    batches, items, cursor = await collect(conn, "articles")
    assert items == [] and len(batches) == 1
    assert cursor["queries"]["Anthropic"]["last_seendate"] is None


def test_canonical_url():
    assert canonical_url("HTTPS://Ex.COM/a/?utm_medium=x&id=3#frag") == "https://ex.com/a?id=3"
