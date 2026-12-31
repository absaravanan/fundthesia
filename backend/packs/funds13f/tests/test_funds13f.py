"""M10 peer-fund pack: 13F ingestion through the EDGAR connector (offline XML fixture), storage by FILING date,
operators, the quarterly review with the BIT position-change proxy — built as config + operators."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
import yaml
from langgraph.checkpoint.memory import InMemorySaver

import settings
from infra.connectors.sources.edgar import EdgarConnector, parse_infotable
from infra.connectors.testing import collect, make_connector, mock_transport
from packs.funds13f import holdings as h

UTC = timezone.utc
UA = "Frontier Intel Research admin@example.com"
NOW = datetime(2026, 11, 14, 9, tzinfo=UTC)
NS = "http://www.sec.gov/edgar/document/thirteenf/informationtable"


def infotable(rows: list[tuple[str, str, int, int]]) -> bytes:
    body = "".join(f"<infoTable><nameOfIssuer>{n}</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>{c}</cusip>"
                   f"<value>{v}</value><shrsOrPrnAmt><sshPrnamt>{s}</sshPrnamt><sshPrnamtType>SH</sshPrnamtType>"
                   f"</shrsOrPrnAmt><investmentDiscretion>SOLE</investmentDiscretion></infoTable>"
                   for n, c, v, s in rows)
    return f'<?xml version="1.0"?><informationTable xmlns="{NS}">{body}</informationTable>'.encode()


Q2 = infotable([("NVIDIA CORP", "67066G104", 1000, 10), ("IREN LTD", "46271Q104", 500, 50)])
Q3 = infotable([("NVIDIA CORP", "67066G104", 1500, 15), ("IREN LTD", "46271Q104", 500, 50),
                ("MICROSOFT CORP", "594918104", 900, 3)])

SUBMISSIONS = {"cik": "2053305", "name": "BIT Capital GmbH", "filings": {"recent": {
    "accessionNumber": ["0002053305-26-000003", "0002053305-26-000002", "0002053305-26-000001"],
    "filingDate": ["2026-11-10", "2026-08-12", "2026-08-01"],
    "reportDate": ["2026-09-30", "2026-06-30", ""],
    "acceptanceDateTime": ["2026-11-10T15:00:00.000Z", "2026-08-12T15:00:00.000Z", "2026-08-01T15:00:00.000Z"],
    "form": ["13F-HR", "13F-HR", "SC 13G"],
    "primaryDocument": ["primary_doc.xml", "primary_doc.xml", "x.htm"]}}}


def _routes():
    base = "https://www.sec.gov/Archives/edgar/data/2053305"
    return {"https://data.sec.gov/submissions/CIK0002053305.json": SUBMISSIONS,
            f"{base}/000205330526000003/index.json": {"directory": {"item": [{"name": "primary_doc.xml"},
                                                                               {"name": "infotable_q3.xml"}]}},
            f"{base}/000205330526000002/index.json": {"directory": {"item": [{"name": "primary_doc.xml"},
                                                                               {"name": "form13fInfoTable.xml"}]}},
            f"{base}/000205330526000003/infotable_q3.xml": Q3,
            f"{base}/000205330526000002/form13fInfoTable.xml": Q2}


def test_parse_infotable_fixture():
    rows = parse_infotable(Q3)
    assert [r["cusip"] for r in rows] == ["67066G104", "46271Q104", "594918104"]
    assert rows[0] == {"issuer": "NVIDIA CORP", "cusip": "67066G104", "title_of_class": "COM", "value_usd": 1500.0,
                       "shares": 15.0, "share_type": "SH", "put_call": None, "discretion": "SOLE"}
    assert h.parse_infotable(Q3)[2]["issuer"] == "MICROSOFT CORP"  # pack parser agrees


async def test_edgar_thirteenf_stream_reads_infotables_by_filing_date():
    conn = make_connector(EdgarConnector, {"user_agent": UA, "thirteenf_ciks": ["2053305"]},
                          transport=mock_transport(_routes()), now=NOW)
    _, items, cursor = await collect(conn, "thirteenf", since=datetime(2026, 7, 1, tzinfo=UTC))
    assert [i.external_id for i in items] == ["0002053305-26-000003", "0002053305-26-000002"]  # SC 13G filtered
    q3 = items[0]
    assert q3.kind == "holding_13f" and q3.meta["filed_at"] == "2026-11-10" and q3.meta["available_at"] == "2026-11-10"
    assert q3.meta["period"] == "2026-09-30" and len(q3.meta["holdings"]) == 3
    assert cursor["ciks"]["2053305"]["last_filing_date"] == "2026-11-10"
    conn = make_connector(EdgarConnector, {"user_agent": UA, "thirteenf_ciks": ["2053305"]},
                          transport=mock_transport(_routes()), now=NOW)
    _, again, _ = await collect(conn, "thirteenf", cursor=cursor)
    assert again == []


def test_peer_filers_are_declared_with_ciks():
    rows = yaml.safe_load((settings.PACKS_DIR / "funds13f" / "entities" / "filers.yaml").read_text())
    ciks = {r["cik"] for r in rows}
    assert "2053305" in ciks and len(ciks) >= 5 and all(c.isdigit() for c in ciks)
    assert sum(1 for r in rows if r.get("own")) == 1


@pytest.fixture
def world(db, monkeypatch):
    from packs.frontier.tests import fixtures as fx
    from services.config.import_export import import_pack
    from services.kg.seed import load_register
    from tests.helpers import seed_profiles

    monkeypatch.setenv("EMBED_BACKEND", "hash")
    seed_profiles(db)
    import_pack(db, settings.PACKS_DIR / "frontier")
    import_pack(db, settings.PACKS_DIR / "funds13f")
    load_register(db, "frontier", recorded_at=fx.AS_OF.replace(month=1))
    db.commit()
    return db


def _seed_items(db):
    from db.platform_models import Connection, SourceItem

    db.add(Connection(connection_id="c13f", connector_type="edgar", category="source", name="13f", slug="c13f",
                      config={}, secrets={}))
    db.flush()
    for acc, filed, period, xml in (("A2", "2026-08-12", "2026-06-30", Q2), ("A3", "2026-11-10", "2026-09-30", Q3)):
        db.add(SourceItem(item_id=f"it-{acc}", connection_id="c13f", connector_type="edgar", stream="thirteenf",
                          external_id=acc, kind="holding_13f", content_hash=acc,
                          available_at=datetime.fromisoformat(filed).replace(tzinfo=UTC),
                          meta={"filer_cik": "2053305", "accession": acc, "filed_at": filed, "period": period,
                                "holdings": parse_infotable(xml)}))
    db.commit()


def test_ingest_stores_holdings_by_filing_date_idempotently(world):
    from packs.funds13f.models import Holding13F
    from packs.funds13f.steps import ingest_items

    _seed_items(world)
    out = ingest_items(world, datetime(2026, 9, 1, tzinfo=UTC))  # Q3 not filed yet → invisible
    assert out == {"items": 1, "new_filings": 1, "rows": 2}
    out = ingest_items(world, NOW)
    assert out["new_filings"] == 1 and out["rows"] == 3
    assert ingest_items(world, NOW)["rows"] == 0
    assert world.query(Holding13F).count() == 5
    assert h.holdings_as_of(world, "2053305", datetime(2026, 11, 1, tzinfo=UTC))[0]["period"] == "2026-06-30"


async def test_quarterly_review_wires_the_position_change_proxy(world):
    from db.insight_models import Insight
    from services.workflow import engine
    from services.workflow.clock import Clock

    _seed_items(world)
    world.add(Insight(id="ins1", story_id="s1", type="compute_deal", claim="Microsoft capex", tier="high",
                      status="published", exposure_paths=[{"ticker": "MSFT"}],
                      available_at=datetime(2026, 8, 20, tzinfo=UTC)))
    world.add(Insight(id="ins2", story_id="s2", type="release", claim="old", tier="high", status="published",
                      exposure_paths=[{"ticker": "NVDA"}], available_at=datetime(2026, 5, 1, tzinfo=UTC)))
    world.commit()
    run = await engine.run_preset("funds13f", "funds13f.quarterly_review", clock=Clock.replay(NOW, 120),
                                  checkpointer=InMemorySaver())
    assert run["status"] == "succeeded", run["error"]
    from packs.funds13f.models import Holding13F

    world.expire_all()
    assert world.query(Holding13F).count() == 5  # the ingest step stored both filings
    rev = run["output"]["review"]
    kinds = {d["ticker"]: d["kind"] for d in rev["filers"]["2053305"]["deltas"]}
    assert kinds == {"MSFT": "new", "NVDA": "add"}
    proxy = rev["position_change_proxy"]
    assert proxy["own_cik"] == "2053305" and proxy["window"] == ["2026-06-30", "2026-09-30"]
    assert proxy["moved"] == ["MSFT", "NVDA"] and proxy["flagged_before"] == ["MSFT"] and proxy["recall"] == 0.5
    for cik in ("1697748", "1135730"):
        assert rev["filers"][cik] == {"coverage_gap": "no 13F visible as of the clock"}


def test_operators_overlap_and_crowding():
    a = [{"ticker": "NVDA", "cusip": "1", "value_usd": 3.0, "issuer": "N"},
         {"ticker": "IREN", "cusip": "2", "value_usd": 1.0, "issuer": "I"}]
    b = [{"ticker": "NVDA", "cusip": "1", "value_usd": 1.0, "issuer": "N"}]
    assert h.overlap(a, {"IREN"}) == {"shared": ["IREN"], "share_of_peer_value": 0.25, "n_peer": 2}
    assert h.crowding({"f1": a, "f2": b})[0] == {"ticker": "NVDA", "holders": 2, "mean_weight": 0.875}
