"""Workspace operating settings affect actual spending and source retention."""
from copy import deepcopy
from datetime import timedelta

from db.base import SessionLocal
from db.llm_models import LLMCall
from db.platform_models import Connection, RawItem
from db.types import now
from db.workspace_models import Workspace
from infra.workspace import workspace_scope
from services.llm import budget
from services.workspaces import activate, active_config, propose
from tests import test_workspace_storage as storage

world = storage.world


def configure(db, wid, **operations):
    workspace = db.get(Workspace, wid)
    body = deepcopy(active_config(db, workspace).body)
    body["operations"].update(operations)
    revision = propose(db, workspace=workspace, body=body, based_on=workspace.active_revision, actor="alice")
    activate(db, workspace=workspace, revision=revision.version, expected_version=workspace.active_revision, actor="alice")
    db.commit()


def test_monthly_workspace_settings_cap_counts_calls_and_pending_reservations(world):
    _, a, b = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        configure(db, a, monthly_budget_usd=1.)
        db.add(LLMCall(id="spent-a", role="test", model="fake/model", prompt_ref="test@1", outcome="ok", cost_usd=.75))
        db.commit()
        assert budget.check(db, {}, .3).action == "skip_llm"
        budget.reserve(db, estimate_usd=.1, ref={"run_id": "private-run"})
        db.commit()
        assert budget.check(db, {}, .2).action == "skip_llm"
        projection = next(row for row in budget.burn(db)["budgets"] if row["period"] == "month" and row["cap_usd"] == 1.)
        assert projection["spent_usd"] == .85
    with workspace_scope(b, "alice"), SessionLocal() as db:
        configure(db, b, monthly_budget_usd=10.)
        assert budget.check(db, {}, 2.).action is None
        assert db.get(LLMCall, "spent-a") is None
    # A changed ceiling governs already pinned work; old settings cannot evade it.
    with workspace_scope(a, "alice"), SessionLocal() as db:
        configure(db, a, monthly_budget_usd=.8)
    with workspace_scope(a, "alice", configuration_revision=1), SessionLocal() as db:
        assert budget.check(db, {}, .01).action == "skip_llm"


def test_source_retention_uses_workspace_settings_and_cannot_delete_another_workspace(world):
    from services.ops.compliance import apply_retention
    _, a, b = world
    at = now()
    for wid, days in ((a, 7), (b, 90)):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            configure(db, wid, retention_days=days)
            db.add(Connection(connection_id=f"conn-{wid}", connector_type="rss", category="source", name="News", slug="news"))
            db.flush()
            db.add(RawItem(raw_id=f"raw-{wid}", connection_id=f"conn-{wid}", stream="items", external_id="one",
                           content_hash="hash", payload={"text": "saved source"}, fetched_at=at - timedelta(days=30)))
            db.commit()
    with workspace_scope(a, "alice"):
        assert apply_retention(now=at)["raw_items"] == 1
    with workspace_scope(b, "alice"), SessionLocal() as db:
        assert db.get(RawItem, f"raw-{b}") is not None
        assert apply_retention(now=at)["raw_items"] == 0
