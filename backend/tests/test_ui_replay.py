# ruff: noqa: F811
"""Historical UI detail and portable report contracts."""
from datetime import datetime, timedelta, timezone

from tests.test_ather_port import client, h  # noqa: F401


def test_insight_replay_excludes_future_revision_sources_markers_debate_and_settlements(client, db):
    from db.insight_models import Debate, DecisionLog, FollowUp, Insight, StoryItem, StoryTimeline
    from db.platform_models import Connection, SourceItem
    from db.workflow_models import WorkflowRun
    at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    before, after = at - timedelta(days=1), at + timedelta(days=1)
    db.add(Connection(connection_id="replay-source", connector_type="rss", category="source", name="Replay source", slug="replay-source"))
    db.flush()
    db.add(Insight(id="replay-original", story_id="replay-story", type="compute_deal", claim="Original known claim", status="verified", available_at=before, created_at=before,
                   forecast={"ticker": "AAA", "direction": "up", "p": .7}))
    db.add(Insight(id="replay-revision", story_id="replay-story", type="compute_deal", claim="Later correction", status="verified", revision=2, available_at=after, created_at=after))
    for key, available, fetched, added in [("known", before, before, before), ("future", after, after, after), ("late-fetch", before, after, before), ("late-join", before, before, after)]:
        db.add(SourceItem(item_id=key, connection_id="replay-source", connector_type="rss", stream="posts", external_id=key, content_hash=key, title=key, kind="news", available_at=available, fetched_at=fetched))
        db.add(StoryItem(story_id="replay-story", item_id=key, added_at=added))
    for key, when in [("known-run", before), ("future-run", after)]:
        db.add(WorkflowRun(id=key, preset="frontier.events", fingerprint=key, trigger="replay", created_at=when))
        db.add(StoryTimeline(story_id="replay-story", run_id=key, marker="rising", at=when))
    db.add(Debate(id="future-debate", insight_id="replay-original", trigger="test", shadow=False, created_at=after))
    for key, created in [("known-watch", before), ("future-watch", after)]:
        db.add(FollowUp(id=key, insight_id="replay-original", kind="catalyst", text=key, status="confirmed", created_at=created, due_at=after, closed_at=after))
    for seq, settled in [(1, before), (2, after)]:
        db.add(DecisionLog(seq=seq, id=f"replay-decision-{seq}", insight_id="replay-original", insight_type="compute_deal", t0=before, frozen_at=before, settled_at=settled, outcome={"hit": True}, prev_hash="", row_hash=f"hash-{seq}"))
    db.commit()
    query = "?as_of=2026-11-01T00:00:00Z"
    response = client.get("/api/intel/insights/replay-original" + query, headers=h())
    assert response.status_code == 200, response.text
    data = response.json()
    assert [r["id"] for r in data["revisions"]] == ["replay-original"]
    assert data["timeline"]["sources"] == 1
    assert [i["item_id"] for i in data["timeline"]["items"]] == ["known"]
    assert [m["run"] for m in data["timeline"]["markers"]] == ["known-run"]
    assert data["debate"] is None
    assert data["insight"]["forecast"]["reliability"]["settled"] == 1
    # Backdating created_at does not establish historical mutable state. This
    # legacy-style row has no snapshot from before the cutoff; withhold its
    # current fields rather than invent an earlier open state from closed_at.
    assert data["followups"] == []
    assert data["watch_history_unavailable"] == 1
    rail = client.get("/api/intel/rail" + query, headers=h()).json()
    assert rail["watching"] == []
    assert rail["catalysts"] == []
    assert rail["watch_history_unavailable"] == 1
    assert client.get("/api/intel/insights/replay-revision" + query, headers=h()).status_code == 404


def test_report_download_preserves_status_checks_and_readable_abstention(client, db):
    from db.insight_models import Product
    db.add(Product(id="export-report", namespace="live", kind="note", key="export", title="Export report", status="blocked", audience="investment", body="[abstained: cache_miss] LLM_MODE=cache_only and no cached response", lint={"problems": ["missing section: Top call"]}))
    db.commit()
    reader = client.get("/api/intel/reports/export-report", headers=h()).json()
    exported = client.get("/api/intel/reports/export-report/markdown", headers=h())
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/plain")
    assert "Status: blocked" in exported.text
    assert "Research checks did not pass" in exported.text
    assert "missing section: Top call" in exported.text
    assert reader["body"] in exported.text
    assert "no cached model response" in reader["body"]
    assert "LLM_MODE=" not in exported.text
    assert client.get("/api/intel/reports?since=invalid", headers=h()).status_code == 422
    assert client.get("/api/intel/reports/export-report/markdown?as_of=2020-01-01", headers=h()).status_code == 404


def test_insight_replay_withholds_undated_evidence_and_undated_insights(client, db):
    from db.data_models import Evidence
    from db.insight_models import Insight
    at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    for ident, available in [("known-evidence", at-timedelta(days=1)), ("future-evidence", at+timedelta(days=1)), ("undated-evidence", None)]:
        db.add(Evidence(id=ident, kind="quote", value=ident, producer="step:replay-audit", available_at=available))
    db.add(Insight(id="dated-insight", story_id="dated-story", type="research", claim="Dated claim", status="verified",
                   available_at=at-timedelta(days=1), evidence_ids=["known-evidence", "future-evidence", "undated-evidence"],
                   citations=[{"text": "Dated citation", "ev": ["known-evidence", "future-evidence"]}]))
    db.add(Insight(id="undated-insight", story_id="undated-story", type="research", claim="Undated claim", status="verified"))
    db.commit()
    query = "?as_of=2026-11-01T00:00:00Z"
    response = client.get("/api/intel/insights/dated-insight"+query, headers=h())
    assert response.status_code == 200, response.text
    assert [e["id"] for e in response.json()["evidence"]] == ["known-evidence"]
    assert response.json()["insight"]["evidence_ids"] == ["known-evidence"]
    assert response.json()["insight"]["citations"][0]["ev"] == ["known-evidence"]
    assert response.json()["replay_evidence_withheld"] == 2
    assert client.get("/api/intel/insights/undated-insight"+query, headers=h()).status_code == 404
    assert client.get("/api/intel/evidence/undated-evidence"+query, headers=h()).status_code == 404
    assert client.get("/api/intel/insights/undated-insight", headers=h()).status_code == 200
