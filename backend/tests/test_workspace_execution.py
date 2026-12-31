"""Queued jobs retain fund/configuration context and revalidate current grants."""
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from db.base import SessionLocal
from db.session_models import WorkspaceMember
from db.workflow_models import WorkflowRun
from db.workspace_models import Workspace
from infra.jobs import runtime
from infra.jobs.execution import EXECUTION_KWARG, bind_execution, capture_execution
from infra.jobs.policy import PermanentJobError
from infra.workspace import current_scope, workspace_scope
from services.config import store
from services.workflow import unit_ledger
from tests import test_workspace_storage as storage
from tests.helpers import prompt_body

world = storage.world


async def test_promotions_do_not_expand_authority_of_nested_or_queued_work(world):
    from infra.workspace import WorkspaceAuthority, principal_scoped
    from services.agents_v2.tools.base import ToolContext
    from services.auth import SYSTEM, Principal
    from services.auth.service import execution_principal
    from services.workflow.clock import Clock
    _, a, _ = world
    original = Principal("bob", "analyst", audiences=("investment",), scopes=("pack:research",), workspace_id=a)

    @principal_scoped
    async def child(*, principal=SYSTEM):
        return principal

    @principal_scoped
    async def tool_child(ctx):
        return ctx.principal

    with workspace_scope(a, "bob", authority=WorkspaceAuthority.for_principal(original)):
        envelope = capture_execution()
        assert envelope["role"] == "analyst" and envelope["scopes"] == ["pack:research"]
        nested = await child()
        assert nested.role == "analyst" and nested.scopes == ("pack:research",)
        promoted = Principal("bob", "admin", audiences=("investment", "ops"), scopes=("pack:*",), workspace_id=a)
        nested = await child(principal=promoted)
        assert nested == original
        ctx = ToolContext(clock=Clock.live(), principal=promoted)
        assert await tool_child(ctx) == original
        assert ctx.principal == promoted  # bounding does not mutate the caller
    with bind_execution(envelope):
        restored = execution_principal()
        assert restored.role == "analyst" and restored.scopes == ("pack:research",)
        assert capture_execution()["role"] == "analyst"


async def test_nested_agent_default_inherits_the_current_actor_and_workspace_instead_of_system(world):
    from infra.workspace import principal_scoped
    from services.auth import SYSTEM
    _, a, _ = world

    @principal_scoped
    async def child(*, principal=SYSTEM):
        return principal, current_scope()

    with workspace_scope(a, "alice"):
        principal, scope = await child()
        assert principal.user_id == "alice" and principal.workspace_id == a
        assert principal.role == "admin" and scope.user_id == "alice"
    with workspace_scope(a, "alice"), SessionLocal() as db:
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
        member.role, member.read_only = "viewer", True
        db.commit()
    with workspace_scope(a, "bob"):
        principal, scope = await child()
        assert principal.user_id == "bob" and principal.role == "viewer" and principal.read_only
        assert scope.workspace_id == a
    with workspace_scope(a), pytest.raises(PermissionError, match="explicit service principal"):
        await child()


def test_queue_envelope_pins_configuration_and_preserves_scope_on_worker_reuse(world):
    _, a, b = world
    envelopes = {}
    for wid, text in ((a, "A original"), (b, "B original")):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            store.propose(db, pack="research", kind="prompt", key="summary", body=prompt_body("summary", 1, text, "Research"), status="active")
            db.commit()
            envelopes[wid] = capture_execution()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        store.propose(db, pack="research", kind="prompt", key="summary", body=prompt_body("summary", 2, "A replacement", "Research"), status="active")
        db.commit()
    # Executing A from a process currently bound to B must restore B afterward.
    with workspace_scope(b, "bob"):
        for wid, text in ((a, "A original"), (b, "B original")):
            with bind_execution(envelopes[wid]), SessionLocal() as db:
                assert current_scope().workspace_id == wid
                assert current_scope().user_id == "alice"
                assert current_scope().configuration_revision == 1
                assert text in store.ConfigView(db, "research").body("prompt", "summary")["text"]
            assert current_scope().workspace_id == b
            assert current_scope().user_id == "bob"


def test_queued_work_rejects_membership_removal_demotion_archive_and_tampering(world):
    _, a, b = world
    with workspace_scope(a, "bob"):
        bob = capture_execution()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
        member.role = "viewer"
        db.commit()
    with pytest.raises(PermanentJobError, match="permissions changed"), bind_execution(bob):
        pytest.fail("demoted actor executed")
    with SessionLocal() as db:
        db.execute(delete(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
        db.commit()
    with pytest.raises(PermanentJobError, match="no longer has"), bind_execution(bob):
        pytest.fail("removed member executed")
    with workspace_scope(b, "alice"):
        envelope = capture_execution()
    with SessionLocal() as db:
        db.get(Workspace, b).status = "archived"
        db.commit()
    with pytest.raises(PermanentJobError, match="runtime is unavailable"), bind_execution(envelope):
        pytest.fail("archived workspace executed")
    with pytest.raises(PermanentJobError), bind_execution({**envelope, "version": 99}):
        pytest.fail("invalid envelope executed")


async def test_defer_injects_trusted_context_and_worker_idempotency_is_workspace_local(world, monkeypatch):
    _, a, b = world
    sent = []

    class Queue:
        name = "test.workspace.queue"

        def configure(self, **options):
            self.options = options
            return self

        async def defer_async(self, **kwargs):
            sent.append((dict(self.options), kwargs))
            return len(sent)

    async def opened():
        return None

    monkeypatch.setattr(runtime, "ensure_open", opened)
    queue = Queue()
    for wid in (a, b):
        with workspace_scope(wid, "alice"):
            await runtime.defer(queue, key="same", idempotency_key="same", queueing_lock="same", **{EXECUTION_KWARG: {"workspace_id": "forged"}})
    assert sent[0][0]["queueing_lock"] != sent[1][0]["queueing_lock"]
    assert [kwargs[EXECUTION_KWARG]["workspace_id"] for _, kwargs in sent] == [a, b]
    calls = []

    @runtime.platform_task(name="test.workspace.idempotency")
    async def task(*, key):
        calls.append(current_scope().workspace_id)
        return {"workspace": current_scope().workspace_id}

    context = SimpleNamespace(job=SimpleNamespace(attempts=0, id=1))
    for _, kwargs in sent:
        assert (await task.func(context, **dict(kwargs)))["workspace"] == kwargs[EXECUTION_KWARG]["workspace_id"]
        assert (await task.func(context, **dict(kwargs)))["skipped"] == "idempotent"
    assert calls == [a, b]


def test_workflow_ids_unit_leases_and_resumption_cannot_cross_workspace(world):
    _, a, b = world
    for wid in (a, b):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            db.add(WorkflowRun(id="same-run", preset="research/run@1", fingerprint=wid))
            db.flush()
            assert unit_ledger.claim(db, unit_kind="item", unit_ids=["same-item"], step="extract", run_id="same-run") == ["same-item"]
            db.commit()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        unit_ledger.invalidate(db, unit_kind="item", unit_id="same-item")
        db.get(WorkflowRun, "same-run").status = "cancelled"
        db.commit()
    with workspace_scope(b, "alice"), SessionLocal() as db:
        assert db.get(WorkflowRun, "same-run").status == "queued"
        assert unit_ledger.status_of(db, "item", "same-item", "extract") == "running"


def test_audit_chains_are_workspace_owned_and_private_arguments_stay_with_actor(world):
    from db.config_models import AuditLog
    from services import audit
    _, a, b = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        private = audit.record(db, actor="user:alice", action="op:research", detail={"private_query": "Alice strategy"})
        shared = audit.record(db, actor="user:alice", action="insight.publish", detail={"publisher": "alice"})
        private_id, shared_id = private.id, shared.id
        db.commit()
        assert audit.verify_chain(db) == (True, None)
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(AuditLog, private_id) is None
        assert db.get(AuditLog, shared_id).action == "insight.publish"
        assert audit.verify_chain(db) == (True, None)
        assert all("private_query" not in row.detail for row in db.scalars(select(AuditLog)))
    with workspace_scope(b, "alice"), SessionLocal() as db:
        assert db.get(AuditLog, private_id) is None
        assert db.get(AuditLog, shared_id) is None
        audit.record(db, actor="user:alice", action="op:research", detail={"private_query": "Other fund strategy"})
        db.commit()
        assert audit.verify_chain(db) == (True, None)


async def test_trusted_workspace_service_is_separate_from_humans_and_cannot_be_forged(world):
    from db.chat_models import Conversation
    from infra.workspace import principal_scoped
    from services.auth import SYSTEM, Principal
    from services.auth.service import SERVICE_USER_ID, execution_principal, workspace_service
    _, a, b = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(Conversation(id="human-private", user_id="alice", title="Private fund strategy"))
        db.commit()
    with workspace_scope(a, SERVICE_USER_ID):
        with pytest.raises(PermissionError):
            execution_principal()
        with pytest.raises(PermanentJobError, match="untrusted"):
            capture_execution()

    @principal_scoped
    async def nested(*, principal=SYSTEM):
        return principal

    with workspace_scope(a, "bob"):
        assert (await nested(principal=SYSTEM)).user_id == "bob"
        with pytest.raises(PermissionError, match="trusted context"):
            await nested(principal=Principal(SERVICE_USER_ID, "admin", workspace_id=a))
    with workspace_scope(b, "alice"):
        with workspace_service(a) as principal:
            assert principal.user_id == SERVICE_USER_ID and principal.role == "operator"
            assert principal.workspace_id == a and principal.audiences == ("general",)
            assert (await nested()).user_id == SERVICE_USER_ID
            with SessionLocal() as db:
                assert db.get(Conversation, "human-private") is None
                assert list(db.scalars(select(Conversation))) == []
            envelope = capture_execution()
        assert current_scope().workspace_id == b and current_scope().user_id == "alice"
        with bind_execution(envelope):
            assert execution_principal().user_id == SERVICE_USER_ID
            assert current_scope().configuration_revision == 1
            with SessionLocal() as db:
                assert db.get(Conversation, "human-private") is None
        assert current_scope().workspace_id == b
    forged = {**envelope}
    forged.pop("execution_kind")
    with pytest.raises(PermanentJobError, match="untrusted"), bind_execution(forged):
        pytest.fail("forged service envelope executed")


async def test_periodic_sweeps_are_workspace_pinned_and_domain_jobs_are_opt_in(world, monkeypatch):
    import asyncio

    from infra.jobs import periodic
    from services.auth.service import SERVICE_USER_ID, execution_principal
    _, a, b = world
    monkeypatch.setattr(periodic, "active_workspace_ids", lambda: [a, b])
    calls = []

    @periodic.workspace_periodic("ops.outbox")
    async def maintenance(timestamp):
        first = current_scope()
        await asyncio.sleep(0)
        assert current_scope() == first
        assert first.user_id == SERVICE_USER_ID and first.configuration_revision == 1
        assert execution_principal().workspace_id == first.workspace_id
        calls.append(first.workspace_id)
        return {"processed": timestamp}

    with workspace_scope("frontier", "unrelated-caller"):
        result = await maintenance(10)
        assert current_scope().user_id == "unrelated-caller"
    assert set(calls) == {a, b}
    assert set(result["workspaces"]) == {a, b}

    @periodic.workspace_periodic("ingest.discovery_daily")
    async def domain_collector(timestamp):
        pytest.fail("generic workspace implicitly ran Frontier discovery")

    assert await domain_collector(10) == {"workspaces": {}}

    @periodic.workspace_periodic("ops.outbox")
    async def isolated_failure(timestamp):
        if current_scope().workspace_id == a:
            raise RuntimeError("failed A")
        calls.append("B survived")
        return {}

    with pytest.raises(ExceptionGroup):
        await isolated_failure(10)
    assert "B survived" in calls


async def test_agent_resume_uses_its_original_configuration_and_new_turns_adopt_changes(world):
    from infra.workspace import principal_scoped
    from services.agents_v2.configuration import pinned_configuration
    from services.auth.service import execution_principal
    from services.auth.threads import ThreadAccessDenied
    from services.workspaces import activate, active_config, propose
    _, a, b = world

    @principal_scoped
    @pinned_configuration()
    async def turn(agent_id, message, *, thread_id, principal, pack=None):
        with SessionLocal() as db:
            return current_scope(), store.ConfigView(db, pack).body("prompt", "summary")["text"]

    @principal_scoped
    @pinned_configuration(resume=True)
    async def resume(agent_id, thread_id, answer, *, principal, pack=None):
        with SessionLocal() as db:
            return current_scope(), store.ConfigView(db, pack).body("prompt", "summary")["text"]

    with workspace_scope(a, "alice"), SessionLocal() as db:
        store.propose(db, pack="research", kind="prompt", key="summary", body=prompt_body("summary", 1, "Original instructions", "Research"), status="active")
        db.commit()
        principal = execution_principal()
    with workspace_scope(a, "alice"):
        scope, text = await turn("research_assistant", "first", thread_id="pinned-thread", principal=principal)
        assert scope.configuration_revision == 1 and "Original instructions" in text
    with workspace_scope(a, "alice"), SessionLocal() as db:
        store.propose(db, pack="research", kind="prompt", key="summary", body=prompt_body("summary", 2, "Changed instructions", "Research"), status="active")
        workspace = db.get(Workspace, a)
        body = dict(active_config(db, workspace).body)
        body["audiences"] = [{"id": "general", "name": "Changed general"}]
        revision = propose(db, workspace=workspace, body=body, based_on=1, actor="alice")
        activate(db, workspace=workspace, revision=revision.version, expected_version=1, actor="alice")
        db.commit()
    with workspace_scope(a, "alice"):
        scope, text = await resume("research_assistant", "pinned-thread", "approve", principal=principal)
        assert scope.configuration_revision == 1 and "Original instructions" in text
        with pytest.raises(ThreadAccessDenied, match="does not match"):
            await resume("another_agent", "pinned-thread", "approve", principal=principal)
        scope, text = await turn("research_assistant", "next", thread_id="pinned-thread", principal=principal)
        assert scope.configuration_revision == 2 and "Changed instructions" in text
    with workspace_scope(b, "alice"):
        other = execution_principal()
        with pytest.raises(ThreadAccessDenied):
            await resume("research_assistant", "pinned-thread", "approve", principal=other)


def test_tool_scope_uses_workspace_roles_and_configured_default_pack(world):
    from db.auth_models import User
    from services.agents_v2.policy import Denied
    from services.agents_v2.scope import allowed_pack, check
    from services.agents_v2.tools.base import ToolContext
    from services.auth.service import execution_principal
    from services.workflow.clock import Clock
    _, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
        member.role = "analyst"
        # A workspace grant is independent of the global identity role.
        db.get(User, "bob").role = "viewer"
        db.commit()
    with workspace_scope(a, "bob"):
        principal = execution_principal()
        assert principal.role == "analyst"
        assert allowed_pack(principal, "research") and allowed_pack(principal, "another_catalog")
        from dataclasses import replace
        assert not allowed_pack(replace(principal, scopes=("pack:research",)), "frontier")
        ctx = ToolContext(clock=Clock.live(), principal=principal, pack="research", tier="analyst")
        check(ctx, {"audience": "general"})
    with workspace_scope(a, "alice"), SessionLocal() as db:
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
        member.role = "viewer"
        db.commit()
    with workspace_scope(a, "bob"), pytest.raises(Denied, match="role changed"):
        check(ctx, {})


def test_job_results_and_dead_letters_are_actor_private_and_keys_do_not_collide(world):
    from db.platform_models import DeadLetter, JobIdempotency
    from infra.jobs.runtime import _idempotency_done, _idempotency_record, record_dead_letter
    _, a, b = world
    with workspace_scope(a, "alice"):
        _idempotency_record("same-request", "private.research", {"answer": "Alice private result"}, None)
        private_id = record_dead_letter(source_kind="job", source_ref="private.research", payload={"query": "Alice private query"}, error="Private failure")
        assert _idempotency_done("same-request")["result"] == {"answer": "Alice private result"}
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert _idempotency_done("same-request") is None
        assert db.get(DeadLetter, private_id) is None
        assert list(db.scalars(select(DeadLetter))) == []
        assert list(db.scalars(select(JobIdempotency))) == []
        _idempotency_record("same-request", "private.research", {"answer": "Bob private result"}, None)
        assert _idempotency_done("same-request")["result"] == {"answer": "Bob private result"}
    with workspace_scope(a, "alice"):
        assert _idempotency_done("same-request")["result"] == {"answer": "Alice private result"}
    with workspace_scope(b, "alice"):
        assert _idempotency_done("same-request") is None
    # A preserved pre-migration key cannot silently cause a repeat side effect
    # merely because its result was quarantined during ownership migration.
    with workspace_scope(a), SessionLocal() as db:
        db.add(JobIdempotency(key="old-request", task_name="legacy", result={"private": "unknown owner"}))
        db.commit()
    with workspace_scope(a, "alice"), pytest.raises(PermanentJobError, match="legacy idempotency"):
        _idempotency_done("old-request")


async def test_http_queue_capture_does_not_gain_a_mid_request_promotion(world, monkeypatch):
    from db.workflow_models import WorkflowRun
    from tests.test_workspace_storage import h

    client, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
        member.role, member.permissions = "operator", ["pack:research"]
        db.add(WorkflowRun(id="authority-resume", preset="research/audit@1", fingerprint="authority", status="interrupted"))
        db.commit()
    captured = []

    async def promote_before_enqueue(task, **kwargs):
        # Another administrator's promotion commits after request authorization
        # but before the queued execution envelope is captured.
        with SessionLocal() as db:
            member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
            member.role, member.permissions = "admin", ["pack:*"]
            db.commit()
        captured.append(capture_execution())
        return 42

    monkeypatch.setattr(runtime, "defer", promote_before_enqueue)
    response = client.post(f"/api/workspaces/{a}/system/runs/authority-resume/resume", headers=h("bob"))
    assert response.status_code == 200, response.text
    assert captured[0]["role"] == "operator"
    assert captured[0]["scopes"] == ["pack:research"]


async def test_postgres_checkpoint_survives_abrupt_exit_without_repeating_completed_steps(world):
    import json
    import subprocess
    import sys

    from db.types import new_id
    from db.workflow_models import StepRun
    from services.workflow import engine

    _, a, _ = world
    rid = new_id("checkpoint_crash")
    # A separate process exits immediately inside step two, without closing its
    # checkpointer or allowing pending async writes to drain on loop teardown.
    producer = '''
import asyncio, os, sys
import main
from infra.workspace import workspace_scope
from services.workflow import engine
from services.workflow.step import get_step
def first(ctx, inp): return [[{"completed": "first"}]]
def crash(ctx, inp): os._exit(73)
get_step("core.passthrough").fn = first
get_step("core.flatten").fn = crash
body = {"name": "checkpoint_crash", "caps": {"budget_usd": .01}, "steps": [
    {"id": "first", "block": "core.passthrough"},
    {"id": "second", "block": "core.flatten", "input_from": "first"}]}
with workspace_scope(sys.argv[1], "alice"):
    asyncio.run(engine.run_preset("research", "checkpoint_crash", run_id=sys.argv[2], preset_body=body))
'''
    child = subprocess.run([sys.executable, "-c", producer, a, rid], capture_output=True, text=True, timeout=30)
    assert child.returncode == 73, child.stderr
    with workspace_scope(a, "alice"):
        result = await engine.resume_run(rid)
        assert result["status"] == "succeeded"
        assert result["output"] == {"second": [{"completed": "first"}]}, json.dumps(result)
        with SessionLocal() as db:
            first_attempts = list(db.scalars(select(StepRun).where(StepRun.run_id == rid, StepRun.step == "first")))
            assert len(first_attempts) == 1
            assert first_attempts[0].status == "succeeded"
            second_attempts = list(db.scalars(select(StepRun).where(StepRun.run_id == rid, StepRun.step == "second")
                                             .order_by(StepRun.started_at)))
            assert [attempt.status for attempt in second_attempts] == ["interrupted", "succeeded"]
            assert second_attempts[0].ended_at is not None
