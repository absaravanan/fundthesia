"""Private caches, aggregate spending ceilings, memory and sandbox snapshots."""
import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from db.base import SessionLocal
from db.data_models import Evidence
from db.kg_models import Node
from db.llm_models import BlockCache, LLMCache, LLMCall
from db.types import now
from infra.workspace import workspace_scope
from services.agents_v2 import memory
from services.files.data_backend import DataBackend
from services.files.export_parquet import export, scoped_view
from services.llm import budget, cache
from services.llm.roles import ModelSettings
from services.workflow.engine import _cache_put, _input_key
from tests import test_workspace_storage as storage

world = storage.world


def test_derived_evidence_inherits_privacy_even_outside_a_workflow(world):
    from services.evidence import store
    _, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        parent = store.put(db, kind="tool_result", value={"confidential": 42}, producer="tool:private_research", available_at=now())
        child = store.put(db, kind="number", value=84, producer="feature:calculation", inputs=[parent.id])
        assert child.visibility == "private" and child.owner_id == "alice"
        with pytest.raises(store.EvidenceError, match="cannot become shared"):
            store.put(db, kind="number", value=84, producer="feature:calculation", inputs=[parent.id], visibility="workspace")
        db.commit()
        child_id = child.id
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(Evidence, child_id) is None


async def test_service_recovery_binds_private_owner_and_skips_revoked_permissions(world, fake_llm):
    from db.llm_models import HeldCall
    from db.session_models import WorkspaceMember
    from services.auth.service import workspace_service
    from services.llm import gateway
    from tests.helpers import seed_profiles
    from tests.test_planes_1_3_gaps import Out, P
    _, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        seed_profiles(db)
        budget.set_budget(db, scope="workflow", scope_key="private-work", cap_usd=1e-9, action="hold")
        db.commit()
    fake_llm.script = lambda req: {"label": "x", "score": 0.1}
    for user in ("alice", "bob"):
        with workspace_scope(a, user):
            result = await gateway.call("triage", P, {"text": f"{user} confidential question"}, schema=Out, ref={"workflow": "private-work"})
            assert result.reason == "budget_hold"
    with workspace_scope(a, "alice"), SessionLocal() as db:
        budget.set_budget(db, scope="workflow", scope_key="private-work", cap_usd=10, action="hold")
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
        member.role = "viewer"
        db.commit()
    with workspace_service(a), SessionLocal() as db:
        assert list(db.scalars(select(HeldCall))) == []
        assert await gateway.replay_held() == {"done": 1, "failed": 0, "still_held": 1}
    assert len(fake_llm.calls) == 1
    assert "alice confidential" in str(fake_llm.calls[0].messages)
    assert "bob confidential" not in str(fake_llm.calls[0].messages)
    for user, status in (("alice", "done"), ("bob", "held")):
        with workspace_scope(a, user), SessionLocal() as db:
            assert db.scalar(select(HeldCall)).status == status


def test_private_billing_details_are_hidden_but_workspace_caps_include_every_owner(world, monkeypatch):
    from db.llm_models import BudgetEvent, SpendReservation
    _, a, b = world
    monkeypatch.setattr(budget, "load_policy", lambda: {})
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(LLMCall(id="private-call", role="test", model="fake/model", prompt_ref="test@1", outcome="error",
                       error="Alice confidential research", workflow="research/monitor", cost_usd=2.))
        receipt = budget.reserve(db, estimate_usd=3., ref={"run_id": "alice-private-run"}, receipt="Alice secret receipt")
        run_cap = budget.set_budget(db, scope="run", scope_key="alice-private-run", cap_usd=5.)
        db.add(BudgetEvent(id="private-event", budget_id=run_cap.id, scope="run", scope_key="alice-private-run",
                           action="hold", spent_usd=3., cap_usd=5., ref={"secret": "private provenance"}))
        db.commit()
        rid = receipt.id
    with workspace_scope(a, "bob"), SessionLocal() as db:
        from db.auth_models import User
        from db.workspace import WorkspaceScopeError
        with pytest.raises(WorkspaceScopeError):
            db.execute(select(User, LLMCall.__table__.c.error))
        assert db.get(LLMCall, "private-call") is None
        assert db.get(SpendReservation, rid) is None
        assert db.get(BudgetEvent, "private-event") is None
        assert db.get(budget.Budget, run_cap.id) is None
        assert list(db.scalars(select(LLMCall))) == []
        cap = budget.set_budget(db, scope="global", period="total", cap_usd=4.5)
        assert budget.spent(db, cap) == 5.
        assert budget.check(db, {}).action == "skip_llm"
        totals = budget.total_spend(db)
        assert totals["liability_minor"] == totals["uncertain_minor"] == 300
        assert totals["entries"] == []
        db.commit()
    with workspace_scope(b, "alice"), SessionLocal() as db:
        cap = budget.set_budget(db, scope="global", period="total", cap_usd=4.5)
        assert budget.spent(db, cap) == 0.
        assert budget.total_spend(db)["liability_minor"] == 0


def test_identical_model_inputs_never_reuse_another_users_private_cache(world):
    _, a, b = world
    keys = {}
    blocks = {}
    for wid, user in ((a, "alice"), (a, "bob"), (b, "alice")):
        with workspace_scope(wid, user), SessionLocal() as db:
            key = cache.cache_key(ModelSettings(profile="test", model="fake/model"), "test@1", [{"role": "user", "content": "Private query"}])
            cache.put(db, key, role="test", model="fake/model", prompt_ref="test@1", response={"content": f"{wid}:{user}"}, usage={})
            db.commit()
            keys[(wid, user)] = key
            block = _input_key("test", 1, {"input": "same"}, {})
            blocks[(wid, user)] = block
            _cache_put(block, "test", 1, {"private": user}, "test-run")
            assert db.get(LLMCache, key).visibility == "private"
    assert len(set(keys.values())) == len(set(blocks.values())) == 3
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(LLMCache, keys[(a, "alice")]) is None
        assert db.get(BlockCache, blocks[(a, "alice")]) is None
        assert len(list(db.scalars(select(LLMCache)))) == 1
        assert len(list(db.scalars(select(BlockCache)))) == 1


def test_deployment_cap_respects_existing_lower_limits(monkeypatch):
    monkeypatch.setenv("DEPLOYMENT_CAP_EUR_MINOR", "5000")
    monkeypatch.delenv("TAKE_HOME_CAP_EUR_MINOR", raising=False)
    assert budget._deployment_cap_minor() == 5000
    monkeypatch.setenv("TAKE_HOME_CAP_EUR_MINOR", "2500")
    assert budget._deployment_cap_minor() == 2500
    monkeypatch.setenv("DEPLOYMENT_CAP_EUR_MINOR", "1000")
    assert budget._deployment_cap_minor() == 1000


def test_new_workspaces_cannot_multiply_deployment_spending_limit(world, monkeypatch):
    _, a, b = world
    monkeypatch.setattr(budget, "load_policy", lambda: {})
    with workspace_scope(a, "alice"), SessionLocal() as db:
        budget.reserve(db, estimate_usd=60., ref={})
        db.commit()
    with workspace_scope(b, "alice"), SessionLocal() as db:
        with pytest.raises(budget.BudgetError, match="total deployment"):
            budget.reserve(db, estimate_usd=30., ref={})
        db.rollback()
        row = budget.reserve(db, estimate_usd=20., ref={})
        db.commit()
        # A workspace can view only its own receipts, not another fund's liabilities.
        assert [r["id"] for r in budget.total_spend(db)["entries"]] == [row.id]


def test_policy_global_hard_caps_count_all_workspaces(world):
    _, a, b = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(LLMCall(id="cost-in-a", role="test", model="fake/model", prompt_ref="test@1", outcome="ok", cost_usd=6.))
        db.commit()
    with workspace_scope(b, "alice"), SessionLocal() as db:
        cap = budget.set_budget(db, scope="global", period="total", cap_usd=5.)
        cap.hard = True
        db.flush()
        assert budget.check(db, {}).action == "skip_llm"
        assert db.get(LLMCall, "cost-in-a") is None


def test_memory_is_workspace_and_owner_scoped_and_control_state_is_shared(world):
    _, a, b = world
    memory.initialize()
    for wid, user, value in ((a, "alice", "A secret"), (a, "bob", "B secret"), (b, "alice", "Other fund")):
        with workspace_scope(wid, user):
            memory.kv_put(("notes",), "same", {"text": value})
            memory.set_prefs(user, language=value)
    for wid, user, value in ((a, "alice", "A secret"), (a, "bob", "B secret"), (b, "alice", "Other fund")):
        with workspace_scope(wid, user):
            assert memory.kv_get(("notes",), "same")["text"] == value
            assert memory.get_prefs(user)["language"] == value
    with workspace_scope(a, "alice"):
        memory.pause_agent("research", "workspace pause")
        with pytest.raises(PermissionError):
            memory.get_prefs("bob")
    with workspace_scope(a, "bob"):
        assert memory.is_paused("research")
    with workspace_scope(b, "alice"):
        assert not memory.is_paused("research")


def test_parquet_export_and_sandbox_mount_never_mix_workspaces_or_private_quotes(world, tmp_path):
    _, a, b = world
    cutoff = now() + timedelta(days=1)
    for wid, user, value in ((a, "alice", "Alice research"), (a, "bob", "Bob research"), (b, "alice", "Other fund")):
        with workspace_scope(wid, user), SessionLocal() as db:
            if db.get(Node, "org:same") is None:
                db.add(Node(id="org:same", kind="org", name="Shared organization", pack="research"))
            db.add(Evidence(id=f"private-{wid}-{user}", kind="tool_result", value=value, producer="tool:test",
                            available_at=now(), meta={"pack": "research"}, visibility="private", owner_id=user))
            db.commit()
            assert export(tmp_path, ["kg_nodes", "evidence"], pack="research", as_of=cutoff) == {"kg_nodes": 1, "evidence": 1}
    import duckdb
    with workspace_scope(a, "bob"):
        mount = scoped_view(tmp_path, tmp_path / "mounted", packs=["research"], as_of=cutoff)
        manifests = list(tmp_path.rglob("manifest.json"))
        assert len(manifests) == 6
        files = list(mount.rglob("part-0.parquet"))
        assert len(files) == 2
        with duckdb.connect() as con:
            values = [row for p in files for row in con.execute("SELECT * FROM read_parquet(?)", [str(p)]).fetchall()]
        serialized = json.dumps(values, default=str)
        assert "Bob research" in serialized and "Alice research" not in serialized and "Other fund" not in serialized
        backend = DataBackend(as_of=cutoff, reader=True, data_root=tmp_path, packs=["research"], user_id="bob")
        # Imported snapshots without ownership manifests are not eligible.
        legacy = tmp_path / "tables" / "legacy"
        legacy.mkdir(parents=True)
        (legacy / "manifest.json").write_text(json.dumps({"packs": ["research"], "as_of": cutoff.isoformat(), "files": {}}))
        assert all("legacy" not in path for path in backend._tree("/data/tables"))
    with workspace_scope(b, "alice"), pytest.raises(PermissionError):
        backend._tree("/data")
