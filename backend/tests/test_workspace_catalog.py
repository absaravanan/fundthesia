"""A shared, checked catalog release; stale edits never replace a newer head."""
from sqlalchemy import select

from db.base import SessionLocal
from db.session_models import WorkspaceMember
from db.workspace_models import Workspace
from infra.workspace import workspace_scope
from tests import test_workspace_storage as storage

world = storage.world


def base(wid):
    return f"/api/workspaces/{wid}/catalog"


def test_catalog_draft_checks_exact_publish_and_restore_as_new_version(world):
    client, a, b = world
    # Setup remains available while runtime is deliberately gated.
    with SessionLocal() as db:
        db.get(Workspace, a).runtime_ready = False
        db.commit()
    objects = client.get(base(a), headers=storage.h()).json()
    rules = next(row for row in objects["objects"] if row["kind"] == "rules")
    original = client.get(base(a) + f'/objects/{rules["id"]}', headers=storage.h()).json()
    changed = {**original["body"], "table": {**original["body"]["table"], "max_items": 12}}
    payload = {"expected_revision": 1, "expected_active_version": 1, "pack": "research", "kind": "rules", "key": "monitor", "body": changed}
    draft_response = client.post(base(a) + "/drafts", headers=storage.h(), json=payload)
    assert draft_response.status_code == 201, draft_response.text
    draft = draft_response.json()
    release = {"expected_revision": 1, "drafts": {draft["id"]: draft["body_hash"]}}
    assert client.post(base(a) + "/publish", headers=storage.h(), json=release).status_code == 409
    checked = client.post(base(a) + f'/objects/{draft["id"]}/checks', headers=storage.h(), json={"expected_revision": 1, "sample": 0})
    assert checked.status_code == 200 and checked.json()["results"][0]["ok"], checked.text
    assert client.post(base(a) + "/publish", headers=storage.h(), json={**release, "drafts": {draft["id"]: "wrong"}}).status_code == 409
    published = client.post(base(a) + "/publish", headers=storage.h(), json=release)
    assert published.status_code == 200, published.text
    assert client.get(base(b) + f'/objects/{draft["id"]}', headers=storage.h()).status_code == 404
    # Restoring copies an old body into a new draft; the original stays immutable.
    restored = client.post(base(a) + "/drafts", headers=storage.h(), json={**payload, "expected_active_version": 2, "body": original["body"]})
    assert restored.status_code == 201 and restored.json()["version"] == 3, restored.text
    old = client.get(base(a) + f'/objects/{rules["id"]}', headers=storage.h()).json()
    assert old["body"] == original["body"] and old["status"] == "retired"


def test_catalog_stale_drafts_and_roles_are_rejected(world):
    client, a, _ = world
    catalog = client.get(base(a), headers=storage.h()).json()
    row = next(r for r in catalog["objects"] if r["kind"] == "rules")
    original = client.get(base(a) + f'/objects/{row["id"]}', headers=storage.h()).json()
    payload = {"expected_revision": 1, "expected_active_version": 1, "pack": "research", "kind": "rules", "key": "monitor", "body": original["body"]}
    drafts = [client.post(base(a) + "/drafts", headers=storage.h(), json=payload).json() for _ in range(2)]
    for draft in drafts:
        assert client.post(base(a) + f'/objects/{draft["id"]}/checks', headers=storage.h(), json={"expected_revision": 1, "sample": 0}).status_code == 200
    def release(d):
        return {"expected_revision": 1, "drafts": {d["id"]: d["body_hash"]}}
    assert client.post(base(a) + "/publish", headers=storage.h(), json=release(drafts[0])).status_code == 200
    assert client.post(base(a) + "/publish", headers=storage.h(), json=release(drafts[1])).status_code == 409
    assert client.post(base(a) + "/drafts", headers=storage.h(), json=payload).status_code == 409
    assert client.post(base(a) + "/drafts", headers=storage.h(), json={**payload, "expected_revision": 9}).status_code == 409
    with workspace_scope(a, "alice"), SessionLocal() as db:
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
        member.role = "operator"
        db.commit()
    assert client.get(base(a), headers=storage.h("bob")).status_code == 403
    assert client.post(base(a) + "/publish", headers=storage.h("bob"), json=release(drafts[1])).status_code == 403


def test_catalog_credentials_use_encrypted_connection_settings(world):
    client, a, _ = world
    payload = {"expected_revision": 1, "pack": "research", "kind": "source", "key": "new", "body": {"config": {"api_key": "secret"}}}
    response = client.post(base(a) + "/drafts", headers=storage.h(), json=payload)
    assert response.status_code == 422 and "encrypted" in response.text
    assert client.get(base(a) + "/schemas/agent", headers=storage.h()).status_code == 200
