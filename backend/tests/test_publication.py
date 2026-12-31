"""Publish selected research without exposing private chat or evidence metadata."""
import json

from sqlalchemy import select

from db.base import SessionLocal
from db.chat_models import ChatMessage
from db.insight_models import Insight
from db.types import new_id
from infra.workspace import workspace_scope
from services.evidence import store as evidence
from tests import test_workspace_storage as storage
from tests.test_workspace_storage import h, make_source

world = storage.world


def test_identical_finding_can_link_to_existing_shared_insight_without_duplicate_or_new_evidence(world):
    from db.data_models import Outbox
    from db.publication_models import InsightPublisher
    client, a, _ = world
    verified, original = create_verified(world)
    response = client.post(route(a, f'/{verified["id"]}/publish'), headers=h(), json={
        "expected_version": verified["version"], "request_id": "first-finding", "confirm_workspace_publication": True, "share_selected_evidence": True})
    assert response.status_code == 200, response.text
    iid = response.json()["insight_id"]
    with workspace_scope(a, "alice"), SessionLocal() as db:
        source_id = db.get(evidence.Evidence, original["evidence_ids"][0]).source_item_id
    with workspace_scope(a, "bob"), SessionLocal() as db:
        own_quote = evidence.put(db, kind="quote", value=original["claim"], source_item_id=source_id,
                                 producer="tool:bob_research", visibility="private")
        db.commit()
        own_id = own_quote.id
    # The same public finding can be reused even when new publication requires
    # review: linking shares no additional selected draft text or private quote.
    require_review(world)
    duplicate = client.post(route(a), headers=h("bob"), json={"claim": original["claim"], "evidence_ids": [own_id]}).json()
    checked = client.post(route(a, f'/{duplicate["id"]}/verify'), headers=h("bob"), json={"expected_version": duplicate["version"]}).json()
    assert checked["matching_insights"] == [{"id": iid, "revision": 1, "claim": original["claim"]}]
    request = {"expected_version": checked["version"], "request_id": "bob-link", "confirm_workspace_publication": True,
               "link_existing_insight_id": iid, "expected_shared_revision": 2}
    assert client.post(route(a, f'/{duplicate["id"]}/publish'), headers=h("bob"), json=request).status_code == 409
    linked = client.post(route(a, f'/{duplicate["id"]}/publish'), headers=h("bob"), json={**request, "expected_shared_revision": 1})
    assert linked.status_code == 200 and linked.json()["insight_id"] == iid, linked.text
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert len(list(db.scalars(select(Insight)))) == 1
        assert db.get(InsightPublisher, iid).user_id == "alice"
        assert len(list(db.scalars(select(Outbox).where(Outbox.topic == "insight_published")))) == 1
    shared = client.get(f"/api/workspaces/{a}/intel/insights/{iid}", headers=h()).text
    assert own_id not in shared and duplicate["id"] not in shared


def route(wid, suffix=""):
    return f"/api/workspaces/{wid}/intel/drafts{suffix}"


def research(world):
    client, a, _ = world
    r = client.post(f"/api/workspaces/{a}/conversations", headers=h(), json={"title": "Secret personal strategy"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    with workspace_scope(a, "alice"), SessionLocal() as db:
        source = make_source(db, new_id("source"))
        ev = evidence.put(db, kind="quote", value=source.text, source_item_id=source.item_id,
                          producer="step:extract", visibility="private")
        mid = new_id("msg")
        db.add(ChatMessage(id=mid, conversation_id=cid, role="assistant", content="Secret surrounding discussion. " + source.text,
                           result={"ev_ids": [ev.id]}))
        db.commit()
        return {"claim": source.text, "evidence_ids": [ev.id], "conversation_id": cid, "message_id": mid}


def create_verified(world):
    client, a, _ = world
    content = research(world)
    r = client.post(route(a), headers=h(), json=content)
    assert r.status_code == 201, r.text
    draft = r.json()
    r = client.post(route(a, "/" + draft["id"] + "/verify"), headers=h(), json={"expected_version": draft["version"]})
    assert r.status_code == 200, r.text
    verified = r.json()
    assert verified["verification"]["ok"] is True
    return verified, content


def test_explicit_publication_shares_only_selected_artifact_and_survives_chat_archive(world):
    client, a, b = world
    draft, original = create_verified(world)
    did = draft["id"]
    assert client.get(route(a, "/" + did), headers=h("bob")).status_code == 404
    assert client.get(route(b, "/" + did), headers=h()).status_code == 404
    assert client.get(f"/api/workspaces/{a}/intel/feed", headers=h("bob")).json()["insights"] == []
    publish = {"expected_version": draft["version"], "request_id": "publish-once", "confirm_workspace_publication": True}
    assert client.post(route(a, f"/{did}/publish"), headers=h(), json=publish).status_code == 409
    r = client.post(route(a, f"/{did}/publish"), headers=h(), json={**publish, "share_selected_evidence": True})
    assert r.status_code == 200, r.text
    iid = r.json()["insight_id"]
    again = client.post(route(a, f"/{did}/publish"), headers=h(), json={**publish, "share_selected_evidence": True})
    assert again.json()["insight_id"] == iid
    assert client.post(route(a, f"/{did}/publish"), headers=h(), json={**publish, "request_id": "different"}).status_code == 409
    shared = client.get(f"/api/workspaces/{a}/intel/insights/{iid}", headers=h("bob"))
    assert shared.status_code == 200, shared.text
    assert shared.json()["insight"]["published_by"]["user_id"] == "alice"
    body = json.dumps(shared.json())
    for private in (original["conversation_id"], original["message_id"], original["evidence_ids"][0], did, "Secret surrounding discussion", "Secret personal strategy"):
        assert private not in body
    assert client.get(f"/api/workspaces/{a}/intel/evidence/{original['evidence_ids'][0]}", headers=h("bob")).status_code == 404
    public_ev = shared.json()["insight"]["evidence_ids"][0]
    assert client.get(f"/api/workspaces/{a}/intel/evidence/{public_ev}", headers=h("bob")).status_code == 200
    assert client.delete(f"/api/workspaces/{a}/conversations/{original['conversation_id']}", headers=h()).status_code == 200
    assert client.get(f"/api/workspaces/{a}/intel/insights/{iid}", headers=h("bob")).status_code == 200
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert len(list(db.scalars(select(Insight)))) == 1


def require_review(world):
    client, a, _ = world
    config = client.get(f"/api/workspaces/{a}/configuration", headers=h()).json()
    settings = config["settings"]
    settings["publication"]["review_required"] = True
    r = client.post(f"/api/workspaces/{a}/configuration/drafts", headers=h(), json={"based_on": config["revision"], "settings": settings})
    assert r.status_code == 201, r.text
    r = client.post(f"/api/workspaces/{a}/configuration/revisions/{r.json()['version']}/activate", headers=h(), json={"expected_version": config["revision"]})
    assert r.status_code == 200, r.text


def test_review_submission_is_explicit_and_does_not_grant_chat_access(world):
    client, a, _ = world
    require_review(world)
    draft, original = create_verified(world)
    did = draft["id"]
    assert client.get(route(a, "/" + did), headers=h("bob")).status_code == 404
    body = {"expected_version": draft["version"], "confirm_review_sharing": True}
    assert client.post(route(a, f"/{did}/submit"), headers=h(), json=body).status_code == 409
    r = client.post(route(a, f"/{did}/submit"), headers=h(), json={**body, "share_selected_evidence": True})
    assert r.status_code == 200, r.text
    submitted = r.json()
    reviewed = client.get(route(a, "/" + did), headers=h("bob"))
    assert reviewed.status_code == 200, reviewed.text
    assert "origin_conversation_id" not in reviewed.json() and "origin_message_id" not in reviewed.json()
    assert "evidence_ids" not in reviewed.json()
    assert client.get(f"/api/workspaces/{a}/conversations/{original['conversation_id']}", headers=h("bob")).status_code == 404
    assert client.get(f"/api/workspaces/{a}/intel/evidence/{original['evidence_ids'][0]}", headers=h("bob")).status_code == 404
    publish = {"expected_version": submitted["version"], "request_id": "review-publish", "confirm_workspace_publication": True}
    assert client.post(route(a, f"/{did}/publish"), headers=h(), json=publish).status_code == 403
    r = client.post(route(a, f"/{did}/publish"), headers=h("bob"), json=publish)
    assert r.status_code == 200, r.text
    assert client.post(route(a, f"/{did}/publish"), headers=h("bob"), json=publish).json()["insight_id"] == r.json()["insight_id"]
    reviewed_again = client.get(route(a, "/" + did), headers=h("bob")).json()
    assert "origin_conversation_id" not in reviewed_again


def test_withdraw_and_reviewer_role_changes_remove_review_visibility(world):
    client, a, _ = world
    require_review(world)
    draft, _ = create_verified(world)
    did = draft["id"]
    submitted = client.post(route(a, f"/{did}/submit"), headers=h(), json={"expected_version": draft["version"], "confirm_review_sharing": True, "share_selected_evidence": True}).json()
    assert client.get(route(a, "/" + did), headers=h("bob")).status_code == 200
    assert client.put(f"/api/workspaces/{a}/members/bob", headers=h(), json={"user_id": "bob", "role": "viewer"}).status_code == 200
    assert client.get(route(a, "/" + did), headers=h("bob")).status_code == 404
    assert client.post(route(a, f"/{did}/withdraw"), headers=h(), json={"expected_version": submitted["version"]}).status_code == 200
    assert client.put(f"/api/workspaces/{a}/members/bob", headers=h(), json={"user_id": "bob", "role": "admin"}).status_code == 200
    assert client.get(route(a, "/" + did), headers=h("bob")).status_code == 404


def test_editing_or_changing_settings_invalidates_verification(world):
    client, a, _ = world
    draft, original = create_verified(world)
    did = draft["id"]
    edited = client.put(route(a, "/" + did), headers=h(), json={"expected_version": draft["version"], "claim": original["claim"], "summary": original["claim"], "evidence_ids": original["evidence_ids"]})
    assert edited.status_code == 200, edited.text
    body = {"expected_version": edited.json()["version"], "request_id": "stale", "confirm_workspace_publication": True, "share_selected_evidence": True}
    assert client.post(route(a, f"/{did}/publish"), headers=h(), json=body).status_code == 409
    verified = client.post(route(a, f"/{did}/verify"), headers=h(), json={"expected_version": edited.json()["version"]}).json()
    require_review(world)
    assert client.post(route(a, f"/{did}/publish"), headers=h(), json={**body, "expected_version": verified["version"]}).status_code == 409


def test_foreign_evidence_and_other_users_chat_cannot_be_published(world):
    client, a, b = world
    original = research(world)
    assert client.post(route(a), headers=h("bob"), json=original).status_code == 404
    r = client.post(route(b), headers=h(), json={"claim": original["claim"], "evidence_ids": original["evidence_ids"]})
    assert r.status_code == 201, r.text
    did = r.json()["id"]
    assert client.post(route(b, f"/{did}/verify"), headers=h(), json={"expected_version": 1}).status_code == 422
    assert client.get(f"/api/workspaces/{b}/intel/feed", headers=h()).json()["insights"] == []


def test_shared_revisions_are_version_checked_and_retraction_does_not_erase_replay(world):
    client, a, _ = world
    initial, original = create_verified(world)
    first = client.post(route(a, f"/{initial['id']}/publish"), headers=h(), json={"expected_version": initial["version"], "request_id": "initial", "confirm_workspace_publication": True, "share_selected_evidence": True})
    iid = first.json()["insight_id"]
    content = {"claim": original["claim"], "summary": original["claim"], "evidence_ids": original["evidence_ids"], "supersedes_id": iid, "expected_insight_revision": 1}
    revision = client.post(route(a), headers=h(), json=content).json()
    verified = client.post(route(a, f"/{revision['id']}/verify"), headers=h(), json={"expected_version": revision["version"]}).json()
    second = client.post(route(a, f"/{revision['id']}/publish"), headers=h(), json={"expected_version": verified["version"], "request_id": "revision", "confirm_workspace_publication": True, "share_selected_evidence": True})
    assert second.status_code == 200, second.text
    second_id = second.json()["insight_id"]
    detail = client.get(f"/api/workspaces/{a}/intel/insights/{second_id}", headers=h()).json()["insight"]
    assert detail["revision"] == 2 and detail["supersedes_id"] == iid
    feed = client.get(f"/api/workspaces/{a}/intel/feed", headers=h("bob")).json()["insights"]
    assert [i["id"] for i in feed] == [second_id]
    assert client.post(f"/api/workspaces/{a}/intel/insights/{second_id}/retract", headers=h(), json={"expected_revision": 1, "reason": "This source was corrected."}).status_code == 409
    retracted = client.post(f"/api/workspaces/{a}/intel/insights/{second_id}/retract", headers=h(), json={"expected_revision": 2, "reason": "This source was corrected."})
    assert retracted.status_code == 200, retracted.text
    current = client.get(f"/api/workspaces/{a}/intel/feed", headers=h("bob")).json()
    assert current["insights"] == []
    assert next(s for s in current["funnel"] if s["step"] == "verified")["total"] == 0
    historical = client.get(f"/api/workspaces/{a}/intel/feed", params={"as_of": detail["published_at"]}, headers=h("bob")).json()["insights"]
    assert [i["id"] for i in historical] == [second_id]


def test_evidence_picker_searches_json_quotes_without_exposing_other_users_private_evidence(world):
    client, workspace, _ = world
    content = research(world)
    response = client.get(route(workspace, "/evidence/search?q=research"), headers=h())
    assert response.status_code == 200, response.text
    # The picker decodes the scalar JSON quote, rather than comparing JSON's surrounding quotation marks.
    all_quotes = client.get(route(workspace, "/evidence/search"), headers=h()).json()
    selected = next(q for q in all_quotes if q["id"] == content["evidence_ids"][0])
    assert selected["quote"] == content["claim"] and selected["requires_sharing"] is True
    narrowed = client.get(route(workspace, "/evidence/search?q=" + content["claim"].split()[0]), headers=h()).json()
    assert selected["id"] in [q["id"] for q in narrowed]
    other = client.get(route(workspace, "/evidence/search"), headers=h("bob"))
    assert other.status_code == 200
    assert selected["id"] not in [q["id"] for q in other.json()]


def test_evidence_picker_accepts_supported_normalized_quote_text(world):
    client, workspace, _ = world
    with workspace_scope(workspace, "alice"), SessionLocal() as db:
        source = make_source(db, new_id("source"))
        source.text = "The company’s    research product was announced."
        quote = "The company's research product was announced."
        ev = evidence.put(db, kind="quote", value=quote, source_item_id=source.item_id, producer="step:extract")
        db.commit()
        eid = ev.id
    response = client.get(route(workspace, "/evidence/search?q=research"), headers=h())
    assert response.status_code == 200, response.text
    assert any(row["id"] == eid and row["quote"] == quote for row in response.json())
