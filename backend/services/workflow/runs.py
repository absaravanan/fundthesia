"""Run records: ``workflow_runs`` and ``step_runs``; cost rolled up from ``llm_calls``."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.llm_models import LLMCall
from db.types import new_id, now
from db.workflow_models import StepRun, WorkflowRun


def create_run(db: Session, *, preset: str, clock: dict, fingerprint: str, pins: dict, params: dict,
               trigger: str = "api", triggered_by: str | None = None, schedule_run_id: str | None = None,
               run_id: str | None = None) -> WorkflowRun:
    row = WorkflowRun(id=run_id or new_id("run"), preset=preset, clock=clock, fingerprint=fingerprint, pins=pins,
                      params=params, status="running", trigger=trigger, triggered_by=triggered_by,
                      schedule_run_id=schedule_run_id, started_at=now())
    db.add(row)
    db.flush()
    return row


def start_step(db: Session, run_id: str, step: str, kind: str, *, items_in: int = 0,
               fan_index: int | None = None) -> StepRun:
    row = StepRun(id=new_id("step"), run_id=run_id, step=step, kind=kind, items_in=items_in, fan_index=fan_index,
                  status="running", started_at=now())
    db.add(row)
    db.flush()
    return row


def step_cost(db: Session, run_id: str, step: str) -> float:
    return float(_call_aggregate(db, run_id, func.coalesce(func.sum(LLMCall.cost_usd), 0.), step=step))


def _call_aggregate(db, run_id, aggregate, *, step=None):
    from infra.workspace import workspace_id
    # Shared automation runs have private service receipts. Their numeric run
    # cost stays visible, but a private workflow must first pass its parent guard.
    if db.get(WorkflowRun, run_id) is None:
        raise PermissionError("workflow not found")
    query = select(aggregate).where(LLMCall.workspace_id == workspace_id(), LLMCall.run_id == run_id)
    if step is not None:
        query = query.where(LLMCall.step == step)
    db.check_scope()
    db.flush()
    return db.connection().execute(query).scalar_one()


def finish_step(db: Session, row: StepRun, *, status: str, items_out: int = 0, abstained: int = 0, dropped: int = 0,
                error: str | None = None, attempts: int = 1, detail: dict | None = None) -> None:
    row.status, row.items_out, row.abstained, row.dropped = status, items_out, abstained, dropped
    row.error, row.attempts, row.ended_at = error, attempts, now()
    row.detail = detail or {}
    from services.workflow.trace import freeze_decisions
    freeze_decisions(db, row)
    row.cost_usd = step_cost(db, row.run_id, row.step) if row.fan_index is None else row.cost_usd
    db.flush()


def run_cost(db: Session, run_id: str) -> float:
    return float(_call_aggregate(db, run_id, func.coalesce(func.sum(LLMCall.cost_usd), 0.)))


def finish_run(db: Session, run_id: str, *, status: str, error: str | None = None, output: Any = None,
               fingerprint: str | None = None, pins: dict | None = None, attempt_token: str | None = None) -> WorkflowRun:
    from services.workflow.execution import RunCancelled
    row = db.execute(select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update()).scalar_one()
    if row.execution_attempt is not None and row.execution_attempt != attempt_token:
        raise RunCancelled("superseded workflow cannot finalize")
    if row.status == "cancelled":
        status, error, output = "cancelled", row.error or "cancelled by user", None
    row.status, row.error, row.ended_at = status, error, row.ended_at or now()
    row.cost_usd = run_cost(db, run_id)
    if status == "cancelled":
        row.output = None
    elif output is not None:
        row.output = output
    if fingerprint:
        row.fingerprint = fingerprint
    if pins is not None:
        row.pins = pins
    db.flush()
    return row


def reconcile(db: Session, run_id: str) -> dict[str, Any]:
    """Check that workflow_runs, step_runs, item_stages and llm_calls agree for a run."""
    from db.workflow_models import ItemStage

    run = db.get(WorkflowRun, run_id)
    steps = db.execute(select(StepRun).where(StepRun.run_id == run_id)).scalars().all()
    llm_total = run_cost(db, run_id)
    step_total = sum(s.cost_usd for s in steps if s.fan_index is None)
    units = db.execute(select(func.count()).select_from(ItemStage).where(ItemStage.run_id == run_id)).scalar_one()
    unit_cost = float(db.execute(select(func.coalesce(func.sum(ItemStage.cost_usd), 0.0)).where(
        ItemStage.run_id == run_id)).scalar_one())
    llm_calls = _call_aggregate(db, run_id, func.count(LLMCall.id))
    return {
        "run_cost": round(run.cost_usd, 8), "llm_cost": round(llm_total, 8), "step_cost": round(step_total, 8),
        "unit_cost": round(unit_cost, 8), "units": units, "llm_calls": llm_calls, "steps": len(steps),
        "ok": abs(run.cost_usd - llm_total) < 1e-9 and abs(step_total - llm_total) < 1e-6,
    }
