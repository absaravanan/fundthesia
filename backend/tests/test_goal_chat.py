"""/goal in chat: the goal API, and goal continuations running as their own chat turns."""
import os

import pytest
from sqlalchemy import select

os.environ.setdefault("BOOTSTRAP_ON_START", "0")


@pytest.fixture
def client(db, monkeypatch):
    from fastapi.testclient import TestClient

    from main import app
    from services.auth import create_user, issue_token
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "0")
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    for user in ("alice", "bob"):
        create_user(db, user_id=user, email=f"{user}@example.com", role="analyst", audiences=["investment"])
        issue_token(db, user, token=f"t-{user}")
    db.commit()
    with TestClient(app) as c:
        yield c


def h(user="alice"):
    return {"Authorization": f"Bearer t-{user}"}


def test_goal_api_set_control_and_ownership(client):
    cid = client.post("/api/conversations", headers=h(), json={"audience": "investment"}).json()["id"]
    assert client.get(f"/api/conversations/{cid}/goal", headers=h()).json() == {"goal": None}
    r = client.put(f"/api/conversations/{cid}/goal", headers=h(), json={
        "objective": "Size the funding gap", "done_when": ["gap sized with sources"], "checks": ["delegation"],
        "max_turns": 4})
    assert r.status_code == 200, r.text
    goal = r.json()["goal"]
    assert goal["status"] == "active" and goal["max_turns"] == 4 and goal["checks"] == ["delegation"]
    assert client.get(f"/api/conversations/{cid}", headers=h()).json()["goal"]["id"] == goal["id"]
    assert client.get(f"/api/conversations/{cid}/goal", headers=h("bob")).status_code == 404
    assert client.put(f"/api/conversations/{cid}/goal", headers=h(), json={"objective": "x", "checks": ["keywords"]}).status_code == 422
    assert client.post(f"/api/conversations/{cid}/goal", headers=h(), json={"action": "pause"}).json()["goal"]["status"] == "paused"
    assert client.post(f"/api/conversations/{cid}/goal", headers=h(), json={"action": "pause"}).status_code == 409
    assert client.post(f"/api/conversations/{cid}/goal", headers=h(), json={"action": "resume"}).json()["goal"]["status"] == "active"
    assert client.post(f"/api/conversations/{cid}/goal", headers=h(), json={"action": "clear"}).json()["goal"]["status"] == "abandoned"


async def test_goal_continuation_starts_a_new_chat_turn(db, monkeypatch):
    import services.chat as chat_service
    from db.chat_models import ChatEvent, ChatMessage, ChatTurn, Conversation
    from services.agents_v2 import goals, runner
    from services.auth import Principal, create_user

    create_user(db, user_id="gina", email="gina@example.com", role="analyst", audiences=["investment"])
    db.add(Conversation(id="goal-chat", user_id="gina", audience="investment"))
    db.flush()
    db.add(ChatTurn(id="goal-turn-1", conversation_id="goal-chat", request_id="one"))
    db.commit()
    goals.set_goal("goal-chat", "Size the funding gap", done_when=["gap sized"], user_id="gina", max_turns=3)
    captured, started = {}, []

    async def fake_agent(agent, message, **kwargs):
        captured.update(kwargs)
        return {"answer": "Progress so far.", "ev_ids": [], "interrupt": None, "run_id": "agr_goalchat1",
                "source_evidence_ids": ["ev-0000aaaa"], "plan": None, "goal_turn": goals.get("goal-chat")["id"]}

    async def record_start(turn_id, principal, message, resume=None):
        started.append((turn_id, message))

    monkeypatch.setattr(runner, "run_agent", fake_agent)
    monkeypatch.setattr(chat_service, "start", record_start)
    await chat_service.execute("goal-turn-1", Principal("gina", "analyst", ("investment",)), "Size the gap")

    assert captured["goal_loop"] is False
    db.expire_all()
    end = db.scalar(select(ChatEvent).where(ChatEvent.turn_id == "goal-turn-1", ChatEvent.event == "END"))
    assert end.data["next_turn"] and started and started[0][0] == end.data["next_turn"]
    assert started[0][1].startswith("[goal continuation 2/3]") and "gap sized" in started[0][1]
    nxt = db.get(ChatTurn, end.data["next_turn"])
    assert nxt.status == "running" and nxt.request_id.startswith("goal:")
    message = db.scalar(select(ChatMessage).where(ChatMessage.conversation_id == "goal-chat", ChatMessage.role == "assistant"))
    assert message.result["goal"]["turns_used"] == 1

    # A continuation turn's answer is labelled automatic; a paused goal starts nothing further.
    goals.control("goal-chat", "pause")
    started.clear()
    await chat_service.execute(nxt.id, Principal("gina", "analyst", ("investment",)), "[goal continuation 2/3] go")
    db.expire_all()
    latest = db.scalars(select(ChatMessage).where(ChatMessage.conversation_id == "goal-chat",
                                                  ChatMessage.role == "assistant").order_by(ChatMessage.created_at)).all()[-1]
    assert latest.result["automatic"] == "goal" and not started
