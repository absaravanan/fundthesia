"""Port acceptance: ownership, dedupe/reconnect, auth, RBAC and knowledge retrieval."""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

os.environ.setdefault("BOOTSTRAP_ON_START", "0")


@pytest.fixture
def client(db, monkeypatch):
    from main import app
    from services.auth import create_user, issue_token
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "0")
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    for user, role, readonly in [("alice", "analyst", False), ("bob", "operator", False),
                                  ("reviewer", "admin", True), ("admin", "admin", False)]:
        create_user(db, user_id=user, email=f"{user}@example.com", role=role,
                    audiences=["investment", "ai_team"], read_only=readonly)
        issue_token(db, user, token=f"t-{user}")
    db.commit()
    with TestClient(app) as c:
        yield c


def h(user="alice"):
    return {"Authorization": f"Bearer t-{user}"}


def chat(client, user="alice"):
    response = client.post("/api/conversations", headers=h(user), json={"audience": "investment"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_ownership_search_archive_and_feedback(client, db):
    from db.chat_models import ChatMessage
    cid = chat(client)
    db.add(ChatMessage(id="assistant", conversation_id=cid, role="assistant", content="Unique research phrase"))
    db.commit()
    assert client.get(f"/api/conversations/{cid}", headers=h("bob")).status_code == 404
    assert client.get("/api/conversations?q=Unique", headers=h("bob")).json() == []
    assert len(client.get("/api/conversations?q=Unique", headers=h()).json()) == 1
    assert client.put(f"/api/conversations/{cid}/messages/assistant/feedback", headers=h("bob"), json={"rating": "up"}).status_code == 404
    assert client.put(f"/api/conversations/{cid}/messages/assistant/feedback", headers=h(), json={"rating": "up"}).status_code == 200
    assert client.delete(f"/api/conversations/{cid}", headers=h()).status_code == 200
    assert client.get(f"/api/conversations/{cid}", headers=h()).status_code == 404


def test_turn_idempotency_cancel_and_event_replay(client, monkeypatch, db):
    from api import conversations
    from db.chat_models import ChatEvent, ChatMessage, ChatTurn
    from services.chat import emit
    calls = []
    async def no_model(tid, principal, message, resume):
        calls.append(tid)
        emit(tid, "START", {"turn_id": tid})
        emit(tid, "PROGRESS", {"tool": "evidence_search", "status": "running"})
    monkeypatch.setattr(conversations, "start", no_model)
    cid = chat(client)
    endpoint = f"/api/conversations/{cid}/messages"
    body = {"request_id": "one", "message": "Research this"}
    first = client.post(endpoint, headers=h(), json=body)
    tid = first.json()["turn_id"]
    assert client.post(endpoint, headers=h(), json=body).json()["turn_id"] == tid
    assert len(calls) == 1
    assert client.post(endpoint, headers=h(), json={**body, "request_id": "two"}).status_code == 409
    assert client.get(f"/api/conversations/{cid}", headers=h()).json()["active_turn"] == tid
    assert client.post(f"/api/conversations/{cid}/turns/{tid}/cancel", headers=h("bob")).status_code == 404
    assert client.post(f"/api/conversations/{cid}/turns/{tid}/cancel", headers=h()).status_code == 200
    events = client.get(f"/api/conversations/{cid}/turns/{tid}/events", headers=h())
    assert "event: START" in events.text and "event: PROGRESS" in events.text and "event: END" in events.text
    first_event = db.scalar(select(ChatEvent).where(ChatEvent.turn_id == tid).order_by(ChatEvent.id))
    resumed = client.get(f"/api/conversations/{cid}/turns/{tid}/events", headers={**h(), "Last-Event-ID": str(first_event.id)})
    assert "event: START" not in resumed.text and "event: END" in resumed.text
    assert client.get(f"/api/conversations/{cid}/turns/{tid}/events", headers=h("bob")).status_code == 404
    assert db.get(ChatTurn, tid).status == "cancelled"
    assert len(list(db.scalars(select(ChatMessage).where(ChatMessage.role == "user")))) == 1


def test_session_csrf_logout_and_readonly_permissions(client):
    result = client.post("/api/auth/token", json={"token": "t-reviewer"})
    assert result.status_code == 200
    assert "HttpOnly" in result.headers.get_list("set-cookie")[0]
    me = client.get("/api/system/auth/me").json()
    assert me["read_only"] is True and "console:manage_users" not in me["permissions"]
    assert client.post("/api/auth/logout").status_code == 403
    csrf = client.cookies.get("fi_csrf")
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert client.get("/api/system/auth/me").status_code == 401
    assert client.get("/api/admin/users", headers=h("reviewer")).status_code == 403
    assert client.patch("/api/admin/connectors/nope", headers=h("reviewer"), json={"active": False}).status_code == 403
    assert client.get("/api/admin/users", headers=h("admin")).status_code == 200


def test_otp_is_one_time_rate_limited_and_attempts_persist(client, monkeypatch):
    from services.auth import sessions
    captured = []
    monkeypatch.setenv("AUTH_SMTP_HOST", "test.example")
    monkeypatch.setattr(sessions, "send_code", lambda email, code: captured.append(code))
    challenge = client.post("/api/auth/otp", json={"email": "alice@example.com"}).json()["challenge_id"]
    assert client.post("/api/auth/otp", json={"email": "alice@example.com"}).status_code == 429
    wrong = "000000" if captured[0] != "000000" else "000001"
    assert client.post("/api/auth/otp/verify", json={"challenge_id": challenge, "code": wrong}).status_code == 401
    assert client.post("/api/auth/otp/verify", json={"challenge_id": challenge, "code": captured[0]}).status_code == 200
    assert client.post("/api/auth/otp/verify", json={"challenge_id": challenge, "code": captured[0]}).status_code == 401


def test_documents_search_wiki_blob_and_readonly(client):
    assert client.post("/api/admin/knowledge", headers=h("reviewer"), json={"kind": "document", "title": "x", "text": "x"}).status_code == 403
    response = client.post("/api/admin/knowledge", headers=h("bob"), json={"kind": "document", "title": "Compute contract", "text": "Anthropic compute contract 500 megawatts."})
    assert response.status_code == 201, response.text
    kid = response.json()["id"]
    found = client.get("/api/admin/knowledge/search?q=Anthropic%20compute", headers=h()).json()
    assert found[0]["item_id"] == kid
    wiki = client.post("/api/admin/knowledge/compile-wiki", headers=h("bob"), json={"title": "Lab wiki", "document_ids": [kid]})
    assert wiki.status_code == 201 and kid in wiki.json()["text"]
    uploaded = client.post("/api/admin/knowledge/upload?filename=notes.txt&kind=file", headers=h("bob"), content=b"stored data")
    assert uploaded.status_code == 201
    download = client.get(f"/api/admin/knowledge/{uploaded.json()['id']}/download", headers=h())
    assert download.content == b"stored data" and download.headers["x-content-type-options"] == "nosniff"
    assert client.delete(f"/api/admin/knowledge/{kid}", headers=h("bob")).status_code == 200
    assert client.get("/api/admin/knowledge/search?q=Anthropic%20compute", headers=h()).json() == []


def test_reviewer_chat_and_invalid_resume(client):
    cid = chat(client, "reviewer")
    assert client.post(f"/api/conversations/{cid}/messages", headers=h("reviewer"), json={"request_id": "x", "resume": {"approved": True}}).status_code == 409
    assert client.get("/api/admin/config?kind=skill", headers=h("reviewer")).status_code == 200


async def test_real_agent_turn_streams_tools_and_persists_result(db, fake_llm, monkeypatch):
    from langgraph.checkpoint.memory import InMemorySaver

    from db.chat_models import ChatEvent, ChatMessage, ChatTurn, Conversation
    from services.agents_v2 import runner
    from services.auth import Principal, create_user
    from services.chat import execute
    from services.config import store
    from services.llm.providers import ProviderResponse
    from tests.helpers import seed_profiles

    monkeypatch.setenv("EMBED_BACKEND", "hash")
    seed_profiles(db)
    create_user(db, user_id="alice", email="alice@example.com", role="analyst", audiences=["investment"])
    store.propose(db, pack="frontier", kind="agent", key="orchestrator", status="active", body={
        "front": {"id": "orchestrator", "trust_tier": "analyst", "tools": ["list_tools"],
                  "model_role": "orchestrator", "max_tool_rounds": 3, "budget_usd": 1}, "text": "Research accurately."})
    db.add(Conversation(id="real-chat", user_id="alice", title="Research"))
    db.flush()
    db.add(ChatTurn(id="real-turn", conversation_id="real-chat", request_id="one"))
    db.commit()
    def scripted(req):
        if any(m["role"] == "tool" for m in req.messages):
            return ProviderResponse(content="Available research tools listed.", finish_reason="stop")
        return ProviderResponse(content="", finish_reason="tool_calls", tool_calls=[
            {"id": "call_list", "name": "list_tools", "args": {}}])
    fake_llm.script = scripted
    runner.set_checkpointer(InMemorySaver())
    try:
        await execute("real-turn", Principal("alice", "analyst", ("investment",)), "List the research tools")
    finally:
        runner.set_checkpointer(None)
    db.expire_all()
    assert db.get(ChatTurn, "real-turn").status == "completed"
    events = list(db.scalars(select(ChatEvent).where(ChatEvent.turn_id == "real-turn").order_by(ChatEvent.id)))
    assert events[0].event == "START" and events[-1].event == "END"
    progress = [e.data for e in events if e.event == "PROGRESS"]
    assert any(e["tool"] == "list_tools" and e["status"] == "running" for e in progress)
    assert any(e["status"] == "succeeded" for e in progress)
    message = db.scalar(select(ChatMessage).where(ChatMessage.conversation_id == "real-chat"))
    assert message.content == "Available research tools listed."
    assert message.result["steps"][0]["status"] == "succeeded"


def test_google_callback_checks_state_nonce_and_verified_account(client, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from api import session_auth
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://testserver/api/auth/google/callback")
    redirect = client.get("/api/auth/google", follow_redirects=False)
    assert redirect.status_code == 307
    params = parse_qs(urlsplit(redirect.headers["location"]).query)
    state, nonce = params["state"][0], params["nonce"][0]
    assert client.get("/api/auth/google/callback?state=wrong&code=x").status_code == 401
    class Exchange:
        status_code = 200
        def json(self):
            return {"id_token": "verified-by-mock"}
    class OAuthClient:
        def __init__(self, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def post(self, url, data):
            assert data["redirect_uri"] == "http://testserver/api/auth/google/callback"
            return Exchange()
    monkeypatch.setattr(session_auth.httpx, "AsyncClient", OAuthClient)
    monkeypatch.setattr(session_auth, "verify_google_token", lambda token: {
        "nonce": nonce, "email_verified": True, "email": "alice@example.com"})
    callback = client.get(f"/api/auth/google/callback?state={state}&code=one", follow_redirects=False)
    assert callback.status_code == 303 and callback.headers["location"] == "/auth/callback"
    assert client.get("/api/system/auth/me").json()["user_id"] == "alice"
    assert client.get(f"/api/auth/google/callback?state={state}&code=one").status_code == 401


def test_readonly_ceiling_applies_even_to_explicit_permission_grants():
    from services.auth import Principal
    from services.auth.permissions import permissions
    p = Principal("reviewer", "admin", read_only=True, scopes=("console:access", "console:manage_users", "console:manage_knowledge"))
    assert permissions(p) == {"console:access"}


async def test_conversation_pins_audience_and_replay_clock(db, monkeypatch):
    from datetime import datetime, timezone

    from db.chat_models import ChatTurn, Conversation
    from services.agents_v2 import runner
    from services.auth import Principal, create_user
    from services.chat import execute
    captured = {}
    create_user(db, user_id="lens", email="lens@example.com", role="analyst", audiences=["investment", "ai_team"], read_only=True)
    cutoff = datetime(2026, 10, 1, tzinfo=timezone.utc)
    db.add(Conversation(id="lens-chat", user_id="lens", audience="ai_team", as_of=cutoff))
    db.flush()
    db.add(ChatTurn(id="lens-turn", conversation_id="lens-chat", request_id="one"))
    db.commit()
    async def fake_agent(agent, message, **kwargs):
        captured.update(kwargs, message=message)
        return {"answer": "Trial assessment", "ev_ids": [], "interrupt": None}
    monkeypatch.setattr(runner, "run_agent", fake_agent)
    await execute("lens-turn", Principal("lens", "analyst", ("investment", "ai_team"), read_only=True), "Assess this release")
    assert captured["principal"].audiences == ("ai_team",)
    assert captured["principal"].read_only is True
    assert captured["clock"].is_replay and captured["clock"].as_of == cutoff
    assert "ai team: adoption" in captured["message"].lower()
