"""M1 done-when: a toy preset runs on a schedule (Postgres checkpointer); the second run costs $0."""

import os
from datetime import datetime, timedelta, timezone

from db.platform_models import ScheduleRun
from db.workflow_models import ItemStage, WorkflowRun
from infra.scheduler.tests.test_platform_db import _drain_worker, _make_schedule, closes_job_app
from services.workflow.runs import reconcile
from services.workflow.tests.test_engine import _seed  # registers toy steps


@closes_job_app
async def test_schedule_fires_preset_and_second_run_is_free(db, fake_llm):
    from infra.jobs.app import ensure_open
    from infra.scheduler.service import run_now

    _seed(db)
    fake_llm.script = lambda req: {"label": "y"}
    os.environ["JOBS_IN_MEMORY"] = "0"
    try:
        await ensure_open()
        sid = _make_schedule("workflow.preset", args={"pack": "toy", "preset": "toy"},
                             next_run_at=datetime.now(timezone.utc) + timedelta(hours=1))
        r1 = await run_now(sid)
        await _drain_worker()
        db.expire_all()
        sr = db.get(ScheduleRun, r1)
        assert sr.status == "succeeded", sr.error
        wr = db.get(WorkflowRun, sr.workflow_run_id)
        assert wr.status == "succeeded" and wr.trigger == "schedule" and wr.cost_usd > 0
        assert reconcile(db, wr.id)["ok"]
        # wipe the unit ledger so the steps really run again; the LLM cache answers at $0
        db.query(ItemStage).delete()
        db.commit()
        os.environ["LLM_MODE"] = "cache_only"
        r2 = await run_now(sid)
        await _drain_worker()
        db.expire_all()
        wr2 = db.get(WorkflowRun, db.get(ScheduleRun, r2).workflow_run_id)
        assert wr2.status == "succeeded" and wr2.cost_usd == 0
        assert wr2.output["report"]["n"] == 3
        assert reconcile(db, wr2.id)["llm_calls"] == 3
    finally:
        os.environ["JOBS_IN_MEMORY"] = "1"
