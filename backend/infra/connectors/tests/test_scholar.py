import json
from datetime import datetime, timezone

import httpx

from infra.connectors.base import MemorySnapshots
from infra.connectors.sources.scholar import SemanticScholarConnector, _author_ids
from infra.connectors.testing import collect, make_connector, mock_transport

NOW = datetime(2026, 11, 12, 6, tzinfo=timezone.utc)
API = "https://api.semanticscholar.org/graph/v1"


def author(aff=("OpenAI",), papers=40):
    return {
        "authorId": "1234",
        "externalIds": {"ORCID": "0000-0001-2345-6789", "DBLP": ["Ada L."]},
        "url": "https://www.semanticscholar.org/author/1234",
        "name": "Ada Lovelace",
        "aliases": ["A. Lovelace"],
        "affiliations": list(aff),
        "homepage": "https://ada.example",
        "paperCount": papers,
        "citationCount": 1000,
        "hIndex": 12,
    }


def test_author_ids_accepts_urls():
    assert _author_ids(["https://www.semanticscholar.org/author/Ada-Lovelace/1234", "1234", "x", " 99 "]) == ["1234", "99"]


async def test_authors_batch_identity_then_affiliation_change():
    snaps = MemorySnapshots()
    seen_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        assert request.method == "POST" and request.url.path.endswith("/author/batch")
        assert request.headers.get("x-api-key") == "k"
        assert json.loads(request.content) == {"ids": ["1234", "404"]}
        return httpx.Response(200, json=[author(), None])

    cfg = {"author_ids": ["1234", "404"]}
    conn = make_connector(SemanticScholarConnector, cfg, secrets={"api_key": "k"}, transport=mock_transport(handler), snapshots=snaps, now=NOW)
    _, items, _ = await collect(conn, "authors")
    assert len(items) == 1
    it = items[0]
    assert it.kind == "scholar_author" and it.external_id == "1234"
    assert it.meta["orcid"] == "0000-0001-2345-6789" and it.meta["affiliations"] == ["OpenAI"]

    # Metric drift only: nothing.
    conn2 = make_connector(
        SemanticScholarConnector, {"author_ids": ["1234"]}, transport=mock_transport({f"{API}/author/batch": [author(papers=41)]}), snapshots=snaps, now=NOW
    )
    _, items2, _ = await collect(conn2, "authors")
    assert items2 == []

    conn3 = make_connector(
        SemanticScholarConnector,
        {"author_ids": ["1234"]},
        transport=mock_transport({f"{API}/author/batch": [author(aff=("Safe Superintelligence",))]}),
        snapshots=snaps,
        now=NOW,
    )
    _, items3, _ = await collect(conn3, "authors")
    assert len(items3) == 1 and items3[0].kind == "profile_change"
    assert items3[0].meta["changes"]["affiliations"] == {"before": ["OpenAI"], "after": ["Safe Superintelligence"]}


async def test_papers_window_and_paging():
    page1 = {
        "offset": 0,
        "next": 100,
        "data": [
            {"paperId": "p1", "title": "New", "publicationDate": "2026-10-01", "year": 2026, "externalIds": {"ArXiv": "2610.00001"},
             "authors": [{"authorId": "1234", "name": "Ada Lovelace"}], "citationCount": 3, "influentialCitationCount": 1,
             "abstract": "We show...", "openAccessPdf": {"url": "https://arxiv.org/pdf/2610.00001"}},
            {"paperId": "p2", "title": "Old", "publicationDate": "2025-01-01", "year": 2025, "authors": []},
        ],
    }
    page2 = {"offset": 100, "data": [{"paperId": "p3", "title": "Year only", "publicationDate": None, "year": 2026, "authors": []}]}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=page2 if request.url.params.get("offset") == "100" else page1)

    conn = make_connector(SemanticScholarConnector, {"author_ids": ["1234"], "lookback_days": 120}, transport=mock_transport(handler), now=NOW)
    _, items, _ = await collect(conn, "papers")
    assert [i.external_id for i in items] == ["p1"]  # p2 too old, p3 dated 1 Jan 2026 outside 120 days
    p = items[0]
    assert p.url == "https://arxiv.org/abs/2610.00001" and p.meta["citation_count"] == 3
    assert p.authors == ["Ada Lovelace"]

    conn2 = make_connector(SemanticScholarConnector, {"author_ids": ["1234"], "lookback_days": 400}, transport=mock_transport(handler), now=NOW)
    _, items2, _ = await collect(conn2, "papers")
    assert [i.external_id for i in items2] == ["p1", "p3"]


async def test_author_search_once_per_name():
    cands = {"total": 2, "data": [author(), {**author(), "authorId": "999", "affiliations": []}]}
    conn = make_connector(
        SemanticScholarConnector, {"search_names": ["Ada Lovelace", "ada lovelace"]}, transport=mock_transport({f"{API}/author/search": cands}), now=NOW
    )
    _, items, cursor = await collect(conn, "author_search")
    assert [i.external_id for i in items] == ["ada lovelace:1234", "ada lovelace:999"]
    assert items[0].meta["rank"] == 0 and items[0].meta["candidates_total"] == 2

    conn2 = make_connector(SemanticScholarConnector, {"search_names": ["Ada Lovelace"]}, transport=mock_transport({}), now=NOW)
    batches, items2, _ = await collect(conn2, "author_search", cursor=cursor)
    assert items2 == [] and batches == []
