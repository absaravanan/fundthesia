"""HTTP API for the UI (UI_DESIGN §6): as-of replay filtering, reviewer-mode write guard, card projection,
evidence drawer context, watch create/update, theses and book pages."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("BOOTSTRAP_ON_START", "0")

NOW = datetime.now(timezone.utc)


@pytest.fixture
def client(db):
    from fastapi.testclient import TestClient

    from main import app
    from services.auth import create_user, issue_token

    create_user(db, user_id="ana", email="a@x", role="analyst", audiences=["investment", "ai_team"])
    create_user(db, user_id="rev", email="r@x", role="analyst", read_only=True)
    create_user(db, user_id="op", email="o@x", role="operator")
    issue_token(db, "ana", token="t-ana")
    issue_token(db, "rev", token="t-rev")
    issue_token(db, "op", token="t-op")
    db.commit()
    return TestClient(app)


def H(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


def _seed(db):
    from db.data_models import Evidence
    from db.insight_models import Insight, WhyFlagged
    from db.platform_models import Connection, SourceItem

    db.add(Connection(connection_id="c1", connector_type="rss", category="source", name="Lab A blog", slug="lab-a"))
    db.flush()
    db.add(SourceItem(item_id="it1", connection_id="c1", connector_type="rss", stream="posts", external_id="x1",
                      kind="news", url="https://example.com/a", title="Lab A signs deal", content_hash="h1",
                      text="Preamble. Lab A signed a 500 MW contract with IREN. Tail.",
                      published_at=NOW - timedelta(days=1), available_at=NOW - timedelta(days=1), entities=["lab:a"]))
    db.flush()
    db.add(Evidence(id="ev-00000001", kind="quote", value="Lab A signed a 500 MW contract with IREN",
                    source_item_id="it1", url="https://example.com/a", published_at=NOW - timedelta(days=1),
                    available_at=NOW - timedelta(days=1), producer="step:extract", inputs=[]))
    common = dict(story_id="st1", pack="frontier", type="compute_deal", entities=["lab:a"], evidence_ids=["ev-00000001"],
                  exposure_paths=[{"ticker": "IREN", "direction": "+", "held": True, "path": "lab:a -[+]-> IREN"}],
                  thesis_impacts=[{"thesis": "thesis:T3", "pillar": "p1", "impact": "challenges", "why": "x"}],
                  tier="critical", status="verified", features={"corroboration": 2, "contested": True},
                  order_key=[2, 0.5, 0])
    db.add(Insight(id="ins-old", claim="Lab A signs 500 MW deal with IREN", available_at=NOW - timedelta(days=1),
                   forecast={"ticker": "IREN", "direction": "up", "horizon_days": 20, "p": 0.7}, **common))
    db.add(WhyFlagged(insight_id="ins-old", materiality={"row": "m1", "rationale": "direct revenue line"},
                      routing={"investment": {"decision": "alert", "rule": "r1"}}, score_version="abc"))
    db.add(Insight(id="ins-future", claim="Future thing", available_at=NOW + timedelta(days=3),
                   **{**common, "story_id": "st2"}))
    db.commit()


def test_feed_projection_and_as_of(client, db):
    _seed(db)
    r = client.get("/api/intel/feed?audience=investment&days=7", headers=H("t-ana"))
    assert r.status_code == 200, r.text
    body = r.json()
    ids = [c["id"] for c in body["insights"]]
    assert ids == ["ins-old"]  # the future insight is invisible
    card = body["insights"][0]
    assert "CONTESTED" in card["badges"] and card["why"]["row"] == "m1"
    assert card["forecast"] is not None and "p" not in card["forecast"]  # p never on the card
    past = client.get(f"/api/intel/feed?days=7&as_of={(NOW - timedelta(days=2)).date().isoformat()}",
                      headers=H("t-ana")).json()
    assert past["insights"] == [] and any(b["kind"] == "replay" for b in past["banners"])
    assert past["nothing_material"] is not None



def test_feed_counts_critical_findings_older_than_the_window(client, db):
    """A short window must not hide older critical findings silently (backfills date findings at publication)."""
    _seed(db)
    short = client.get("/api/intel/feed?audience=investment&days=1", headers=H("t-ana")).json()
    assert short["insights"] == []
    assert short["earlier_priority"]["critical"] == 1 and short["earlier_priority"]["high"] == 0
    wide = client.get("/api/intel/feed?audience=investment&days=7", headers=H("t-ana")).json()
    assert wide["earlier_priority"] is None

def test_detail_hides_future_and_reliability_label(client, db):
    _seed(db)
    assert client.get("/api/intel/insights/ins-future", headers=H("t-ana")).status_code == 404
    d = client.get("/api/intel/insights/ins-old", headers=H("t-ana")).json()
    assert d["insight"]["forecast"]["reliability"]["calibrated"] is False
    assert d["why_flagged"]["materiality"]["row"] == "m1"


def test_evidence_drawer_context(client, db):
    _seed(db)
    e = client.get("/api/intel/evidence/ev-00000001", headers=H("t-ana")).json()
    assert e["source"]["title"] == "Lab A signs deal"
    assert e["context"]["match"] == "Lab A signed a 500 MW contract with IREN"
    assert e["lineage"]["id"] == "ev-00000001"


def test_reviewer_cannot_write(client, db):
    _seed(db)
    assert client.post("/api/intel/insights/ins-old/feedback", json={"vote": 1}, headers=H("t-rev")).status_code == 403
    assert client.post("/api/intel/watch", json={"text": "watch IREN"}, headers=H("t-rev")).status_code == 403
    assert client.post("/api/intel/insights/ins-old/feedback", json={"vote": -1, "reason": "noise", "action": "muted",
                                                                     "mute": "type:compute_deal"},
                       headers=H("t-ana")).status_code == 200
    # muted type disappears from that user's feed
    assert client.get("/api/intel/feed?days=7", headers=H("t-ana")).json()["insights"] == []


def test_watch_create_and_update(client, db):
    w = client.post("/api/intel/watch", json={"text": "Q3 delivery of 50 MW at Childress", "kind": "crux"},
                    headers=H("t-ana")).json()
    assert w["status"] == "open" and w["rule"]["keywords"]
    u = client.patch(f"/api/intel/watch/{w['id']}", json={"status": "refuted"}, headers=H("t-ana")).json()
    assert u["status"] == "refuted" and u["closed_at"]
    assert client.patch(f"/api/intel/watch/{w['id']}", json={"status": "bogus"}, headers=H("t-ana")).status_code == 422


def test_operator_routes_need_operator(client, db):
    assert client.post("/api/system/runs/nope/cancel", headers=H("t-ana")).status_code == 403
    assert client.post("/api/system/runs/nope/cancel", headers=H("t-rev")).status_code == 403


def test_search_and_ops_summary(client, db):
    _seed(db)
    s = client.get("/api/intel/search?q=IREN", headers=H("t-ana")).json()
    assert [i["id"] for i in s["insights"]] == ["ins-old"]
    o = client.get("/api/system/ops/summary", headers=H("t-ana"))
    assert o.status_code == 200 and "ok" in o.json()
