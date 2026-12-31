"""Configured entity CRUD, shared metadata, temporal reads and independent workspace IDs."""
from copy import deepcopy
from datetime import timedelta

from sqlalchemy import select

from db.base import SessionLocal
from db.kg_models import Claim, Node
from db.types import now
from db.workspace_models import Workspace
from infra.workspace import workspace_scope
from services.workspaces import activate, active_config, propose
from services.workspaces import entities as service
from tests import test_workspace_storage as storage

world = storage.world


def test_catalog_entity_types_and_seeded_legacy_identifiers_use_the_same_generic_editor(world):
    from db.kg_models import Node
    from services.config import store
    from services.kg.seed import load_entity
    client, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        store.propose(db, pack="research", kind="entity_type", key="miner", status="active",
                      body={"name": "miner", "kg_node": "issuer", "fields": {"region": "string", "capacity": "number"}})
        store.propose(db, pack="research", kind="entity", key="legacy", status="active",
                      body={"id": "legacy:mine", "type": "miner", "name": "Legacy mining issuer", "tier": 2, "region": "EU"})
        load_entity(db, {"id": "legacy:mine", "type": "miner", "name": "Legacy mining issuer", "tier": 2, "region": "EU"}, pack="research")
        assert db.get(Node, "legacy:mine").kind == "issuer"
        db.commit()
    endpoint = f"/api/workspaces/{a}/intel/entities"
    listing = client.get(endpoint, headers=storage.h())
    assert listing.status_code == 200, listing.text
    row = next(item for item in listing.json()["entities"] if item["id"] == "legacy:mine")
    assert row["kind"] == "miner" and row["fields"] == {"region": "EU"}
    payload = {"configuration_revision": 1, "expected_revision": row["revision"], "name": row["name"],
               "kind": "miner", "status": "watch", "fields": {"region": "EU", "capacity": 12}}
    saved = client.put(endpoint + "/legacy:mine", headers=storage.h(), json=payload)
    assert saved.status_code == 200 and saved.json()["entity"]["fields"]["capacity"] == 12, saved.text
    with workspace_scope(a, "alice"), SessionLocal() as db:
        store.propose(db, pack="research", kind="entity_type", key="miner", status="active",
                      body={"name": "miner", "kg_node": "issuer", "fields": {"region": "string", "capacity": "number", "commodity": "string"}})
        db.commit()
    assert client.put(endpoint + "/legacy:mine", headers=storage.h(), json={**payload, "expected_revision": saved.json()["entity"]["revision"]}).status_code == 409


def setup_type(wid):
    with workspace_scope(wid, "alice"), SessionLocal() as db:
        workspace = db.get(Workspace, wid)
        body = deepcopy(active_config(db, workspace).body)
        body["entity_types"] = [{"id": "credit_facility", "name": "Credit facility", "plural": "Credit facilities", "fields": {
            "outstanding_usd": {"type": "number", "minimum": 0, "title": "Outstanding USD", "required": True},
            "rating": {"type": "string", "enum": ["A", "B"], "title": "Rating"},
            "secured": {"type": "boolean", "title": "Secured"}}}]
        revision = propose(db, workspace=workspace, body=body, based_on=workspace.active_revision, actor="alice")
        activate(db, workspace=workspace, revision=revision.version, expected_version=workspace.active_revision, actor="alice")
        db.commit()
        return revision.version


def content(version, **changes):
    return {"id": "credit_facility:acme", "kind": "credit_facility", "name": "Acme facility", "status": "watch",
            "fields": {"outstanding_usd": 100, "rating": "A", "secured": False}, "configuration_revision": version, **changes}


def path(wid, entity_id=None):
    return f"/api/workspaces/{wid}/intel/entities" + (f"/{entity_id}" if entity_id else "")


def test_entities_are_shared_typed_and_workspace_ids_are_independent(world):
    client, a, b = world
    version = setup_type(a)
    body = content(version)
    created = client.post(path(a), headers=storage.h(), json=body)
    assert created.status_code == 201, created.text
    entity = created.json()["entity"]
    assert entity["kind"] == "credit_facility" and entity["fields"]["secured"] is False
    assert client.post(path(a), headers=storage.h(), json=body).json()["entity"]["revision"] == entity["revision"]
    assert client.get(path(a, entity["id"]), headers=storage.h("bob")).json()["entity"] == entity
    assert client.get(path(b, entity["id"]), headers=storage.h()).status_code == 404
    listed = client.get(path(a), headers=storage.h("bob")).json()
    assert listed["entity_types"][0]["plural"] == "Credit facilities"
    assert [row["id"] for row in listed["entities"]] == [entity["id"]]
    other = content(setup_type(b), name="Other workspace facility")
    assert client.post(path(b), headers=storage.h(), json=other).status_code == 201
    assert client.get(path(a, entity["id"]), headers=storage.h()).json()["entity"]["name"] == "Acme facility"
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert len(list(db.scalars(select(Claim).where(Claim.prop == service.SNAPSHOT_PROP)))) == 1


def test_entity_validation_role_grants_and_stale_edits(world):
    client, a, _ = world
    version = setup_type(a)
    for changes in ({"fields": {}}, {"fields": {"outstanding_usd": -1}}, {"fields": {"outstanding_usd": 3, "unknown": 4}}, {"kind": "unconfigured"}):
        assert client.post(path(a), headers=storage.h(), json=content(version, **changes)).status_code == 422
    entity = client.post(path(a), headers=storage.h(), json=content(version)).json()["entity"]
    changes = content(version, name="Updated facility", fields={"outstanding_usd": 150})
    changes.pop("id")
    changes["expected_revision"] = entity["revision"]
    updated = client.put(path(a, entity["id"]), headers=storage.h(), json=changes)
    assert updated.status_code == 200, updated.text
    assert client.put(path(a, entity["id"]), headers=storage.h("bob"), json=changes).status_code == 409
    changes["expected_revision"] = updated.json()["entity"]["revision"]
    assert client.put(path(a, entity["id"]), params={"as_of": "2026-01-01"}, headers=storage.h(), json=changes).status_code == 409
    assert client.put(f"/api/workspaces/{a}/members/bob", headers=storage.h(), json={"user_id": "bob", "role": "analyst"}).status_code == 200
    assert client.put(path(a, entity["id"]), headers=storage.h("bob"), json=changes).status_code == 403
    assert client.post(path(a), headers=storage.h("bob"), json=content(version, id="credit_facility:other")).status_code == 403


def test_entity_history_and_agent_cards_use_the_same_field_snapshot(world, monkeypatch):
    from services.agents_v2.tools.base import ToolContext
    from services.agents_v2.tools.kg import EntityReq, kg_entity
    from services.auth.service import execution_principal
    from services.workflow.clock import Clock
    client, a, _ = world
    version = setup_type(a)
    t1 = now() - timedelta(hours=1)
    t2 = t1 + timedelta(minutes=5)
    monkeypatch.setattr(service, "now", lambda: t1)
    entity = client.post(path(a), headers=storage.h(), json=content(version)).json()["entity"]
    monkeypatch.setattr(service, "now", lambda: t2)
    body = content(version, name="Renamed facility", fields={"outstanding_usd": 200})
    body.pop("id")
    body["expected_revision"] = entity["revision"]
    response = client.put(path(a, entity["id"]), headers=storage.h(), json=body)
    assert response.status_code == 200, response.text
    old = client.get(path(a, entity["id"]), params={"as_of": (t1 + timedelta(seconds=1)).isoformat()}, headers=storage.h()).json()["entity"]
    assert old["name"] == "Acme facility" and old["fields"]["outstanding_usd"] == 100
    assert client.get(path(a, entity["id"]), params={"as_of": (t1 - timedelta(seconds=1)).isoformat()}, headers=storage.h()).status_code == 404
    with workspace_scope(a, "alice"):
        principal = execution_principal()
        result = kg_entity(ToolContext(clock=Clock.replay(t1 + timedelta(seconds=1)), principal=principal, pack="research"), EntityReq(entity_id=entity["id"]))
        assert result.data["name"] == "Acme facility" and result.data["fields"]["outstanding_usd"] == 100
        with SessionLocal() as db:
            history = list(db.scalars(select(Claim).where(Claim.prop == service.SNAPSHOT_PROP)))
            assert len(history) == 2 and db.get(Node, entity["id"]).name == "Renamed facility"
