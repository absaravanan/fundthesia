"""Delayed delivery contains only shared content and rechecks authorization."""
import json

import pytest
from sqlalchemy import select

from db.base import SessionLocal
from db.workflow_models import DeliveryIntent
from infra.workspace import workspace_scope
from services import delivery
from services.auth.service import workspace_service
from services.delivery.outbox import dispatch, enqueue
from tests import test_workspace_storage as storage
from tests.test_publication import create_verified, route

world = storage.world


def publish(world):
    client, a, _ = world
    draft, _ = create_verified(world)
    response = client.post(route(a, f'/{draft["id"]}/publish'), headers=storage.h(), json={
        "expected_version": draft["version"], "request_id": "delivery-publication", "confirm_workspace_publication": True, "share_selected_evidence": True})
    assert response.status_code == 200, response.text
    return response.json()["insight_id"]


def queue(a, iid):
    with workspace_scope(a, "alice"), SessionLocal() as db:
        key = enqueue(db, namespace=f"live:{a}", insight_id=iid, revision=1, audience="general", channel="slack",
                      title="Private discussion title", body="private chat prose", data={"private_thread": "secret"})
        db.commit()
        row = db.scalar(select(DeliveryIntent).where(DeliveryIntent.key == key))
        assert "private" not in json.dumps(row.payload).lower()
        assert row.execution["user_id"] == "alice"
    return key


def test_delivery_uses_only_shared_artifact_and_stays_in_its_workspace(world, monkeypatch):
    _, a, b = world
    iid = publish(world)
    queue(a, iid)
    sent = []
    monkeypatch.setattr(delivery, "apprise_send", lambda *args, **kwargs: sent.append((args, kwargs)) or True)
    with workspace_service(b):
        assert dispatch()["sent"] == 0
    with workspace_service(a):
        assert dispatch()["sent"] == 1
        assert dispatch()["sent"] == 0
    assert len(sent) == 1 and "private chat prose" not in str(sent)


@pytest.mark.parametrize("change", ["revoke", "retract"])
def test_delivery_cancels_when_actor_or_published_revision_is_no_longer_valid(world, monkeypatch, change):
    client, a, _ = world
    iid = publish(world)
    queue(a, iid)
    if change == "revoke":
        result = client.delete(f"/api/workspaces/{a}/members/alice", headers=storage.h("bob"))
    else:
        result = client.post(f"/api/workspaces/{a}/intel/insights/{iid}/retract", headers=storage.h(), json={
            "expected_revision": 1, "reason": "This shared finding was withdrawn after review"})
    assert result.status_code == 200, result.text
    sent = []
    monkeypatch.setattr(delivery, "apprise_send", lambda *args, **kwargs: sent.append(args) or True)
    with workspace_service(a):
        assert dispatch()["cancelled"] == 1
    assert sent == []


def test_delivery_destinations_are_encrypted_write_only_and_never_inherit_another_funds_defaults(world, monkeypatch):
    from db.auth_models import Audience
    client, a, b = world
    monkeypatch.setenv("APPRISE_URLS", "slack://other-fund-secret")
    monkeypatch.setenv("WEBHOOK_URL", "https://other-fund.test/hook")
    monkeypatch.setenv("WEBHOOK_SECRET", "other-fund-secret")
    endpoint = f"/api/workspaces/{a}/catalog/delivery/general"
    response = client.put(endpoint, headers=storage.h(), json={"expected_revision": 1, "slack": ["slack://workspace-secret"],
        "webhook_url": "https://workspace.test/hook", "webhook_secret": "workspace-signing-secret"})
    assert response.status_code == 200 and "workspace-secret" not in response.text, response.text
    assert "workspace-signing-secret" not in client.get(endpoint, headers=storage.h()).text
    with workspace_scope(a, "alice"), SessionLocal() as db:
        row = db.get(Audience, "general")
        assert "workspace-secret" not in json.dumps(row.delivery)
        assert delivery._urls("general", "slack") == ["slack://workspace-secret"]
    with workspace_scope(b, "alice"):
        assert delivery._urls("general", "slack") == []
        assert not delivery.webhook_send("general", {"shared": "finding"})
    assert client.put(endpoint, headers=storage.h(), json={"expected_revision": 99, "slack": []}).status_code == 409
    # Clearing must remove the configuration, not encrypt empty values that
    # make the settings screen continue to claim destinations are configured.
    response = client.put(endpoint, headers=storage.h(), json={"expected_revision": 1, "email": [], "slack": [],
        "webhook_url": "", "webhook_secret": ""})
    assert response.status_code == 200 and response.json()["configured"] == []
    assert client.get(endpoint, headers=storage.h()).json()["configured"] == []
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert db.get(Audience, "general").delivery == {}
        assert delivery._urls("general", "slack") == []
