"""Signed ingestion and startup maintenance retain explicit workspace ownership."""
import hashlib
import hmac
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from db.base import SessionLocal
from db.chat_models import ChatEvent, ChatMessage, ChatTurn, Conversation
from db.data_models import PushDelivery, WebSubSubscription
from db.platform_models import Connection
from infra import push
from infra.connectors.secrets import merge_encrypted
from infra.jobs.execution import capture_execution
from infra.workspace import current_scope, workspace_scope
from services.auth.service import SERVICE_USER_ID
from tests import test_workspace_storage as storage

world = storage.world


def test_signed_callbacks_use_workspace_secrets_and_qualified_jobs(world, monkeypatch):
    client, a, b = world
    topic = "https://shared.example/feed"
    queued = []

    async def enqueue(connection_id):
        queued.append((connection_id, capture_execution()))

    monkeypatch.setattr(push, "enqueue_sync", enqueue)
    for wid, secret in ((a, "secret-a"), (b, "secret-b")):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            db.add(WebSubSubscription(topic=topic, hub="https://hub.example", connection_id=f"rss-{wid}", secret=secret))
            db.add(Connection(connection_id=f"hf-{wid}", connector_type="huggingface", category="source", name="Workspace HF",
                              slug="hf", config={"authors": ["same-org"]}, secrets=merge_encrypted({}, {"webhook_secret": secret})))
            db.commit()
    body = b"same payload"
    signature = "sha256=" + hmac.new(b"secret-a", body, hashlib.sha256).hexdigest()
    def path(wid):
        return f"/api/workspaces/{wid}/system/push/websub"
    assert client.post(path(b), params={"topic": topic}, content=body, headers={"x-hub-signature-256": signature}).status_code == 403
    assert client.post(path(a), params={"topic": topic}, content=body, headers={"x-hub-signature-256": signature}).status_code == 202
    assert client.post(path(a), params={"topic": topic}, content=body, headers={"x-hub-signature-256": signature}).json()["duplicate"]
    signature_b = "sha256=" + hmac.new(b"secret-b", body, hashlib.sha256).hexdigest()
    assert client.post(path(b), params={"topic": topic}, content=body, headers={"x-hub-signature-256": signature_b}).status_code == 202
    for wid in (a, b):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            assert len(list(db.scalars(select(PushDelivery)))) == 1
    assert {e["workspace_id"] for _, e in queued} == {a, b}
    assert all(e["user_id"] == SERVICE_USER_ID and e["execution_kind"] == "service" for _, e in queued)
    assert client.post(path(a), params={"topic": topic}, headers={"x-workspace-id": b}).status_code == 400
    params = {"hub.mode": "subscribe", "hub.topic": topic, "hub.challenge": "challenge"}
    assert client.get(path(a), params=params).status_code == 403
    params["verification"] = push.verification_token("secret-a", topic)
    assert client.get(path(a), params=params).text == "challenge"
    assert client.get(path(b), params=params).status_code == 403
    with workspace_scope(a):
        callback = push.callback_url(topic, secret="secret-a")
    assert urlparse(callback).path == path(a)
    assert parse_qs(urlparse(callback).query)["verification"] == [params["verification"]]
    hf = f"/api/workspaces/{a}/system/push/hf"
    payload = {"repo": {"name": "same-org/model"}, "event": "repo.update"}
    assert client.post(hf, params={"connection_id": f"hf-{b}"}, json=payload, headers={"x-webhook-secret": "secret-b"}).status_code == 404
    assert client.post(hf, params={"connection_id": f"hf-{a}"}, json=payload, headers={"x-webhook-secret": "secret-b"}).status_code == 403
    assert client.post(hf, params={"connection_id": f"hf-{a}"}, json=payload, headers={"x-webhook-secret": "secret-a"}).status_code == 202
    assert client.post(hf, params={"connection_id": f"hf-{a}"}, json={"repo": {"name": "other-org/model"}}, headers={"x-webhook-secret": "secret-a"}).status_code == 404


def test_startup_recovery_visits_each_workspace_and_writes_as_chat_owner(world):
    from services.chat import interrupt_orphans
    _, a, b = world
    for wid in (a, b):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            db.add(Conversation(id=f"chat-{wid}", user_id="alice", title="Private"))
            db.flush()
            db.add(ChatTurn(id=f"turn-{wid}", conversation_id=f"chat-{wid}", request_id="one"))
            db.commit()
    with workspace_scope("frontier", "unrelated"):
        interrupt_orphans()
        assert current_scope().user_id == "unrelated"
    for wid in (a, b):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            assert db.get(ChatTurn, f"turn-{wid}").status == "interrupted"
            assert len(list(db.scalars(select(ChatMessage)))) == 1
            assert list(db.scalars(select(ChatEvent.event))) == ["END"]
        with workspace_scope(wid, "bob"), SessionLocal() as db:
            assert db.get(ChatTurn, f"turn-{wid}") is None
            assert list(db.scalars(select(ChatMessage))) == []


async def test_schedule_worker_revalidates_human_before_using_workspace_service(world, monkeypatch):
    from types import SimpleNamespace

    from db.session_models import WorkspaceMember
    from infra.jobs.execution import EXECUTION_KWARG
    from infra.jobs.policy import PermanentJobError
    from infra.scheduler import tasks
    _, a, _ = world
    with workspace_scope(a, "alice"):
        envelope = capture_execution()
    observed = []

    async def execute(context, **kwargs):
        observed.append(current_scope())
        return {"ok": True}

    monkeypatch.setattr(tasks, "_execute_schedule_run", execute)
    args = {EXECUTION_KWARG: envelope}
    assert await tasks.execute_schedule_run.func(SimpleNamespace(), run_id="r", **args) == {"ok": True}
    assert observed[0].user_id == SERVICE_USER_ID and observed[0].workspace_id == a
    with SessionLocal() as db:
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "alice"))
        db.delete(member)
        db.commit()
    with pytest.raises(PermanentJobError, match="no longer has"):
        await tasks.execute_schedule_run.func(SimpleNamespace(), run_id="r", **args)
    assert len(observed) == 1
