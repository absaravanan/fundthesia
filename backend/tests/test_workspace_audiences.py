"""Custom audience IDs, filters, sources and definition references."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from db.base import SessionLocal
from db.insight_models import Insight
from db.platform_models import Connection, SourceItem
from db.types import now
from infra.workspace import workspace_scope
from services.insights.products.alert import action_block, render
from tests import test_workspace_storage as storage

world = storage.world


def test_custom_audience_filters_entities_and_generic_sources(world):
    client, wid, other = world
    base = f"/api/workspaces/{wid}/configuration"
    current = client.get(base, headers=storage.h()).json()
    settings = current["settings"]
    settings["audiences"] = [{"id": "credit", "name": "Credit committee", "presentation": "investment", "insight_types": ["research"], "lanes": {"risk": ["research"]}}]
    settings["default_audience"] = "credit"
    proposed = client.post(base + "/drafts", headers=storage.h(), json={"based_on": 1, "settings": settings})
    assert proposed.status_code == 201, proposed.text
    activated = client.post(base + f'/revisions/{proposed.json()["version"]}/activate', headers=storage.h(), json={"expected_version": 1})
    assert activated.status_code == 200, activated.text
    with workspace_scope(wid, "alice"), SessionLocal() as db:
        at = now() - timedelta(minutes=1)
        db.add(Connection(connection_id="credit-source", connector_type="rss", category="source", name="Credit filings", slug="credit", tags=[]))
        db.flush()
        db.add(SourceItem(item_id="credit-item", connection_id="credit-source", connector_type="rss", stream="posts", external_id="filing", kind="news", title="Credit filing", text="Filed research", content_hash="filing", available_at=at, fetched_at=at))
        common = dict(pack="research", available_at=at, tier="high", status="published", entities=["organization:issuer"], audience_takes={"credit": {"what_it_means": "Review covenant headroom"}})
        db.add(Insight(id="credit-research", story_id="credit-story", type="research", claim="A covenant was amended", **common))
        db.add(Insight(id="other-type", story_id="other-story", type="unconfigured", claim="Other finding", **common))
        from services.kg.register import upsert_node
        upsert_node(db, id="organization:issuer", kind="organization", name="Generic issuer", pack="research")
        db.commit()
    feed = f"/api/workspaces/{wid}/intel/feed?audience=credit&lane=risk&entity=organization:issuer"
    response = client.get(feed, headers=storage.h())
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["insights"]] == ["credit-research"]
    assert response.json()["source_updates"][0]["title"] == "Credit filing"
    assert client.get(feed + "&lab=else", headers=storage.h()).status_code == 400
    assert client.get(feed.replace("lane=risk", "lane=unknown"), headers=storage.h()).status_code == 422
    found = client.get(f"/api/workspaces/{wid}/intel/search?q=Generic", headers=storage.h()).json()
    assert found["entities"][0]["id"] == "organization:issuer"
    assert client.get(f"/api/workspaces/{other}/intel/search?q=Generic", headers=storage.h()).json()["entities"] == []


def test_unknown_filters_and_removing_another_members_chat_audience_are_rejected(world):
    client, wid, _ = world
    base = f"/api/workspaces/{wid}/configuration"
    body = client.get(base, headers=storage.h()).json()["settings"]
    body["audiences"][0]["insight_types"] = ["missing"]
    assert client.post(base + "/drafts", headers=storage.h(), json={"based_on": 1, "settings": body}).status_code == 422
    chat = client.post(f"/api/workspaces/{wid}/conversations", headers=storage.h("bob"), json={"audience": "general"})
    assert chat.status_code == 201, chat.text
    body["audiences"] = [{"id": "credit", "name": "Credit"}]
    body["default_audience"] = "credit"
    rejected = client.post(base + "/drafts", headers=storage.h(), json={"based_on": 1, "settings": body})
    assert rejected.status_code == 422 and chat.json()["id"] not in rejected.text


@pytest.mark.parametrize("presentation", ["generic", "technical", "investment"])
def test_rendering_uses_presentation_and_selected_take(presentation):
    ins = SimpleNamespace(claim="Verified finding", tier="high", evidence_ids=[], exposure_paths=[], thesis_impacts=[], falsifier=None,
                          audience_takes={"committee": {"what_it_means": "Selected implication", "adopt": "trial", "how_to_try": "Run a measured pilot", "questions": ["Review the covenant?"]}},
                          technical_detail=None, confidence=.9, data_limitations=[], coverage_gaps=[])
    _, body = render(ins, "committee", {}, presentation=presentation)
    assert ("**Verdict.** trial" in body) == (presentation == "technical")
    if presentation != "technical":
        assert "Selected implication" in body
    if presentation == "investment":
        assert action_block(ins, "committee", presentation=presentation)["questions"] == ["Review the covenant?"]
