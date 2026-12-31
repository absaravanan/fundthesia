"""Paid connectors: off by default (cap 0), budget counted, payloads normalized."""

from datetime import datetime, timezone

import httpx
import pytest

from infra.connectors.base import BudgetExceeded, ConnectorError, ErrorClass, MemorySnapshots
from infra.connectors.sources.crunchbase import CrunchbaseConnector
from infra.connectors.sources.newsapi import NewsApiConnector
from infra.connectors.sources.openalex import OpenAlexConnector, abstract_from_index
from infra.connectors.testing import collect, make_connector, mock_transport

NOW = datetime(2026, 11, 12, 6, tzinfo=timezone.utc)
CAP = {"monthly_request_cap": 100, "cost_per_request_usd": 0.001}


# -- shared budget behaviour ----------------------------------------------------
@pytest.mark.parametrize(
    "cls,cfg,stream,secrets",
    [
        (OpenAlexConnector, {"author_ids": ["A1"]}, "authors", {"api_key": "k"}),
        (CrunchbaseConnector, {"organizations": ["anthropic"]}, "organizations", {"api_key": "k"}),
        (NewsApiConnector, {"queries": ["Anthropic"]}, "articles", {"api_key": "k"}),
    ],
)
async def test_default_cap_blocks_paid_calls(cls, cfg, stream, secrets):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may be sent with the default cap of 0")

    conn = make_connector(cls, cfg, secrets=secrets, transport=mock_transport(handler), now=NOW)
    with pytest.raises(BudgetExceeded):
        await collect(conn, stream)


@pytest.mark.parametrize(
    "cls,cfg,stream",
    [
        (OpenAlexConnector, {"author_ids": ["A1"], **CAP}, "authors"),
        (CrunchbaseConnector, {"organizations": ["anthropic"], **CAP}, "organizations"),
        (NewsApiConnector, {"queries": ["Anthropic"], **CAP}, "articles"),
    ],
)
async def test_missing_key_is_auth(cls, cfg, stream):
    conn = make_connector(cls, cfg, transport=mock_transport({}), now=NOW)
    with pytest.raises(ConnectorError) as exc:
        await collect(conn, stream)
    assert exc.value.error_class == ErrorClass.AUTH


# -- OpenAlex -----------------------------------------------------------------------
def oa_author(insts):
    return {
        "id": "https://openalex.org/A1",
        "orcid": "https://orcid.org/0000-0001",
        "display_name": "Ada Lovelace",
        "display_name_alternatives": ["A. Lovelace"],
        "last_known_institutions": [{"display_name": i} for i in insts],
        "affiliations": [{"institution": {"display_name": i}, "years": [2026]} for i in insts],
        "works_count": 40,
        "cited_by_count": 900,
        "summary_stats": {"h_index": 11},
    }


def test_abstract_from_inverted_index():
    assert abstract_from_index({"We": [0], "scale": [1, 3], "and": [2]}) == "We scale and scale"
    assert abstract_from_index(None) is None


async def test_openalex_author_change_and_usage():
    snaps = MemorySnapshots()

    def handler(insts):
        def h(request: httpx.Request) -> httpx.Response:
            assert request.url.params["api_key"] == "k"
            return httpx.Response(200, json=oa_author(insts))
        return h

    conn = make_connector(OpenAlexConnector, {"author_ids": ["https://openalex.org/A1"], **CAP}, secrets={"api_key": "k"},
                          transport=mock_transport(handler(["OpenAI"])), snapshots=snaps, now=NOW)
    _, items, cursor = await collect(conn, "authors")
    assert items[0].kind == "openalex_author" and items[0].meta["institutions"] == ["OpenAI"]
    assert cursor["usage"]["requests"] == 1

    conn2 = make_connector(OpenAlexConnector, {"author_ids": ["A1"], **CAP}, secrets={"api_key": "k"},
                           transport=mock_transport(handler(["Periodic Labs"])), snapshots=snaps, now=NOW)
    _, items2, cursor2 = await collect(conn2, "authors", cursor=cursor)
    assert items2[0].kind == "profile_change"
    assert items2[0].meta["before_institutions"] == ["OpenAI"] and items2[0].meta["institutions"] == ["Periodic Labs"]
    assert cursor2["usage"]["requests"] == 2


async def test_openalex_works_paging():
    pages = {
        "*": {"meta": {"next_cursor": "c2"}, "results": [{"id": "https://openalex.org/W1", "title": "Paper", "publication_date": "2026-10-01",
                                                          "abstract_inverted_index": {"Hello": [0]}, "authorships": [
                                                              {"author": {"id": "https://openalex.org/A1", "display_name": "Ada"},
                                                               "institutions": [{"display_name": "OpenAI"}]}]}]},
        "c2": {"meta": {"next_cursor": None}, "results": [{"id": "https://openalex.org/W2", "title": "Paper 2", "publication_date": "2026-09-01"}]},
    }

    def h(request: httpx.Request) -> httpx.Response:
        assert request.url.params["filter"].startswith("author.id:A1,from_publication_date:")
        return httpx.Response(200, json=pages[request.url.params["cursor"]])

    conn = make_connector(OpenAlexConnector, {"author_ids": ["A1"], **CAP}, secrets={"api_key": "k"}, transport=mock_transport(h), now=NOW)
    _, items, cursor = await collect(conn, "works")
    assert [i.external_id for i in items] == ["W1", "W2"]
    assert items[0].text == "Hello" and items[0].meta["author_institutions"][0]["institutions"] == ["OpenAI"]
    assert cursor["usage"]["requests"] == 2


# -- Crunchbase -------------------------------------------------------------------
def cb_body(rounds, total=1_000):
    return {
        "properties": {
            "identifier": {"value": "Anthropic", "permalink": "anthropic"},
            "last_funding_type": rounds[-1]["investment_type"] if rounds else None,
            "funding_total": {"value_usd": total},
            "num_funding_rounds": len(rounds),
        },
        "cards": {"raised_funding_rounds": rounds},
    }


def cb_round(uuid, kind="series_f", raised=13e9, post=183e9):
    return {
        "identifier": {"uuid": uuid, "value": f"Series F - Anthropic ({uuid})", "permalink": f"anthropic-{uuid}"},
        "announced_on": "2026-09-02",
        "investment_type": kind,
        "money_raised": {"value_usd": raised},
        "post_money_valuation": {"value_usd": post},
        "lead_investor_identifiers": [{"value": "ICONIQ"}],
        "num_investors": 20,
    }


async def test_crunchbase_baseline_then_new_round_and_change():
    snaps = MemorySnapshots()
    cfg = {"organizations": ["Anthropic"], **CAP}

    def h(body):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["x-cb-user-key"] == "k"
            assert request.url.params["card_ids"] == "raised_funding_rounds"
            return httpx.Response(200, json=body)
        return handler

    conn = make_connector(CrunchbaseConnector, cfg, secrets={"api_key": "k"}, transport=mock_transport(h(cb_body([cb_round("r1")]))), snapshots=snaps, now=NOW)
    _, items, cursor = await collect(conn, "organizations")
    assert items == []  # history is the silent baseline

    body2 = cb_body([cb_round("r1"), cb_round("r2", kind="series_g", raised=30e9, post=380e9)], total=50_000)
    conn2 = make_connector(CrunchbaseConnector, cfg, secrets={"api_key": "k"}, transport=mock_transport(h(body2)), snapshots=snaps, now=NOW)
    _, items2, cursor2 = await collect(conn2, "organizations", cursor=cursor)
    kinds = {i.kind: i for i in items2}
    assert set(kinds) == {"funding_round", "org_change"}
    r = kinds["funding_round"]
    assert r.title == "Anthropic: series_g $30,000M at $380.0B post"
    assert r.meta["lead_investors"] == ["ICONIQ"] and r.external_id == "round:r2"
    assert "funding_total" in kinds["org_change"].meta["changes"]
    assert cursor2["usage"]["requests"] == 2


# -- NewsAPI ------------------------------------------------------------------------
async def test_newsapi_incremental_by_published_at():
    arts = [
        {"source": {"id": "reuters", "name": "Reuters"}, "author": "A, B", "title": "Lab raises", "url": "https://r.example/1",
         "publishedAt": "2026-11-12T05:00:00Z", "description": "desc"},
        {"source": {"name": "FT"}, "title": "Older", "url": "https://ft.example/2", "publishedAt": "2026-11-11T07:00:00Z"},
    ]

    def h(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "k"
        return httpx.Response(200, json={"status": "ok", "totalResults": 2, "articles": arts})

    cfg = {"queries": ["Anthropic"], "domains": ["reuters.com", "ft.com"], **CAP}
    conn = make_connector(NewsApiConnector, cfg, secrets={"api_key": "k"}, transport=mock_transport(h), now=NOW)
    _, items, cursor = await collect(conn, "articles")
    assert [i.url for i in items] == ["https://r.example/1", "https://ft.example/2"]
    assert items[0].authors == ["A", "B"] and items[0].meta["source"] == "Reuters"

    conn2 = make_connector(NewsApiConnector, cfg, secrets={"api_key": "k"}, transport=mock_transport(h), now=NOW)
    _, items2, cursor2 = await collect(conn2, "articles", cursor=cursor)
    assert items2 == []  # nothing newer than the stored watermark
    assert cursor2["usage"]["requests"] == 2


async def test_newsapi_error_payload():
    conn = make_connector(NewsApiConnector, {"queries": ["x"], **CAP}, secrets={"api_key": "bad"},
                          transport=mock_transport({"https://newsapi.org/v2/everything": {"status": "error", "code": "apiKeyInvalid", "message": "bad"}}), now=NOW)
    with pytest.raises(ConnectorError) as exc:
        await collect(conn, "articles")
    assert exc.value.error_class == ErrorClass.AUTH
