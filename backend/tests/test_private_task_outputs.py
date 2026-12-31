"""Personal background research must not become shared through derived UI routes."""
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.orm import aliased

from db.background_models import BackgroundTask
from db.base import SessionLocal
from db.insight_models import Debate, DecisionLog, FollowUp, Insight, Product
from db.types import now
from db.workflow_models import StepRun, WorkflowRun
from db.workspace import WorkspaceScopeError
from infra.workspace import workspace_scope
from tests import test_workspace_storage as storage
from tests.test_workspace_storage import h

world = storage.world


def seed(world, *, legacy=False):
    _, workspace, _ = world
    with workspace_scope(workspace, "alice"), SessionLocal() as db:
        db.add(BackgroundTask(id="private-task", kind="workflow", target="research/deep_dive",
                              spawned_by="user:alice", user_id="alice", status="failed"))
        db.commit()
        params = {"__preset_body__": {"name": "deep_dive", "steps": [{"id": "memo", "block": "memo"}]}}
        if not legacy:
            params["background_task_id"] = "private-task"
        for rid, values in (("private-run", params), ("shared-run", {})):
            db.add(WorkflowRun(id=rid, preset="research/deep_dive@0", fingerprint=rid, params=values, status="failed"))
        db.flush()
        db.get(BackgroundTask, "private-task").workflow_run_id = "private-run"
        db.add(StepRun(id="private-step", run_id="private-run", step="memo", kind="deterministic",
                       status="failed", detail={"question": "Synthetic private research question"}))
        for pid, rid in (("private-memo", "private-run"), ("shared-report", "shared-run")):
            db.add(Product(id=pid, run_id=rid, kind="memo", key=pid, title=pid, body="Synthetic research", status="blocked"))
        db.commit()


@pytest.mark.parametrize("legacy", [False, True])
def test_private_task_runs_steps_reports_and_exports_stay_owner_only(world, legacy):
    seed(world, legacy=legacy)
    client, a, b = world
    root = f"/api/workspaces/{a}"
    for path in ("/system/tasks/private-task", "/system/runs/private-run", "/intel/reports/private-memo", "/intel/reports/private-memo/markdown"):
        assert client.get(root + path, headers=h()).status_code == 200, path
        assert client.get(root + path, headers=h("bob")).status_code == 404, path
        assert client.get(f"/api/workspaces/{b}" + path, headers=h()).status_code == 404, path
    assert "private-run" not in {r["id"] for r in client.get(root + "/system/runs", headers=h("bob")).json()}
    assert {r["id"] for r in client.get(root + "/intel/reports", headers=h("bob")).json()} == {"shared-report"}
    assert client.get(root + "/intel/reports/private-memo", headers=h()).json()["visibility"] == "private"
    assert "Visibility: Private" in client.get(root + "/intel/reports/private-memo/markdown", headers=h()).text
    assert client.get(root + "/intel/reports/shared-report", headers=h("bob")).json()["visibility"] == "workspace"
    assert client.get(root + "/system/runs/private-run/events", headers=h("bob")).status_code == 404
    for operation in ("cancel", "resume"):
        assert client.post(root + f"/system/runs/private-run/{operation}", headers=h("bob")).status_code == 404
    with workspace_scope(a, "bob"), SessionLocal() as db:
        for model, key in ((WorkflowRun, "private-run"), (StepRun, "private-step"), (Product, "private-memo")):
            assert db.get(model, key) is None
            alias = aliased(model)
            assert db.scalar(select(alias).where(alias.id == key)) is None
        db.execute(update(StepRun).where(StepRun.id == "private-step").values(error="changed by another user"))
        db.execute(delete(Product).where(Product.id == "private-memo"))
        db.commit()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert db.get(StepRun, "private-step").error is None
        assert db.get(Product, "private-memo") is not None

    # A reverse pointer is not authority to claim somebody else's private run.
    with workspace_scope(a, "bob"), SessionLocal() as db:
        db.add(BackgroundTask(id="forged-task-link", kind="workflow", target="research/deep_dive",
                              spawned_by="user:bob", user_id="bob", workflow_run_id="private-run"))
        db.commit()
        assert db.get(WorkflowRun, "private-run") is None
        assert db.get(Product, "private-memo") is None


def test_private_run_cannot_drop_its_task_binding_or_accept_another_users_output(world):
    seed(world)
    _, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        run = db.get(WorkflowRun, "private-run")
        run.params = {"question": "remove binding"}
        with pytest.raises(WorkspaceScopeError, match="ownership cannot change"):
            db.commit()
        db.rollback()
        db.delete(db.get(BackgroundTask, "private-task"))
        db.commit()
        # Missing parent does not make previously private output public.
        assert db.get(WorkflowRun, "private-run") is None
        assert db.get(Product, "private-memo") is None
    with workspace_scope(a, "bob"), SessionLocal() as db:
        db.add(Product(id="forged-output", run_id="private-run", kind="memo", key="forged", title="forged", body="forged"))
        with pytest.raises(WorkspaceScopeError, match="workflow output belongs"):
            db.commit()


def test_agent_workflow_without_background_row_stays_private_and_cannot_be_relabelled(world):
    _, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(WorkflowRun(id="agent-run", preset="research/deep_dive@1", fingerprint="agent-run",
                           trigger="agent", triggered_by="agent:researcher@user:alice", params={}))
        db.flush()
        db.add(Product(id="agent-memo", run_id="agent-run", kind="memo", key="agent", title="Personal research", body="Synthetic question"))
        db.commit()
        run = db.get(WorkflowRun, "agent-run")
        assert run is not None
        run.trigger = "schedule"
        with pytest.raises(WorkspaceScopeError, match="ownership cannot change"):
            db.commit()
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(WorkflowRun, "agent-run") is None
        assert db.get(Product, "agent-memo") is None
        with pytest.raises(WorkspaceScopeError, match="validated resource update"):
            db.execute(update(WorkflowRun).where(WorkflowRun.id == "agent-run").values(params={}))


async def test_personal_debate_never_changes_shared_insight_followups_or_forecasts(world, monkeypatch):
    import json

    from services.agents_v2 import runner
    from services.insights import debate
    client, a, _ = world

    async def agent(agent_id, message, **kwargs):
        answer = json.dumps({"lean": "bear", "p": .2, "width": .3, "cruxes": ["Synthetic private follow-up"]}) if agent_id == "debate_judge" else json.dumps({"downgrade_to": "low"}) if agent_id == "risk_reviewer" else "Synthetic private argument."
        return {"answer": answer, "ev_ids": []}

    monkeypatch.setattr(runner, "run_agent", agent)
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(Insight(id="shared-insight", story_id="story", type="research", claim="Shared announcement", tier="high", available_at=now(),
                       debate_ref="shared-debate", forecast={"ticker": "TEST", "direction": "up", "p": .6, "horizon_days": 5}))
        db.add(Debate(id="shared-debate", insight_id="shared-insight", trigger="auto", shadow=True))
        db.commit()
    with workspace_scope(a, "alice"):
        result = await debate.review("shared-insight", trigger="deep_dive", shadow=False)
        with SessionLocal() as db:
            private = db.get(Debate, result["debate_id"])
            assert private.visibility == "private" and private.owner_id == "alice"
            insight = db.get(Insight, "shared-insight")
            assert insight.debate_ref == "shared-debate" and insight.tier == "high"
            assert list(db.scalars(select(FollowUp))) == []
            assert list(db.scalars(select(DecisionLog))) == []
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(Debate, result["debate_id"]) is None
        assert {d.id for d in db.scalars(select(Debate))} == {"shared-debate"}
    for user in ("alice", "bob"):
        response = client.get(f"/api/workspaces/{a}/intel/insights/shared-insight", headers=h(user))
        assert response.status_code == 200, response.text
        assert response.json()["debate"]["id"] == "shared-debate"
        assert result["debate_id"] not in response.text and "Synthetic private follow-up" not in response.text


def test_analyst_can_read_their_private_debate_but_shared_reports_cannot_leak_embedded_copies(world):
    seed(world)
    client, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(Insight(id="source", story_id="source-story", type="research", claim="Shared source claim", status="published"))
        db.add(Debate(id="personal-debate", insight_id="source", trigger="deep_dive", shadow=True,
                      visibility="private", owner_id="alice", bull={"opening": "Synthetic personal argument"}))
        for pid in ("private-memo", "shared-report"):
            db.get(Product, pid).sections = {"debate": {"debate_id": "personal-debate", "bull": {"opening": "Synthetic personal argument"}}}
        db.commit()
    response = client.put(f"/api/workspaces/{a}/members/alice", headers=h("bob"), json={"user_id": "alice", "role": "analyst"})
    assert response.status_code == 200, response.text
    private = client.get(f"/api/workspaces/{a}/intel/reports/private-memo", headers=h())
    assert private.status_code == 200, private.text
    assert private.json()["sections"]["debate"]["visibility"] == "private"
    shared = client.get(f"/api/workspaces/{a}/intel/reports/shared-report", headers=h("bob"))
    assert shared.status_code == 200, shared.text
    assert "personal-debate" not in shared.text and "Synthetic personal argument" not in shared.text


def test_private_workflow_insights_and_derived_children_do_not_escape_through_shared_queries(world):
    from sqlalchemy import func

    from db.insight_models import Alert, Correction, Extraction, FrozenAlert, InsightLedger, SuppressionLog, WhyFlagged
    from services.verify import ledger
    seed(world)
    client, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        private = Insight(id="private-generated-insight", story_id="private-story", type="research", claim="Private investment argument",
                          run_id="private-run", status="verified", available_at=now())
        public = Insight(id="shared-generated-insight", story_id="shared-story", type="research", claim="Public source update",
                         run_id="shared-run", status="published", available_at=now())
        db.add_all([private, public])
        db.flush()
        ledger.append(db, private, "created")
        db.add(Extraction(id="private-extraction", story_id=private.story_id, reader="reader", output={"claim": private.claim}, status="ok", run_id="private-run"))
        db.add(SuppressionLog(id="private-suppression", unit_kind="story", unit_id=private.story_id, step="triage", rule="private", reason="Private reason", run_id="private-run"))
        db.add(WhyFlagged(insight_id=private.id, score_version="one", materiality={"rationale": private.claim}))
        db.add(Alert(id="private-alert", insight_id=private.id, story_id=private.story_id, audience="general", rule="monitor", title="Private", body=private.claim))
        db.add(FollowUp(id="private-derived-followup", insight_id=private.id, kind="crux", text="Private watch condition"))
        db.add(Correction(id="private-correction", insight_id=private.id, superseded_id="older", kind="correction", note="Private correction"))
        ledger.freeze_forecast(db, insight_id=private.id, t0=now(), p=.8, direction="up")
        ledger.freeze_alert(db, alert_id="private-frozen", insight_id=private.id, audience="general", body=private.claim, forecast=None)
        db.commit()
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(Insight, "private-generated-insight") is None
        assert db.get(Extraction, "private-extraction") is None
        assert db.get(WhyFlagged, "private-generated-insight") is None
        assert db.get(Alert, "private-alert") is None
        assert db.get(FrozenAlert, "private-frozen") is None
        assert db.get(FollowUp, "private-derived-followup") is None
        assert db.get(Correction, "private-correction") is None
        assert list(db.scalars(select(DecisionLog))) == []
        assert list(db.scalars(select(InsightLedger))) == []
        assert db.scalar(select(func.count()).select_from(Insight)) == 1
        assert list(db.scalars(select(aliased(Insight))))[0].id == "shared-generated-insight"
        shared = db.get(Insight, "shared-generated-insight")
        ledger.append(db, shared, "published")
        db.commit()
        assert [row.seq for row in db.scalars(select(InsightLedger))] == [2]
        assert ledger.verify_insight_ledger(db) == (True, None)
        assert ledger.verify_decision_log(db) == (True, None)
    for path in ("/intel/insights/private-generated-insight",):
        assert client.get(f"/api/workspaces/{a}" + path, headers=h("bob")).status_code == 404
        assert client.get(f"/api/workspaces/{a}" + path, headers=h()).status_code == 200
    with workspace_scope(a, "alice"), SessionLocal() as db:
        private = db.get(Insight, "private-generated-insight")
        private.run_id = "shared-run"
        with pytest.raises(WorkspaceScopeError, match="parent cannot change"):
            db.flush()
        db.rollback()
        with pytest.raises(WorkspaceScopeError, match="parent cannot change"):
            db.execute(update(Alert).where(Alert.id == "private-alert").values(insight_id="shared-generated-insight"))


async def test_personal_workflow_owns_stories_and_runless_signal_helpers_and_cannot_mutate_shared_story(world):
    from langgraph.checkpoint.memory import InMemorySaver

    from db.data_models import Outbox
    from db.insight_models import Story, StoryItem
    from services.insights.products._common import emit_alert, emit_insight
    from services.workflow.engine import run_preset
    from services.workflow.step import step
    _, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(Story(id="public-source-story", title="Public source", triage={"label": "public"}))
        db.commit()

    @step("privacy.story_source", input="None", output="dict", critical=True)
    def produce(ctx, _):
        with ctx.session() as db:
            story = Story(id="personal-source-story", title="Personal source analysis", namespace=ctx.namespace)
            db.add(story)
            db.flush()
            db.add(StoryItem(story_id=story.id, item_id="public-source-item"))
            insight, _ = emit_insight(db, key=("test-personal",), type="research", claim="Personal derived signal",
                                      entities=[], evidence_ids=[], features={}, available_at=now())
            emit_alert(db, "private_signal", {"text": "Personal derived signal"}, key="private-signal")
            return {"story": story.id, "insight": insight.id}

    preset = {"name": "personal", "steps": [{"id": "produce", "block": "privacy.story_source"}]}
    with workspace_scope(a, "alice"):
        result = await run_preset("research", "personal", preset_body=preset, trigger="schedule", triggered_by="user:bob", checkpointer=InMemorySaver())
        assert result["status"] == "succeeded", result
        with SessionLocal() as db:
            run = db.get(WorkflowRun, result["id"])
            assert run.trigger == "agent" and run.triggered_by == "user:alice"
            story = db.get(Story, "personal-source-story")
            assert story.run_id == run.id and story.namespace.startswith("private:")
            insight = db.scalar(select(Insight))
            assert insight.run_id == run.id and insight.namespace.startswith("private:")
            assert list(db.scalars(select(Outbox).where(Outbox.topic == "signal_alert"))) == []
            private_id = insight.id
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(Story, "personal-source-story") is None
        assert db.get(Insight, private_id) is None
        assert list(db.scalars(select(StoryItem))) == []
        assert [row.id for row in db.scalars(select(Story))] == ["public-source-story"]

    @step("privacy.mutate_shared", input="None", output="dict", critical=True)
    def mutate(ctx, _):
        with ctx.session() as db:
            db.get(Story, "public-source-story").triage = {"label": "Personal goal leaked"}
        return {}

    with workspace_scope(a, "alice"):
        result = await run_preset("research", "mutate", preset_body={"name": "mutate", "steps": [{"id": "mutate", "block": "privacy.mutate_shared"}]}, checkpointer=InMemorySaver())
        assert result["status"] == "failed" and "cannot mutate shared analysis" in result["error"]
        with SessionLocal() as db:
            assert db.get(Story, "public-source-story").triage == {"label": "public"}
