from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import httpx

from infra.connectors.sources.arxiv import ArxivConnector, split_arxiv_id
from infra.connectors.testing import collect, make_connector, mock_transport

HEAD = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"
 xmlns:arxiv="http://arxiv.org/schemas/atom">
<title type="html">ArXiv Query</title><opensearch:totalResults>3</opensearch:totalResults>
"""


def entry(aid: str, published: str, title: str, affiliation: bool = False) -> bytes:
    aff = b"<arxiv:affiliation>Lab A</arxiv:affiliation>" if affiliation else b""
    return (
        f"""<entry><id>http://arxiv.org/abs/{aid}</id>
<updated>{published}</updated><published>{published}</published>
<title>{title}
  extra</title><summary>  We study
 things. </summary>
<author><name>Ada Lovelace</name>""".encode()
        + aff
        + f"""</author><author><name>Alan Turing</name></author>
<arxiv:comment>12 pages</arxiv:comment>
<link href="http://arxiv.org/abs/{aid}" rel="alternate" type="text/html"/>
<link title="pdf" href="http://arxiv.org/pdf/{aid}" rel="related" type="application/pdf"/>
<arxiv:primary_category term="cs.CL" scheme="http://arxiv.org/schemas/atom"/>
<category term="cs.CL" scheme="http://arxiv.org/schemas/atom"/>
<category term="cs.LG" scheme="http://arxiv.org/schemas/atom"/>
</entry>""".encode()
    )


FEED = (
    HEAD
    + entry("2611.00003v2", "2026-11-11T18:00:00Z", "Paper three", affiliation=True)
    + entry("2611.00002v1", "2026-11-10T18:00:00Z", "Paper two")
    + entry("2611.00001v1", "2026-11-09T18:00:00Z", "Paper one")
    + b"</feed>"
)
CONFIG = {"categories": ["cs.CL", "cs.LG"], "authors": ["Ada Lovelace"], "max_results_per_page": 100}


def test_split_arxiv_id():
    assert split_arxiv_id("http://arxiv.org/abs/2611.00003v2") == ("2611.00003", 2)
    assert split_arxiv_id("http://arxiv.org/abs/hep-th/9901001v1") == ("hep-th/9901001", 1)


async def test_arxiv_reads_and_normalizes():
    queries = []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(parse_qs(urlparse(str(request.url)).query))
        return httpx.Response(200, content=FEED)

    conn = make_connector(ArxivConnector, CONFIG, transport=mock_transport({"https://export.arxiv.org/api/query": handler}))
    batches, items, cursor = await collect(conn, "papers")

    q = queries[0]
    assert q["search_query"] == ['(cat:cs.CL OR cat:cs.LG) AND (au:"Ada Lovelace")']
    assert q["sortBy"] == ["submittedDate"] and q["sortOrder"] == ["descending"]
    assert len(queries) == 1  # short page ends paging

    assert [i.external_id for i in items] == ["2611.00003", "2611.00002", "2611.00001"]
    top = items[0]
    assert top.kind == "paper"
    assert top.title == "Paper three extra"
    assert top.text == "We study things."
    assert top.authors == ["Ada Lovelace", "Alan Turing"]
    assert top.url == "http://arxiv.org/abs/2611.00003v2"
    assert top.meta["version"] == 2
    assert top.meta["primary_category"] == "cs.CL"
    assert top.meta["categories"] == ["cs.CL", "cs.LG"]
    assert top.meta["pdf_url"] == "http://arxiv.org/pdf/2611.00003v2"
    assert top.meta["comment"] == "12 pages"
    assert top.meta["affiliations"] == {"Ada Lovelace": "Lab A"}
    assert "affiliations" not in items[1].meta
    assert cursor["last_published"].startswith("2026-11-11T18:00:00")


async def test_arxiv_incremental_no_duplicates_and_new_version():
    conn = make_connector(ArxivConnector, CONFIG, transport=mock_transport({"https://export.arxiv.org/api/query": FEED}))
    _, _, cursor = await collect(conn, "papers")

    conn = make_connector(ArxivConnector, CONFIG, transport=mock_transport({"https://export.arxiv.org/api/query": FEED}))
    _, items, cursor2 = await collect(conn, "papers", cursor=cursor)
    assert items == []
    assert cursor2["last_published"] == cursor["last_published"]

    # A new version of the newest paper, plus one brand-new paper.
    feed2 = (
        HEAD
        + entry("2611.00004v1", "2026-11-12T18:00:00Z", "Paper four")
        + entry("2611.00003v3", "2026-11-11T18:00:00Z", "Paper three")
        + entry("2611.00002v1", "2026-11-10T18:00:00Z", "Paper two")
        + b"</feed>"
    )
    conn = make_connector(ArxivConnector, CONFIG, transport=mock_transport({"https://export.arxiv.org/api/query": feed2}))
    _, items, cursor3 = await collect(conn, "papers", cursor=cursor2)
    assert [(i.external_id, i.meta["version"]) for i in items] == [("2611.00004", 1), ("2611.00003", 3)]
    assert cursor3["last_published"].startswith("2026-11-12")


async def test_arxiv_watermark_holds_until_last_page():
    pages = [
        HEAD + entry("2611.00003v1", "2026-11-11T18:00:00Z", "Three") + b"</feed>",
        HEAD + entry("2611.00002v1", "2026-11-10T18:00:00Z", "Two") + b"</feed>",
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        start = int(parse_qs(urlparse(str(request.url)).query)["start"][0])
        return httpx.Response(200, content=pages[start] if start < len(pages) else HEAD + b"</feed>")

    conn = make_connector(
        ArxivConnector,
        {"categories": ["cs.CL"], "max_results_per_page": 1, "max_pages": 2},
        transport=mock_transport({"https://export.arxiv.org/api/query": handler}),
    )
    since = datetime(2026, 11, 1, tzinfo=timezone.utc)
    batches, items, cursor = await collect(conn, "papers", since=since)
    assert len(batches) == 2
    assert batches[0].cursor["last_published"] is None  # page 1 must not move the watermark
    assert batches[0].cursor["seen_ids"] == ["2611.00003v1"]
    assert cursor["last_published"].startswith("2026-11-11")
    assert [i.external_id for i in items] == ["2611.00003", "2611.00002"]
