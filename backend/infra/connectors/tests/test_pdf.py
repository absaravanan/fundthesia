from datetime import datetime, timezone

import httpx

from infra.connectors.base import MemorySnapshots
from infra.connectors.pdf import extract_pdf, is_pdf, pdf_date
from infra.connectors.sources.crawl import CrawlConnector
from infra.connectors.sources.page_diff import PageDiffConnector, parse_csv_rows
from infra.connectors.testing import collect, make_connector, mock_transport

from .pdf_fixture import make_pdf

NOW = datetime(2026, 11, 12, 6, tzinfo=timezone.utc)
INDEX = "https://lab.example/system-cards"
CDN_PDF = "https://cdn.lab.example/files/model-4-system-card.pdf"
PDF_V1 = make_pdf(
    ["Model 4 System Card\nContributors: Ada Lovelace, Alan Turing", "Evaluations: SWE-bench 71 percent"],
    title="Model 4 System Card",
    created="D:20261028120000Z",
)


def test_extract_pdf_text_and_metadata():
    out = extract_pdf(PDF_V1)
    assert out["title"] == "Model 4 System Card"
    assert "Contributors: Ada Lovelace, Alan Turing" in out["text"]
    assert "SWE-bench 71 percent" in out["text"]
    assert out["published"].startswith("2026-10-28")
    assert out["page_count"] == 2 and out["truncated"] is False
    assert extract_pdf(PDF_V1, max_pages=1)["truncated"] is True


def test_is_pdf_and_dates():
    assert is_pdf(b"%PDF-1.7 ...")
    assert is_pdf(b"", "application/pdf; charset=binary")
    assert not is_pdf(b"<html>", "text/html", "https://x.example/a.pdf")
    assert pdf_date("D:20261028") == "2026-10-28"
    assert pdf_date(None) is None


def _index(links: list[str]) -> str:
    return "<html><body>" + "".join(f'<a href="{u}">x</a>' for u in links) + "</body></html>"


async def test_crawl_follows_cross_domain_pdf_and_extracts():
    snaps = MemorySnapshots()
    cfg = {"index_urls": [INDEX]}
    conn = make_connector(CrawlConnector, cfg, transport=mock_transport({INDEX: _index([])}), snapshots=snaps, now=NOW)
    await collect(conn, "articles")  # baseline

    routes = {
        INDEX: _index([CDN_PDF, "https://elsewhere.example/page"]),
        CDN_PDF: httpx.Response(200, content=PDF_V1, headers={"Content-Type": "application/pdf"}),
    }
    conn2 = make_connector(CrawlConnector, cfg, transport=mock_transport(routes), snapshots=snaps, now=NOW)
    _, items, _ = await collect(conn2, "articles")
    assert [i.url for i in items] == [CDN_PDF]  # other-domain HTML page still filtered
    item = items[0]
    assert item.kind == "article" and item.meta["format"] == "pdf"
    assert item.title == "Model 4 System Card"
    assert "Alan Turing" in item.text
    assert item.published_at == datetime(2026, 10, 28, 12, tzinfo=timezone.utc)


async def test_crawl_pdf_any_domain_off():
    snaps = MemorySnapshots()
    cfg = {"index_urls": [INDEX], "pdf_any_domain": False}
    conn = make_connector(CrawlConnector, cfg, transport=mock_transport({INDEX: _index([])}), snapshots=snaps)
    await collect(conn, "articles")
    conn2 = make_connector(CrawlConnector, cfg, transport=mock_transport({INDEX: _index([CDN_PDF])}), snapshots=snaps)
    _, items, _ = await collect(conn2, "articles")
    assert items == []


async def test_page_diff_reissued_pdf():
    snaps = MemorySnapshots()
    v2 = make_pdf(["Model 4 System Card\nContributors: Ada Lovelace, Alan Turing", "Evaluations: SWE-bench 74 percent"])
    cfg = {"urls": [CDN_PDF]}
    conn = make_connector(PageDiffConnector, cfg, transport=mock_transport({CDN_PDF: PDF_V1}), snapshots=snaps, now=NOW)
    _, items, _ = await collect(conn, "changes")
    assert items == []
    conn2 = make_connector(PageDiffConnector, cfg, transport=mock_transport({CDN_PDF: v2}), snapshots=snaps, now=NOW)
    _, items2, _ = await collect(conn2, "changes")
    assert len(items2) == 1
    assert "-Evaluations: SWE-bench 71 percent" in items2[0].text
    assert "+Evaluations: SWE-bench 74 percent" in items2[0].text


EPOCH = "https://epoch.example/data/frontier_ai_models.csv"
CSV_V1 = "Model,Organization,Training compute (FLOP),Publication date\nModel-4,Lab A,3e25,2026-10-01\nModel-3,Lab A,1e25,2026-03-01\n"
CSV_V2 = (
    "Model,Organization,Training compute (FLOP),Publication date\n"
    "Model-4,Lab A,5e25,2026-10-01\nModel-3,Lab A,1e25,2026-03-01\nOpen-9,Lab B,,2026-11-10\n"
)


def test_parse_csv_rows():
    rows = parse_csv_rows(CSV_V2, "Model", ["Training compute (FLOP)"])
    assert set(rows) == {"Model-4", "Model-3", "Open-9"}
    assert rows["Open-9"] == {"Model": "Open-9"}  # empty cells dropped, id column kept
    assert rows["Model-4"] == {"Model": "Model-4", "Training compute (FLOP)": "5e25"}
    two = parse_csv_rows(CSV_V1, "Model+Organization", [])
    assert "Model-4 | Lab A" in two


async def test_page_diff_csv_mode():
    snaps = MemorySnapshots()
    cfg = {"pages": [{"url": EPOCH, "mode": "csv", "csv_id_field": "Model", "label": "Epoch frontier models"}]}
    conn = make_connector(PageDiffConnector, cfg, transport=mock_transport({EPOCH: CSV_V1}), snapshots=snaps, now=NOW)
    _, items, _ = await collect(conn, "changes")
    assert items == []
    conn2 = make_connector(PageDiffConnector, cfg, transport=mock_transport({EPOCH: CSV_V2}), snapshots=snaps, now=NOW)
    _, items2, _ = await collect(conn2, "changes")
    by_kind = {i.kind: i for i in items2}
    assert set(by_kind) == {"entity_added", "entity_changed"}
    assert by_kind["entity_added"].title == "Epoch frontier models: Open-9 added"
    assert by_kind["entity_changed"].meta["changed_fields"] == ["Training compute (FLOP)"]
    assert "'3e25' -> '5e25'" in by_kind["entity_changed"].text
