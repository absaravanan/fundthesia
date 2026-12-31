"""Real connector → generic workflow → private/reviewed/shared publication."""
from copy import deepcopy
from datetime import timedelta
from email.utils import format_datetime

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select

from db.base import SessionLocal
from db.insight_models import Insight
from db.platform_models import Connection, ConnectionStream, SourceItem
from db.publication_models import InsightDraft, InsightPublisher
from db.types import now
from db.workspace_models import Workspace
from infra.connectors import runtime
from infra.workspace import workspace_scope
from services.auth.service import SERVICE_USER_ID, workspace_service
from services.workflow.clock import Clock
from services.workflow.engine import run_preset
from services.workspaces import activate, active_config, propose
from tests import test_workspace_storage as storage

world = storage.world
CLAIM = "The fund reports that its private credit portfolio contains twelve loans."


async def ingest(wid, monkeypatch, *, sync=True):
    published = format_datetime(now() - timedelta(minutes=5))
    feed = f'''<rss version="2.0"><channel><title>Fund disclosures</title><item><guid>loan-update</guid>
    <title>Credit portfolio update</title><link>https://fund.example/update</link>
    <description>{CLAIM}</description><pubDate>{published}</pubDate></item></channel></rss>'''
    monkeypatch.setattr(runtime, "HTTP_TRANSPORT_OVERRIDE", httpx.MockTransport(lambda req: httpx.Response(200, text=feed)))
    with workspace_scope(wid, "alice"), SessionLocal() as db:
        db.add(Connection(connection_id=f"feed-{wid}", connector_type="rss", category="source", name="Fund disclosures",
                          slug="disclosures", config={"feeds": ["https://fund.example/feed"]}))
        db.flush()
        db.add(ConnectionStream(connection_id=f"feed-{wid}", stream="entries", enabled=True))
        db.commit()
    if not sync:
        return
    with workspace_scope(wid, "alice"):
        result = await runtime.sync_connection(f"feed-{wid}")
        assert result["status"] == "succeeded", result
    with workspace_scope(wid, "alice"), SessionLocal() as db:
        item = db.scalar(select(SourceItem))
        assert item.text == CLAIM and item.kind == "post"


def configure(wid, *, scheduled=False, review=False):
    with workspace_scope(wid, "alice"), SessionLocal() as db:
        workspace = db.get(Workspace, wid)
        body = deepcopy(active_config(db, workspace).body)
        body["publication"].update(scheduled_publication=scheduled, review_required=review)
        revision = propose(db, workspace=workspace, body=body, based_on=workspace.active_revision, actor="alice")
        activate(db, workspace=workspace, revision=revision.version, expected_version=workspace.active_revision, actor="alice")
        db.commit()


async def monitor():
    return await run_preset("research", "monitor", clock=Clock.live(), params={"skip_sync": True},
                            trigger="agent", triggered_by="user:alice", checkpointer=InMemorySaver())


async def test_first_live_monitor_collects_fresh_sources_before_its_frozen_analysis_cutoff(world, monkeypatch):
    client, a, _ = world
    await ingest(a, monkeypatch, sync=False)
    configure(a, scheduled=True)
    with workspace_service(a):
        result = await run_preset("research", "monitor", trigger="schedule", checkpointer=InMemorySaver())
        assert result["status"] == "succeeded", result.get("error")
        with SessionLocal() as db:
            item = db.scalar(select(SourceItem))
            assert item.available_at <= Clock.from_dict(result["clock"]).as_of
            assert db.scalar(select(Insight)).claim == CLAIM
    reports = client.get(f"/api/workspaces/{a}/intel/reports", headers=storage.h("bob")).json()
    assert len(reports) == 1 and reports[0]["status"] == "published"


async def test_human_monitoring_keeps_verified_candidates_private_until_selected_publication(world, monkeypatch):
    client, a, b = world
    await ingest(a, monkeypatch)
    configure(a, scheduled=True)
    with workspace_scope(a, "alice"):
        result = await monitor()
        assert result["status"] == "succeeded", result
        with SessionLocal() as db:
            draft = db.scalar(select(InsightDraft))
            assert draft.status == "draft" and draft.verification["ok"] and draft.claim == CLAIM
            assert list(db.scalars(select(Insight))) == []
            draft_id, version = draft.id, draft.version
    reports = client.get(f"/api/workspaces/{a}/intel/reports", headers=storage.h()).json()
    assert len(reports) == 1 and reports[0]["status"] == "draft"
    detail = client.get(f'/api/workspaces/{a}/intel/reports/{reports[0]["id"]}', headers=storage.h())
    assert detail.status_code == 200 and detail.json()["visibility"] == "private"
    assert detail.json()["sections"]["findings"][0]["claim"] == CLAIM
    assert client.get(f"/api/workspaces/{a}/intel/reports", headers=storage.h("bob")).json() == []
    assert client.get(f"/api/workspaces/{a}/intel/drafts", headers=storage.h("bob")).json() == []
    response = client.post(f"/api/workspaces/{a}/intel/drafts/{draft_id}/publish", headers=storage.h(), json={
        "expected_version": version, "request_id": "selected-monitor", "confirm_workspace_publication": True, "share_selected_evidence": True})
    assert response.status_code == 200, response.text
    iid = response.json()["insight_id"]
    assert client.get(f"/api/workspaces/{a}/intel/insights/{iid}", headers=storage.h("bob")).status_code == 200
    assert client.get(f"/api/workspaces/{b}/intel/insights/{iid}", headers=storage.h()).status_code == 404


@pytest.mark.parametrize("scheduled,review,expected", [(False, False, "submitted"), (True, False, "published"), (True, True, "submitted")])
async def test_workspace_monitoring_follows_publication_policy_and_dedupes(world, monkeypatch, scheduled, review, expected):
    client, a, _ = world
    await ingest(a, monkeypatch)
    configure(a, scheduled=scheduled, review=review)
    with workspace_service(a):
        result = await run_preset("research", "monitor", params={"skip_sync": True}, trigger="schedule", checkpointer=InMemorySaver())
        assert result["status"] == "succeeded", result
        with SessionLocal() as db:
            draft = db.scalar(select(InsightDraft))
            assert draft.owner_id == SERVICE_USER_ID and draft.status == expected
            draft_id, version = draft.id, draft.version
            private_quote_id = draft.evidence_ids[0]
            insights = list(db.scalars(select(Insight)))
            assert len(insights) == (1 if expected == "published" else 0)
        again = await run_preset("research", "monitor", params={"skip_sync": True}, trigger="schedule", checkpointer=InMemorySaver())
        assert again["status"] == "succeeded", again
        with SessionLocal() as db:
            assert len(list(db.scalars(select(InsightDraft)))) == 1
    reports = client.get(f"/api/workspaces/{a}/intel/reports", headers=storage.h("bob")).json()
    if expected == "published":
        assert len(reports) == 1 and reports[0]["status"] == "published"
        report = client.get(f'/api/workspaces/{a}/intel/reports/{reports[0]["id"]}', headers=storage.h("bob"))
        assert report.status_code == 200 and report.json()["sections"]["findings"][0]["claim"] == CLAIM
        assert draft_id not in report.text and private_quote_id not in report.text
        shared_run = client.get(f'/api/workspaces/{a}/system/runs/{result["id"]}', headers=storage.h("bob"))
        assert shared_run.status_code == 200 and draft_id not in shared_run.text and private_quote_id not in shared_run.text
    else:
        assert reports == []
    if expected == "submitted":
        reviews = client.get(f"/api/workspaces/{a}/intel/drafts?review=true", headers=storage.h("bob"))
        assert reviews.status_code == 200 and reviews.json()[0]["id"] == draft_id
        response = client.post(f"/api/workspaces/{a}/intel/drafts/{draft_id}/publish", headers=storage.h("bob"), json={
            "expected_version": version, "request_id": "reviewed-monitor", "confirm_workspace_publication": True, "share_selected_evidence": True})
        assert response.status_code == 200, response.text
    with workspace_scope(a, "alice"), SessionLocal() as db:
        insight = db.scalar(select(Insight))
        publisher = db.get(InsightPublisher, insight.id)
        assert publisher.origin_type == "automation"
        assert publisher.reviewed_by == ("bob" if expected == "submitted" else None)
