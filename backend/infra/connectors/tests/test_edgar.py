from datetime import datetime, timezone

import httpx
import pytest

from infra.connectors.base import ConnectorError
from infra.connectors.sources.edgar import EdgarConnector, parse_cik
from infra.connectors.testing import collect, make_connector, mock_transport

UA = "Ather Research admin@example.com"
NOW = datetime(2026, 11, 12, 9, 0, tzinfo=timezone.utc)

SUBMISSIONS = {
    "cik": "1045810",
    "name": "NVIDIA CORP",
    "tickers": ["NVDA"],
    "sic": "3674",
    "sicDescription": "Semiconductors & Related Devices",
    "filings": {
        "recent": {
            "accessionNumber": ["0001045810-26-000201", "0001045810-26-000200", "0000950170-26-000150", "0001045810-26-000100"],
            "filingDate": ["2026-11-10", "2026-11-05", "2026-11-04", "2026-08-27"],
            "reportDate": ["2026-11-10", "2026-10-26", "", "2026-07-27"],
            "acceptanceDateTime": [
                "2026-11-10T16:05:00.000Z",
                "2026-11-05T16:30:00.000Z",
                "2026-11-04T12:00:00.000Z",
                "2026-08-27T16:20:00.000Z",
            ],
            "form": ["8-K", "10-Q", "4", "10-Q"],
            "primaryDocument": ["nvda-20261110.htm", "nvda-20261026.htm", "xslF345X05/wk-form4.xml", "nvda-20260727.htm"],
            "primaryDocDescription": ["8-K", "10-Q", "FORM 4", "10-Q"],
        }
    },
}

FULL_TEXT = {
    "hits": {
        "total": {"value": 1, "relation": "eq"},
        "hits": [
            {
                "_id": "0001234567-26-000010:s1.htm",
                "_source": {
                    "ciks": ["0001234567"],
                    "display_names": ["Frontier AI Inc (FRNT) (CIK 0001234567)"],
                    "form": "S-1",
                    "root_forms": ["S-1"],
                    "file_date": "2026-11-09",
                    "adsh": "0001234567-26-000010",
                    "file_description": "S-1",
                    "period_ending": None,
                },
            }
        ],
    }
}


def test_parse_cik():
    assert parse_cik("nvda:1045810") == (1045810, "NVDA")
    assert parse_cik("0000320193") == (320193, None)
    assert parse_cik(320193) == (320193, None)


async def test_edgar_filings_user_agent_read_normalize():
    seen_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(200, json=SUBMISSIONS)

    conn = make_connector(
        EdgarConnector,
        {"user_agent": UA, "ciks": ["NVDA:1045810"]},
        transport=mock_transport({"https://data.sec.gov/submissions/CIK0001045810.json": handler}),
        now=NOW,
    )
    _, items, cursor = await collect(conn, "filings")

    assert seen_requests and all(r.headers["user-agent"] == UA for r in seen_requests)
    # Form 4 filtered by form_types; August 10-Q is outside the 30-day first-run lookback.
    assert [i.external_id for i in items] == ["0001045810-26-000201", "0001045810-26-000200"]
    f = items[1]
    assert f.kind == "filing"
    assert f.url == "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000200/nvda-20261026.htm"
    assert f.meta["cik"] == 1045810 and f.meta["company"] == "NVIDIA CORP"
    assert f.meta["form"] == "10-Q" and f.meta["accession"] == "0001045810-26-000200"
    assert f.meta["filing_date"] == "2026-11-05" and f.meta["report_date"] == "2026-10-26"
    assert f.meta["tickers"] == ["NVDA"]
    assert f.published_at == datetime(2026, 11, 5, 16, 30, tzinfo=timezone.utc)
    assert cursor["ciks"]["1045810"]["last_filing_date"] == "2026-11-10"


async def test_edgar_filings_incremental_and_backfill():
    routes = {"https://data.sec.gov/submissions/CIK0001045810.json": SUBMISSIONS}
    cfg = {"user_agent": UA, "ciks": ["1045810"]}
    conn = make_connector(EdgarConnector, cfg, transport=mock_transport(routes), now=NOW)
    _, _, cursor = await collect(conn, "filings")

    conn = make_connector(EdgarConnector, cfg, transport=mock_transport(routes), now=NOW)
    _, items, cursor2 = await collect(conn, "filings", cursor=cursor)
    assert items == []
    assert cursor2["ciks"]["1045810"]["last_filing_date"] == "2026-11-10"

    # Backfill: `since` reaches the August 10-Q without duplicating November ones.
    conn = make_connector(EdgarConnector, cfg, transport=mock_transport(routes), now=NOW)
    _, items, _ = await collect(conn, "filings", cursor=cursor2, since=datetime(2026, 8, 1, tzinfo=timezone.utc))
    assert [i.external_id for i in items] == ["0001045810-26-000100"]


async def test_edgar_requires_user_agent():
    conn = make_connector(EdgarConnector, {"ciks": ["1045810"]}, transport=mock_transport({}), now=NOW)
    with pytest.raises(ConnectorError):
        await collect(conn, "filings")


async def test_edgar_full_text():
    reqs = []

    def handler(request: httpx.Request) -> httpx.Response:
        reqs.append(request)
        return httpx.Response(200, json=FULL_TEXT)

    cfg = {"user_agent": UA, "full_text_queries": ["large language model"], "form_types": ["S-1"]}
    conn = make_connector(EdgarConnector, cfg, transport=mock_transport({"https://efts.sec.gov/LATEST/search-index": handler}), now=NOW)
    _, items, cursor = await collect(conn, "full_text")

    params = reqs[0].url.params
    assert reqs[0].headers["user-agent"] == UA
    assert params["q"] == '"large language model"'
    assert params["dateRange"] == "custom" and params["enddt"] == "2026-11-12" and params["startdt"] == "2026-10-13"
    assert params["forms"] == "S-1"
    assert [i.external_id for i in items] == ["0001234567-26-000010"]
    f = items[0]
    assert f.url == "https://www.sec.gov/Archives/edgar/data/1234567/000123456726000010/s1.htm"
    assert f.meta["matched_query"] == "large language model" and f.meta["form"] == "S-1"
    assert cursor["queries"]["large language model"]["last_date"] == "2026-11-09"

    conn = make_connector(EdgarConnector, cfg, transport=mock_transport({"https://efts.sec.gov/LATEST/search-index": handler}), now=NOW)
    _, items, _ = await collect(conn, "full_text", cursor=cursor)
    assert items == []
    assert reqs[-1].url.params["startdt"] == "2026-11-09"


INDEX_HTML = """<table class="tableFile"><tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>
<tr><td>1</td><td>8-K</td><td><a href="x">nvda-20261110.htm</a> &nbsp;&nbsp;iXBRL</td><td>8-K</td><td>27491</td></tr>
<tr><td>2</td><td>PRESS RELEASE</td><td><a href="y">ex991.htm</a></td><td>EX-99.1</td><td>40477</td></tr>
<tr><td>3</td><td>INDENTURE</td><td><a href="z">ex41.htm</a></td><td>EX-4.1</td><td>9000</td></tr>
<tr><td>4</td><td></td><td><a href="g">chart.jpg</a></td><td>GRAPHIC</td><td>1000</td></tr>
<tr><td>5</td><td>CONSENT</td><td><a href="c">ex231.htm</a></td><td>EX-23.1</td><td>100</td></tr>
</table>"""


def test_select_exhibits_by_sec_type():
    from infra.connectors.sources.edgar import parse_filing_index, select_exhibits

    rows = parse_filing_index(INDEX_HTML)
    assert [r["document"] for r in rows][:2] == ["nvda-20261110.htm", "ex991.htm"]
    chosen = select_exhibits(rows, ["EX-99", "EX-4"], 5)
    assert [(r["document"], r["type"]) for r in chosen] == [("ex991.htm", "EX-99.1"), ("ex41.htm", "EX-4.1")]
    assert select_exhibits(rows, ["EX-99", "EX-4"], 1) == chosen[:1]


async def test_edgar_retains_exhibits_and_skips_unreadable_primary_documents():
    base = "https://www.sec.gov/Archives/edgar/data/1045810/"
    routes = {
        "https://data.sec.gov/submissions/CIK0001045810.json": SUBMISSIONS,
        base + "000104581026000201/0001045810-26-000201-index.htm": INDEX_HTML,
        base + "000104581026000201/nvda-20261110.htm": "<html><body><p>Item 8.01 Other events. See Exhibit 99.1.</p></body></html>",
        base + "000104581026000201/ex991.htm": "<html><body><p>NVIDIA prices $2.0 billion convertible notes due 2031.</p></body></html>",
        base + "000104581026000201/ex41.htm": "<html><body><p>Indenture dated November 10, 2026.</p></body></html>",
        base + "000104581026000200/0001045810-26-000200-index.htm": "<table></table>",
        base + "000104581026000200/nvda-20261026.htm": "<html><body><p>Quarterly report body.</p></body></html>",
    }
    conn = make_connector(EdgarConnector, {"user_agent": UA, "ciks": ["NVDA:1045810"], "fetch_documents": True,
                                           "fetch_exhibits": True, "max_documents_per_run": 10,
                                           "exhibit_types": ["EX-99", "EX-4"]},
                          transport=mock_transport(routes), now=NOW)
    _, items, cursor = await collect(conn, "filings")
    by_id = {i.external_id: i for i in items}
    exhibit = by_id["0001045810-26-000201:ex991.htm"]
    assert exhibit.meta["exhibit_type"] == "EX-99.1" and exhibit.meta["parent_form"] == "8-K"
    assert exhibit.meta["document_status"] == "retrieved" and "convertible notes" in exhibit.text
    assert "0001045810-26-000201:ex41.htm" in by_id
    assert by_id["0001045810-26-000200"].meta["document_status"] == "retrieved"
    # Exhibit ids never enter the accession watermark list.
    assert all(":" not in a for a in cursor["ciks"]["1045810"]["seen"])
