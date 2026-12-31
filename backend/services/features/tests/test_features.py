from datetime import datetime, timedelta, timezone

from services.features import fundamentals, prices
from services.features import store as fstore
from services.features.embeddings import embed, novelty

UTC = timezone.utc


def test_restated_fact_counts_only_from_its_filing_date(db):
    facts = [
        {"concept": "Revenues", "end": "2026-03-31", "val": 100.0, "unit": "USD", "form": "10-Q", "accn": "A1",
         "filed": "2026-05-01"},
        {"concept": "Revenues", "end": "2026-03-31", "val": 90.0, "unit": "USD", "form": "10-Q/A", "accn": "A2",
         "filed": "2026-08-15"},
    ]
    assert fundamentals.load_facts(db, cik="1", ticker="X", facts=facts) == 2
    f = lambda d: fundamentals.as_filed(db, cik="1", concept="Revenues", period_end="2026-03-31",  # noqa: E731
                                        as_of=datetime.fromisoformat(d).replace(tzinfo=UTC))
    assert f("2026-04-30") is None
    assert f("2026-06-01").value == 100.0
    assert f("2026-09-01").value == 90.0 and f("2026-09-01").restated == "A1"


def test_feature_reads_are_as_of_and_carry_evidence(db):
    t = datetime(2026, 6, 1, tzinfo=UTC)
    row = fstore.put(db, entity="lab:anthropic", name="arr_usd_bn", value=5.0, as_of=t, available_at=t + timedelta(days=2),
                     unit="USD bn")
    assert row.source_ev.startswith("ev-")
    assert fstore.latest(db, "lab:anthropic", "arr_usd_bn", t + timedelta(days=1)) is None
    assert fstore.latest(db, "lab:anthropic", "arr_usd_bn", t + timedelta(days=3)).value == 5.0


def test_price_panel_available_after_session_close(db):
    prices.upsert_bar(db, {"ticker": "IREN", "date": "2026-10-01", "close": 10.0}, source="stooq")
    prices.upsert_bar(db, {"ticker": "0700.HK", "date": "2026-10-01", "close": 500.0}, source="stooq")
    db.flush()
    noon = datetime(2026, 10, 1, 12, tzinfo=UTC)
    assert prices.closes(db, "IREN", noon) == []  # US close is 21:00 UTC
    assert len(prices.closes(db, "0700.HK", noon)) == 1  # HK closed at 08:00 UTC
    assert prices.day0(db, "IREN", datetime(2026, 9, 30, 23, tzinfo=UTC)).isoformat() == "2026-10-01"


def test_hash_embeddings_offline(monkeypatch):
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    a, b, c = embed(["Anthropic signs compute deal with IREN", "Anthropic signs compute deal with IREN",
                     "DeepSeek releases open weights"])
    assert novelty(a, [b]) < 0.01 and novelty(a, [c]) > 0.5
