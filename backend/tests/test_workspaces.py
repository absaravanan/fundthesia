"""Workspace foundation: shared settings, membership boundaries and private chat access."""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from db.chat_models import ChatMessage, Conversation
from db.session_models import WorkspaceMember
from db.workspace_models import Workspace, WorkspaceConfigRevision
from services.auth import create_user, issue_token
from services.workspaces.settings import generic_settings

os.environ.setdefault("BOOTSTRAP_ON_START", "0")


def headers(user="alice", workspace=None):
    result = {"Authorization": f"Bearer ws-{user}"}
    if workspace:
        result["X-Workspace-ID"] = workspace
    return result


@pytest.fixture
def client(db, monkeypatch):
    from main import app
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "0")
    for user, role, readonly in [("alice", "admin", False), ("bob", "admin", False),
                                 ("charlie", "admin", False), ("readonly", "admin", True)]:
        create_user(db, user_id=user, email=f"{user}@example.org", role=role,
                    audiences=["investment", "ai_team"], read_only=readonly)
        issue_token(db, user, token=f"ws-{user}")
    create_user(db, user_id="unassigned", email="unassigned@example.org", workspace_id=None)
    issue_token(db, "unassigned", token="ws-unassigned")
    db.commit()
    with TestClient(app) as c:
        yield c


def new_workspace(client, slug="competitors", user="alice"):
    r = client.post("/api/workspaces", headers=headers(user),
                    json={"name": "Competitor Monitoring", "slug": slug, "request_id": f"new-{slug}"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def grant(client, wid, user="bob", role="analyst"):
    r = client.put(f"/api/workspaces/{wid}/members/{user}", headers=headers(), json={"user_id": user, "role": role})
    assert r.status_code == 200, r.text


def test_creation_is_generic_private_to_members_and_idempotent(client, db):
    wid = new_workspace(client)
    again = client.post("/api/workspaces", headers=headers(), json={"name": "Competitor Monitoring", "slug": "competitors", "request_id": "new-competitors"})
    assert again.json()["id"] == wid
    assert len(list(db.scalars(select(Workspace).where(Workspace.created_by == "alice")))) == 1
    assert client.post("/api/workspaces", headers=headers(), json={"name": "Changed", "slug": "competitors", "request_id": "new-competitors"}).status_code == 409
    assert client.post("/api/workspaces", headers=headers("readonly"), json={"name": "Blocked", "slug": "blocked", "request_id": "x"}).status_code == 403
    body = client.get(f"/api/workspaces/{wid}/configuration", headers=headers()).json()
    assert body["settings"] == generic_settings()
    assert "frontier" not in str(body["settings"]).lower()
    assert body["workspace"]["runtime_ready"] is False
    assert client.get(f"/api/workspaces/{wid}", headers=headers("bob")).status_code == 404
    assert client.get("/api/workspaces", headers=headers("bob")).json()[0]["id"] == "frontier"
    # New workspaces cannot accidentally invoke the old unscoped analysis services.
    assert client.get("/api/intel/feed", headers=headers(workspace=wid)).status_code == 409


def test_identity_without_membership_can_create_but_not_read_legacy_data(client):
    assert client.get("/api/workspaces", headers=headers("unassigned")).json() == []
    assert client.get("/api/intel/feed", headers=headers("unassigned")).status_code == 404
    wid = new_workspace(client, user="unassigned")
    assert client.get(f"/api/workspaces/{wid}/configuration", headers=headers("unassigned")).status_code == 200
    assert client.get("/api/intel/feed", headers=headers("unassigned")).status_code == 409


def test_members_share_one_active_configuration_not_individual_copies(client, db):
    wid = new_workspace(client)
    grant(client, wid)
    initial = client.get(f"/api/workspaces/{wid}/configuration", headers=headers()).json()
    settings = initial["settings"]
    settings["views"][0]["label"] = "Competitor updates"
    r = client.post(f"/api/workspaces/{wid}/configuration/drafts", headers=headers(), json={"based_on": 1, "settings": settings})
    assert r.status_code == 201, r.text
    version = r.json()["version"]
    # Drafts are not active and ordinary members cannot read unpublished settings.
    assert client.get(f"/api/workspaces/{wid}/configuration", headers=headers("bob")).json()["settings"]["views"][0]["label"] == "Overview"
    assert client.get(f"/api/workspaces/{wid}/configuration/revisions", headers=headers("bob")).status_code == 403
    r = client.post(f"/api/workspaces/{wid}/configuration/revisions/{version}/activate", headers=headers(), json={"expected_version": 1})
    assert r.status_code == 200, r.text
    shared = client.get(f"/api/workspaces/{wid}/configuration", headers=headers("bob")).json()
    assert shared["settings"]["views"][0]["label"] == "Overview"
    assert shared["revision"] == version
    assert client.get("/api/workspaces/frontier/configuration", headers=headers()).json()["revision"] == 1
    assert len(list(db.scalars(select(WorkspaceConfigRevision).where(WorkspaceConfigRevision.workspace_id == wid)))) == 2


def test_drafts_validate_references_policy_and_reject_stale_activation(client):
    wid = new_workspace(client)
    settings = generic_settings()
    settings["default_audience"] = "missing"
    assert client.post(f"/api/workspaces/{wid}/configuration/drafts", headers=headers(), json={"based_on": 1, "settings": settings}).status_code == 422
    settings = generic_settings()
    settings["views"][0]["capability"] = "execute-arbitrary-code"
    assert client.post(f"/api/workspaces/{wid}/configuration/drafts", headers=headers(), json={"based_on": 1, "settings": settings}).status_code == 422
    settings = generic_settings()
    settings["views"][0]["label"] = "   "
    assert client.post(f"/api/workspaces/{wid}/configuration/drafts", headers=headers(), json={"based_on": 1, "settings": settings}).status_code == 422
    settings = generic_settings()
    settings["api_key"] = "must-not-be-stored"
    assert client.post(f"/api/workspaces/{wid}/configuration/drafts", headers=headers(), json={"based_on": 1, "settings": settings}).status_code == 422
    for label in ("A", "B"):
        settings = generic_settings()
        settings["views"][0]["label"] = label
        assert client.post(f"/api/workspaces/{wid}/configuration/drafts", headers=headers(), json={"based_on": 1, "settings": settings}).status_code == 201
    assert client.post(f"/api/workspaces/{wid}/configuration/revisions/2/activate", headers=headers(), json={"expected_version": 1}).status_code == 200
    assert client.post(f"/api/workspaces/{wid}/configuration/revisions/3/activate", headers=headers(), json={"expected_version": 1}).status_code == 409
    assert client.post(f"/api/workspaces/{wid}/configuration/revisions/3/activate", headers=headers(), json={"expected_version": 2}).status_code == 409
    assert client.post(f"/api/workspaces/{wid}/configuration/drafts", headers=headers(), json={"based_on": 1, "settings": generic_settings()}).status_code == 409
    assert client.post(f"/api/workspaces/{wid}/configuration/revisions/2/activate", headers=headers(), json={"expected_version": 2}).status_code == 409
    # Restore the old contents by making a new revision, retaining immutable history.
    r = client.post(f"/api/workspaces/{wid}/configuration/drafts", headers=headers(), json={"based_on": 2, "settings": generic_settings()})
    assert r.json()["version"] == 4
    assert client.post(f"/api/workspaces/{wid}/configuration/revisions/4/activate", headers=headers(), json={"expected_version": 2}).status_code == 200


def test_global_admin_cannot_bypass_workspace_role_or_membership(client, db):
    wid = new_workspace(client)
    grant(client, wid, role="viewer")
    assert client.get(f"/api/workspaces/{wid}/configuration", headers=headers("bob")).status_code == 200
    assert client.patch(f"/api/workspaces/{wid}", headers=headers("bob"), json={"name": "Hijacked"}).status_code == 403
    assert client.get(f"/api/workspaces/{wid}/members", headers=headers("charlie")).status_code == 404
    assert client.delete(f"/api/workspaces/{wid}/members/alice", headers=headers()).status_code == 409
    assert client.put(f"/api/workspaces/{wid}/members/alice", headers=headers(), json={"user_id": "alice", "role": "viewer"}).status_code == 409
    assert client.delete(f"/api/workspaces/{wid}/members/bob", headers=headers()).status_code == 200
    assert client.get(f"/api/workspaces/{wid}/configuration", headers=headers("bob")).status_code == 404


def test_workspace_archive_blocks_operations_but_can_be_restored(client):
    wid = new_workspace(client)
    assert client.post(f"/api/workspaces/{wid}/status", headers=headers(), json={"status": "archived"}).status_code == 200
    configuration = client.get(f"/api/workspaces/{wid}/configuration", headers=headers())
    assert configuration.status_code == 200 and configuration.json()["me"]["read_only"]
    assert client.get(f"/api/workspaces/{wid}", headers=headers()).json()["status"] == "archived"
    assert client.post(f"/api/workspaces/{wid}/status", headers=headers(), json={"status": "active"}).status_code == 200
    assert client.get(f"/api/workspaces/{wid}/configuration", headers=headers()).status_code == 200


def test_directory_reports_read_only_workspace_membership_before_offering_restore(client):
    wid = new_workspace(client)
    response = client.put(f"/api/workspaces/{wid}/members/bob", headers=headers(),
                          json={"user_id": "bob", "role": "admin", "read_only": True})
    assert response.status_code == 200, response.text
    assert client.post(f"/api/workspaces/{wid}/status", headers=headers(), json={"status": "archived"}).status_code == 200
    summary = next(w for w in client.get("/api/workspaces", headers=headers("bob")).json() if w["id"] == wid)
    assert summary["role"] == "admin" and summary["read_only"] is True
    assert client.get(f"/api/workspaces/{wid}", headers=headers("bob")).json()["read_only"] is True
    assert client.post(f"/api/workspaces/{wid}/status", headers=headers("bob"), json={"status": "active"}).status_code == 403
    assert client.post(f"/api/workspaces/{wid}/status", headers=headers(), json={"status": "active"}).status_code == 200


def test_workspace_context_mismatch_and_unknown_selection_fail_closed(client):
    wid = new_workspace(client)
    assert client.get(f"/api/workspaces/{wid}/configuration", headers=headers(workspace="frontier")).status_code == 400
    assert client.get("/api/intel/feed", headers=headers(workspace="nonexistent")).status_code == 404
    assert client.post("/api/conversations", headers=headers(workspace=wid), json={"audience": "investment"}).status_code == 409


def test_same_workspace_admins_cannot_read_private_chats_even_through_console(client, db):
    cid = client.post("/api/conversations", headers=headers(), json={"audience": "investment"}).json()["id"]
    db.add(ChatMessage(id="private-message", conversation_id=cid, role="assistant", content="Private phrase", feedback={"rating": "up"}))
    db.commit()
    assert client.get(f"/api/conversations/{cid}", headers=headers("bob")).status_code == 404
    assert client.get(f"/api/admin/requests/{cid}", headers=headers("bob")).status_code == 404
    assert client.get("/api/admin/requests", headers=headers("bob")).json() == []
    assert client.get("/api/admin/inbox", headers=headers("bob")).json() == []
    assert client.get("/api/conversations?q=Private", headers=headers("bob")).json() == []
    assert client.get(f"/api/admin/requests/{cid}", headers=headers()).status_code == 200
    # One user having access to both workspaces still cannot fetch a private chat
    # through the wrong workspace boundary.
    wid = new_workspace(client)
    from dataclasses import replace

    from fastapi import HTTPException

    from api.conversations import owned
    from services.auth import Principal
    with pytest.raises(HTTPException) as exc:
        owned(db, cid, replace(Principal("alice", "admin"), workspace_id=wid))
    assert exc.value.status_code == 404
    assert db.get(Conversation, cid).workspace_id == "frontier"


def test_revoked_membership_denies_existing_bearer_and_session(client, db):
    client.post("/api/auth/token", json={"token": "ws-bob"})
    csrf = client.cookies.get("fi_csrf")
    member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == "frontier", WorkspaceMember.user_id == "bob"))
    db.delete(member)
    db.commit()
    assert client.get("/api/conversations", headers=headers("bob")).status_code == 404
    assert client.get("/api/conversations").status_code == 404
    assert client.get("/api/workspaces").json() == []
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200


def test_private_chat_checkpoints_are_not_accessible_through_legacy_ask(client, db, monkeypatch):
    from api.intel import ask
    cid = client.post("/api/conversations", headers=headers(), json={"audience": "investment"}).json()["id"]
    calls = []
    async def fake_agent(*args, **kwargs):
        calls.append(kwargs)
        return {"answer": "Owner response"}
    monkeypatch.setattr(ask, "run_agent", fake_agent)
    monkeypatch.setattr(ask, "resume_agent", fake_agent)
    assert client.post("/api/intel/ask", headers=headers("bob"), json={"message": "Steal history", "thread_id": cid}).status_code == 404
    assert client.post(f"/api/intel/ask/{cid}/resume", headers=headers("bob"), json={"resume": "Continue"}).status_code == 404
    assert client.post("/api/intel/ask", headers=headers(), json={"message": "Research", "thread_id": "unknown-legacy-thread"}).status_code == 404
    assert calls == []
    assert client.post("/api/intel/ask", headers=headers(), json={"message": "Continue", "thread_id": cid}).status_code == 200
    assert len(calls) == 1


def test_agent_thread_binding_keeps_owner_and_workspace_even_for_admins(client, db):
    from services.auth import Principal
    from services.auth.threads import ThreadAccessDenied, authorize_thread
    alice = Principal("alice", "admin")
    authorize_thread(db, "private-agent-thread", alice, create=True)
    db.commit()
    with pytest.raises(ThreadAccessDenied):
        authorize_thread(db, "private-agent-thread", Principal("bob", "admin"), create=True)
    with pytest.raises(ThreadAccessDenied):
        authorize_thread(db, "private-agent-thread", Principal("alice", "admin", workspace_id="elsewhere"), create=True)
    with pytest.raises(ThreadAccessDenied):
        authorize_thread(db, "missing-thread", alice)


def test_member_restrictions_do_not_change_other_workspaces_or_global_identity(client, db):
    from db.auth_models import User
    wid = new_workspace(client)
    grant(client, wid, role="analyst")
    r = client.patch("/api/admin/users/bob", headers=headers(), json={"role": "viewer", "read_only": True, "audiences": ["investment"]})
    assert r.status_code == 200, r.text
    me = client.get("/api/system/auth/me", headers=headers("bob")).json()
    assert me["role"] == "viewer" and me["read_only"] is True
    assert me["audiences"] == ["investment"]
    other = client.get(f"/api/workspaces/{wid}/configuration", headers=headers("bob")).json()
    assert other["permissions"]["publish_insights"] is True
    db.expire_all()
    user = db.get(User, "bob")
    assert user.role == "admin" and user.read_only is False
    assert user.audiences == ["investment", "ai_team"]
    assert client.put(f"/api/workspaces/{wid}/members/alice", headers=headers(), json={"user_id": "alice", "role": "admin", "read_only": True}).status_code == 409
    assert client.put(f"/api/workspaces/{wid}/members/bob", headers=headers(), json={"user_id": "bob", "role": "analyst", "audiences": ["investment"]}).status_code == 422


def test_explicit_runtime_activation_validates_current_settings_and_member_authority(client):
    wid = new_workspace(client)
    root = f"/api/workspaces/{wid}"
    assert client.get(root + "/intel/feed", headers=headers()).status_code == 409
    grant(client, wid, "bob", "analyst")
    assert client.post(root + "/activate-runtime", headers=headers("bob"), json={"expected_version": 1}).status_code == 403
    assert client.post(root + "/activate-runtime", headers=headers("charlie"), json={"expected_version": 1}).status_code == 404
    assert client.post(root + "/activate-runtime", headers=headers(), json={"expected_version": 2}).status_code == 409
    response = client.post(root + "/activate-runtime", headers=headers(), json={"expected_version": 1})
    assert response.status_code == 200 and response.json()["runtime_ready"] is True, response.text
    assert client.get(root + "/intel/feed", headers=headers("bob")).status_code == 200
    assert client.post(root + "/activate-runtime", headers=headers(), json={"expected_version": 1}).json() == response.json()
    assert client.post(root + "/status", headers=headers(), json={"status": "archived"}).status_code == 200
    assert client.post(root + "/activate-runtime", headers=headers(), json={"expected_version": 1}).status_code == 404


def test_member_directory_includes_identity_and_separate_readonly_flags(client):
    response = client.get("/api/workspaces/frontier/members", headers=headers())
    assert response.status_code == 200
    reviewer = next(m for m in response.json() if m["user_id"] == "readonly")
    assert reviewer["email"] == "readonly@example.org"
    assert reviewer["account_read_only"] is True
    assert client.get("/api/workspaces/frontier/members", headers=headers("unassigned")).status_code == 404


def test_add_members_by_email_before_runtime_and_keep_other_workspace_grants(client, db):
    from db.auth_models import User
    wid = new_workspace(client)
    root = f"/api/workspaces/{wid}/members"
    response = client.post(root, headers=headers(), json={"email": "BOB@example.org", "role": "viewer", "audiences": ["general"]})
    assert response.status_code == 201, response.text
    assert response.json()["user_id"] == "bob"
    assert client.get(f"/api/workspaces/{wid}/configuration", headers=headers("bob")).json()["me"]["role"] == "viewer"
    assert client.get("/api/workspaces/frontier/configuration", headers=headers("bob")).json()["me"]["role"] == "admin"
    assert client.post(root, headers=headers(), json={"email": "bob@example.org"}).status_code == 409
    assert client.post(root, headers=headers("bob"), json={"email": "outsider@example.org", "name": "Outsider"}).status_code == 403
    assert client.post(root, headers=headers("charlie"), json={"email": "outsider@example.org", "name": "Outsider"}).status_code == 404
    response = client.post(root, headers=headers(), json={"email": "new@example.org", "name": "New Person", "role": "analyst", "read_only": True, "audiences": None})
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["name"] == "New Person" and created["read_only"] is True
    db.expire_all()
    user = db.get(User, created["user_id"])
    assert user.role == "viewer" and user.read_only is False
    assert not db.scalar(select(WorkspaceMember.id).where(WorkspaceMember.workspace_id == "frontier", WorkspaceMember.user_id == user.user_id))


def test_member_creation_validation_and_readonly_admin(client, db):
    from db.auth_models import User
    root = "/api/workspaces/frontier/members"
    body = {"email": "new@example.org", "name": "New Person"}
    assert client.post(root, headers=headers("readonly"), json=body).status_code == 403
    for invalid in ({"audiences": ["missing"]}, {"audiences": ["investment", "investment"]}, {"role": "superadmin"}, {"name": ""}, {"email": "invalid"}):
        response = client.post(root, headers=headers(), json={**body, **invalid})
        assert response.status_code == 422, response.text
    assert db.scalar(select(User).where(User.email == "new@example.org")) is None


def test_demo_seed_does_not_reinstate_removed_or_restricted_access(client, db, monkeypatch):
    import settings
    from db.auth_models import User
    from services.auth import ensure_demo_users
    monkeypatch.setattr(settings, "DEMO_USERS_ENABLED", True)
    ensure_demo_users(db)
    db.commit()
    member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == "frontier", WorkspaceMember.user_id == settings.DEMO_USER_ID))
    db.delete(member)
    reviewer = db.get(User, "reviewer")
    reviewer.role, reviewer.audiences = "viewer", []
    db.commit()
    ensure_demo_users(db)
    db.commit()
    assert db.scalar(select(WorkspaceMember.id).where(WorkspaceMember.workspace_id == "frontier", WorkspaceMember.user_id == settings.DEMO_USER_ID)) is None
    assert db.get(User, "reviewer").role == "viewer" and db.get(User, "reviewer").audiences == []
