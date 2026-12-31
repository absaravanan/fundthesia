# ruff: noqa: F811
"""Server contracts exercised by normal browser workflows."""
from datetime import datetime, timezone

from tests.test_ather_port import client, h  # noqa: F401


def test_chat_trace_opens_for_owner_without_exposing_another_users_chat(client, db):
    from db.chat_models import ChatMessage, Conversation
    db.add(Conversation(id="trace-chat", user_id="alice", title="Research trace"))
    db.flush()
    db.add(ChatMessage(id="trace-message", conversation_id="trace-chat", role="assistant", content="Assessment", result={
        "run_id": "agr_trace", "abstained": True,
        "steps": [{"tool": "evidence_search", "status": "succeeded"}]}))
    db.commit()
    response = client.get("/api/system/runs/agr_trace", headers=h())
    assert response.status_code == 200
    assert response.json()["kind"] == "agent"
    assert response.json()["conversation_id"] == "trace-chat"
    assert response.json()["steps"][0]["step"] == "evidence_search"
    assert client.get("/api/system/runs/agr_trace", headers=h("reviewer")).status_code == 404  # private even from operators
    from services.auth import create_user, issue_token
    create_user(db, user_id="other", email="other@example.com", role="analyst", audiences=["investment"])
    issue_token(db, "other", token="t-other")
    db.commit()
    assert client.get("/api/system/runs/agr_trace", headers={"Authorization": "Bearer t-other"}).status_code == 404


def test_manual_rule_resolves_when_matching_insight_arrives(client, db):
    from db.base import SessionLocal
    from db.insight_models import FollowUp, Insight
    from infra.workspace import workspace_scope
    from services.insights.followups import match
    response = client.post("/api/intel/watch", headers=h(), json={"text": "New compute contract", "kind": "rule", "rule": {"keywords": ["compute", "contract"]}})
    assert response.status_code == 200
    insight = Insight(id="rule-hit", story_id="story", type="compute_deal", status="verified",
                      tier="high", claim="A lab signed a compute contract", available_at=datetime.now(timezone.utc))
    db.add(insight)
    db.commit()
    with workspace_scope("frontier", "alice"), SessionLocal() as owner_db:
        match(owner_db, owner_db.get(Insight, "rule-hit"))
        owner_db.commit()
        rule = owner_db.get(FollowUp, response.json()["id"])
        assert rule.status == "confirmed" and rule.matched_insight_id == "rule-hit"


def test_task_details_are_owned_cancel_is_scoped_and_missing_tasks_are_404(client, db):
    from db.background_models import BackgroundTask
    db.add(BackgroundTask(id="private-task", kind="tool", target="research", spawned_by="user:alice",
                          user_id="alice", status="queued", result={"answer": "Stored research result"}))
    db.commit()
    response = client.get("/api/system/tasks/private-task", headers=h())
    assert response.status_code == 200
    assert response.json()["result"] == {"answer": "Stored research result"}
    from services.auth import create_user, issue_token
    create_user(db, user_id="stranger", email="stranger@example.com", role="analyst", audiences=["investment"])
    issue_token(db, "stranger", token="t-stranger")
    db.commit()
    stranger = {"Authorization": "Bearer t-stranger"}
    assert client.get("/api/system/tasks/private-task", headers=stranger).status_code == 404
    assert client.post("/api/system/tasks/private-task/cancel", headers=stranger).status_code == 404
    db.expire_all()
    assert db.get(BackgroundTask, "private-task").status == "queued"
    assert client.get("/api/system/tasks/missing", headers=h()).status_code == 404
    assert client.post("/api/system/tasks/missing/cancel", headers=h()).status_code == 404
    assert client.post("/api/system/tasks/private-task/cancel", headers=h()).json() == {"cancelled": True}


async def test_approved_deep_dive_runs_on_preview_queue_and_blocked_memo_notifies_owner(client, db, monkeypatch):
    from db.background_models import BackgroundTask
    from infra.jobs import runtime
    from services.background import notifier, runner
    from services.workflow import engine
    monkeypatch.setenv("INTERACTIVE_QUEUE", "interactive")
    monkeypatch.setenv("JOBS_IN_MEMORY", "0")
    deferred = []

    async def defer_job(task, **kwargs):
        deferred.append(kwargs)
        return 123

    async def run_preset(*args, **kwargs):
        return {"id": "run-blocked", "status": "succeeded", "cost_usd": 0.0,
                "output": {"memo": {"product_id": "memo-blocked", "status": "blocked", "lint": {"problems": ["missing evidence"]}}}}

    monkeypatch.setattr(runtime, "defer", defer_job)
    monkeypatch.setattr(engine, "run_preset", run_preset)
    from services.config.store import ConfigView
    monkeypatch.setattr(ConfigView, "body", lambda *args, **kwargs: {"caps": {"budget_usd": 1.5}})
    body = {"question": "Assess compute contract demand"}
    challenge = client.post("/api/intel/deep-dive", headers=h(), json=body)
    assert challenge.status_code == 409
    assert challenge.json()["detail"]["est_usd"] == 1.0
    assert not deferred
    approved = client.post("/api/intel/deep-dive", headers=h(), json={**body, "approval_token": challenge.json()["detail"]["approval_token"]})
    assert approved.status_code == 200, approved.text
    tid = approved.json()["task_id"]
    assert deferred == [{"task_id": tid, "queue": "interactive"}]
    await runner.execute(tid)
    db.expire_all()
    task = db.get(BackgroundTask, tid)
    assert task.status == "failed" and task.error == "missing evidence"
    assert "blocked" in task.summary
    await notifier.notify(tid)  # redelivery does not create duplicate inbox records
    notes = client.get("/api/notifications", headers=h()).json()["items"]
    assert len(notes) == 1
    assert notes[0]["data"]["links"][0]["url"] == f"/admin/tasks/{tid}"
    assert client.get("/api/notifications", headers=h("bob")).json()["items"] == []


def test_manual_schedule_uses_interactive_queue_and_exposes_trackable_status(client, db, monkeypatch):
    from db.platform_models import Schedule, ScheduleRun
    from infra.scheduler import service
    db.add(Schedule(schedule_id="manual-schedule", slug="manual-schedule", name="Research note", target_kind="pipeline",
                    target="workflow.preset", target_args={"pack": "frontier", "preset": "frontier.morning_note"}, cron="0 6 * * *"))
    db.commit()
    monkeypatch.setenv("INTERACTIVE_QUEUE", "interactive")
    captured = []

    async def capture(spec):
        captured.append(spec)
        return 123

    monkeypatch.setattr(service, "defer_run", capture)
    response = client.post("/api/system/schedules/manual-schedule/run-now", headers=h("admin"))
    assert response.status_code == 200
    rid = response.json()["run_id"]
    assert captured[0]["queue"] == "interactive"
    assert client.get(f"/api/system/schedules/runs/{rid}", headers=h()).json()["status"] == "queued"
    assert client.post("/api/system/schedules/missing/run-now", headers=h("admin")).status_code == 404
    assert client.get("/api/system/schedules/runs/missing", headers=h()).status_code == 404
    assert client.post("/api/system/schedules/manual-schedule/run-now", headers=h()).status_code == 403
    # A queue failure must not leave a phantom queued request behind.
    async def unavailable(spec):
        raise RuntimeError("queue offline")
    monkeypatch.setattr(service, "defer_run", unavailable)
    import pytest
    with pytest.raises(RuntimeError, match="queue offline"):
        client.post("/api/system/schedules/manual-schedule/run-now", headers=h("admin"))
    db.expire_all()
    failed = db.query(ScheduleRun).filter(ScheduleRun.schedule_id == "manual-schedule", ScheduleRun.status == "failed").one()
    assert failed.error == "could not enqueue" and failed.finished_at is not None


def test_report_lint_and_shadow_debate_match_the_readers_role(client, db):
    from db.insight_models import Product
    db.add(Product(id="blocked-report", namespace="live", kind="memo", key="compute", title="Compute research",
                   body="Could not produce research", status="blocked", lint={"ok": False, "problems": ["No supported response"]},
                   sections={"debate": {"shadow": True, "judge": {"lean": "bull"}}}))
    db.commit()
    brief = next(r for r in client.get("/api/intel/reports", headers=h()).json() if r["id"] == "blocked-report")
    assert brief["lint_ok"] is False
    assert "debate" not in client.get("/api/intel/reports/blocked-report", headers=h()).json()["sections"]
    assert client.get("/api/intel/reports/blocked-report", headers=h("admin")).json()["sections"]["debate"]["shadow"] is True


def test_thesis_detail_scorecards_agree_with_list_and_respect_replay(client, db):
    from datetime import timedelta

    from db.insight_models import Insight
    from db.kg_models import Node
    at = datetime(2026, 11, 15, tzinfo=timezone.utc)
    db.add(Node(id="thesis:score", kind="thesis", name="Compute demand", attrs={"conviction": "H"}))
    for iid, age, impact in [("recent-support", 7, "supports"), ("older-challenge", 40, "challenges"), ("future-support", -1, "supports")]:
        db.add(Insight(id=iid, story_id=iid, type="compute_deal", status="verified", tier="high", claim=iid,
                       available_at=at - timedelta(days=age), thesis_impacts=[{"thesis": "thesis:score", "impact": impact}]))
    db.commit()
    query = "?as_of=2026-11-15T00:00:00Z"
    listing = next(t for t in client.get("/api/intel/theses" + query, headers=h()).json() if t["id"] == "thesis:score")
    detail = client.get("/api/intel/theses/score" + query, headers=h()).json()
    assert detail["score_4w"] == listing["score_4w"] == {"up": 1, "down": 0, "flat": 0}
    assert detail["score_12w"] == listing["score_12w"] == {"up": 1, "down": 1, "flat": 0}
    assert detail["conviction"] == "H"


def test_filtered_links_and_rescue_are_valid_and_idempotent(client, db):
    from db.insight_models import SuppressionLog
    from services.insights import suppress
    row = suppress.log(db, unit_kind="insight", unit_id="ins_filtered", step="gate", rule="low_value", reason="Below threshold")
    db.commit()
    response = client.get("/api/system/quality/filtered", headers=h())
    assert response.status_code == 200
    assert response.json()[0]["unit_kind"] == "insight"
    assert response.json()[0]["unit_id"] == "ins_filtered"
    assert client.get("/api/system/quality/filtered?limit=-1", headers=h()).status_code == 422
    assert client.post("/api/system/quality/filtered/missing/rescue", headers=h()).status_code == 404
    assert client.post(f"/api/system/quality/filtered/{row.id}/rescue", headers=h()).status_code == 200
    db.expire_all()
    first = db.get(SuppressionLog, row.id)
    rescued_at, rescued_by = first.rescued_at, first.rescued_by
    assert rescued_by
    assert client.post(f"/api/system/quality/filtered/{row.id}/rescue", headers=h("reviewer")).status_code == 403
    assert client.post(f"/api/system/quality/filtered/{row.id}/rescue", headers=h("admin")).status_code == 200
    db.expire_all()
    assert db.get(SuppressionLog, row.id).rescued_at == rescued_at
    assert db.get(SuppressionLog, row.id).rescued_by == rescued_by


def test_repeated_task_cancellation_keeps_running_work_pending_until_worker_acknowledges(client, db):
    from db.background_models import BackgroundTask
    db.add(BackgroundTask(id="running-cancel", kind="tool", target="research", spawned_by="user:alice", user_id="alice", status="running"))
    db.commit()
    assert client.post("/api/system/tasks/running-cancel/cancel", headers=h()).json() == {"cancelled": True}
    db.expire_all()
    first = db.get(BackgroundTask, "running-cancel")
    requested_at = first.cancel_requested_at
    assert first.status == "cancel_requested" and first.ended_at is None
    assert client.post("/api/system/tasks/running-cancel/cancel", headers=h()).json() == {"cancelled": True}
    db.expire_all()
    task = db.get(BackgroundTask, "running-cancel")
    assert task.status == "cancel_requested" and task.ended_at is None
    assert task.cancel_requested_at == requested_at
