# ruff: noqa: F811
"""Run viewer mutations and progress recovery."""
import json

import pytest

from tests.test_ather_port import client, h  # noqa: F401


def test_resume_validates_status_claims_once_and_restores_on_queue_failure(client, db, monkeypatch):
    from db.workflow_models import WorkflowRun
    from infra.jobs import runtime
    calls = []

    async def enqueue(task, **kwargs):
        calls.append(kwargs)
        return 42

    monkeypatch.setenv("INTERACTIVE_QUEUE", "interactive")
    monkeypatch.setattr(runtime, "defer", enqueue)
    for key, status in [("resume-failed", "failed"), ("resume-done", "succeeded"), ("resume-offline", "interrupted")]:
        db.add(WorkflowRun(id=key, preset="test/run@1", status=status, fingerprint="test"))
    db.commit()
    assert client.post("/api/system/runs/missing/resume", headers=h("admin")).status_code == 404
    assert client.post("/api/system/runs/missing/cancel", headers=h("admin")).status_code == 404
    assert client.get("/api/system/runs/missing/events", headers=h()).status_code == 404
    assert client.post("/api/system/runs/resume-done/resume", headers=h("admin")).status_code == 409
    assert client.post("/api/system/runs/resume-failed/resume", headers=h("reviewer")).status_code == 403
    response = client.post("/api/system/runs/resume-failed/resume", headers=h("admin"))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "queued"
    assert client.post("/api/system/runs/resume-failed/resume", headers=h("admin")).status_code == 409
    assert len(calls) == 1 and calls[0]["queue"] == "interactive"
    assert calls[0]["queueing_lock"] == "workflow-resume:resume-failed"
    db.expire_all()
    assert db.get(WorkflowRun, "resume-failed").status == "queued"

    async def offline(*args, **kwargs):
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(runtime, "defer", offline)
    assert client.post("/api/system/runs/resume-offline/resume", headers=h("admin")).status_code == 503
    db.expire_all()
    assert db.get(WorkflowRun, "resume-offline").status == "interrupted"


async def test_cancelled_queued_resume_does_not_restart_and_worker_failures_are_visible(client, db, monkeypatch):
    from db.workflow_models import WorkflowRun
    from services.workflow import engine, tasks
    db.add(WorkflowRun(id="cancel-resume", preset="invalid", status="cancelled", fingerprint="test"))
    db.add(WorkflowRun(id="broken-resume", preset="invalid", status="queued", fingerprint="test"))
    db.commit()
    assert (await engine.resume_run("cancel-resume", queued_only=True))["skipped"] is True
    # Exercise the underlying task function, without the queue runtime wrapper.
    with pytest.raises(ValueError):
        await tasks.resume_task.original_func(run_id="broken-resume")
    db.expire_all()
    failed = db.get(WorkflowRun, "broken-resume")
    assert failed.status == "failed" and failed.error and failed.ended_at


async def test_progress_stream_reports_status_changes_to_existing_steps(client, db, monkeypatch):
    from api.system import runs
    from db.workflow_models import StepRun, WorkflowRun
    from services.auth import SYSTEM
    from services.workflow import engine
    db.add(WorkflowRun(id="live-run", preset="test/run@1", status="running", fingerprint="test"))
    db.add(StepRun(id="live-step", run_id="live-run", step="collect", kind="deterministic", status="running"))
    db.commit()
    monkeypatch.setattr(engine, "env", lambda _: None)
    response = await runs.events("live-run", SYSTEM)
    stream = response.body_iterator
    first = await anext(stream)
    assert json.loads(first["data"])["status"] == "running"
    db.get(StepRun, "live-step").status = "succeeded"
    db.get(StepRun, "live-step").items_out = 7
    db.get(WorkflowRun, "live-run").status = "succeeded"
    db.commit()
    changed = await anext(stream)
    assert json.loads(changed["data"]) == {"step": "collect", "fan_index": None, "status": "succeeded", "out": 7}
    assert (await anext(stream))["event"] == "run_end"
    await stream.aclose()


def test_resumed_step_counts_use_latest_attempt_and_retain_failure_history(client, db):
    from datetime import datetime, timedelta, timezone

    from db.workflow_models import StepRun, WorkflowRun
    before = datetime(2026, 11, 1, tzinfo=timezone.utc)
    db.add(WorkflowRun(id="attempt-run", preset="test/attempts@0", status="succeeded", fingerprint="test",
                       params={"__preset_body__": {"name": "attempts", "steps": [{"id": "collect", "block": "collect"}]}}))
    db.add(StepRun(id="attempt-old", run_id="attempt-run", step="collect", kind="deterministic", status="failed", error="Temporary source failure", started_at=before, ended_at=before+timedelta(seconds=1)))
    db.add(StepRun(id="attempt-new", run_id="attempt-run", step="collect", kind="deterministic", status="succeeded", items_out=7, started_at=before+timedelta(minutes=1)))
    db.commit()
    response = client.get("/api/system/runs/attempt-run", headers=h("admin"))
    assert response.status_code == 200, response.text
    steps = response.json()["steps"]
    assert len(steps) == 1 and steps[0]["status"] == "succeeded" and steps[0]["out"] == 7
    assert steps[0]["detail"]["previous_attempts"][0]["error"] == "Temporary source failure"


def test_run_history_pages_and_presets_respect_private_owners(client, db):
    from datetime import datetime, timedelta, timezone

    from db.base import SessionLocal
    from db.workflow_models import WorkflowRun
    from infra.workspace import workspace_scope
    before = datetime(2000, 1, 1, tzinfo=timezone.utc)
    for i in range(55):
        db.add(WorkflowRun(id=f"history-{i:02}", preset="test/older@1" if i == 0 else "test/shared@1",
                           status="succeeded", fingerprint="history", created_at=before+timedelta(seconds=i)))
    db.commit()
    with workspace_scope("frontier", "bob"), SessionLocal() as owned:
        owned.add(WorkflowRun(id="private-history", preset="test/private@1", trigger="agent", triggered_by="user:bob",
                              status="succeeded", fingerprint="private"))
        owned.commit()
    page = client.get("/api/system/runs?limit=3&offset=3", headers=h()).json()
    assert [r["id"] for r in page] == ["history-51", "history-50", "history-49"]
    assert client.get("/api/system/runs/presets", headers=h()).json() == ["test/older@1", "test/shared@1"]
    assert "test/private@1" in client.get("/api/system/runs/presets", headers=h("bob")).json()
    exact = client.get("/api/system/runs?limit=51&preset=test%2Folder%401&exact=true", headers=h()).json()
    assert [r["id"] for r in exact] == ["history-00"]
    for suffix in ("?limit=0", "?limit=201", "?offset=-1"):
        assert client.get("/api/system/runs"+suffix, headers=h()).status_code == 422


def test_task_history_pages_remain_owner_scoped(client):
    from datetime import datetime, timedelta, timezone

    from db.background_models import BackgroundTask
    from db.base import SessionLocal
    from infra.workspace import workspace_scope
    with workspace_scope("frontier", "alice"), SessionLocal() as db:
        for i in range(55):
            db.add(BackgroundTask(id=f"history-task-{i:02}", kind="tool", target="audit", spawned_by="user:alice",
                                  user_id="alice", status="succeeded",
                                  created_at=datetime(2000, 1, 1, tzinfo=timezone.utc)+timedelta(seconds=i)))
        db.commit()
    rows = client.get("/api/system/tasks?limit=2&offset=1", headers=h()).json()
    assert [r["id"] for r in rows] == ["history-task-53", "history-task-52"]
    assert client.get("/api/system/tasks?limit=51", headers=h("bob")).json() == []
    for suffix in ("?limit=0", "?limit=201", "?offset=-1"):
        assert client.get("/api/system/tasks"+suffix, headers=h()).status_code == 422
