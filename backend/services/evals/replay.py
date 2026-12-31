"""L2: stage replay on frozen inputs and the golden replay (same pins + LLM cache ⇒ same fingerprint, $0).

A run card records the fingerprint, model ids, prompt versions and a cutoff-overlap flag: when a model's knowledge
cutoff is after the replay's as_of, the model may 'know' the outcome, so the result is flagged."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from db.base import SessionLocal
from db.workflow_models import WorkflowRun
from services.workflow.clock import Clock


# Unknown is the default. A model identifier alone does not establish its training cutoff.
# Operator-provided records must include a source and verification date; no invented fallback dates.
def _cutoff_records() -> dict:
    import json
    from pathlib import Path
    path = os.getenv("MODEL_CUTOFFS_FILE")
    if not path:
        return {}
    records = json.loads(Path(path).read_text())
    return {model: record["date"] for model, record in records.items()
            if isinstance(record, dict) and record.get("date") and record.get("source") and record.get("verified_at")}


MODEL_CUTOFFS = _cutoff_records()


def run_card(run: WorkflowRun) -> dict[str, Any]:
    from services.workflow.clock import parse_dt

    as_of = parse_dt((run.clock or {}).get("as_of"))
    models = (run.pins or {}).get("models", {})
    overlap = {m: c for m, c in MODEL_CUTOFFS.items() if m in models.values() and as_of and parse_dt(c) > as_of}
    return {"run_id": run.id, "preset": run.preset, "fingerprint": run.fingerprint, "models": models,
            "config_pins": (run.pins or {}).get("config", {}), "clock": run.clock, "cost_usd": run.cost_usd,
            "cutoff_overlap": overlap, "cutoff_overlap_flag": bool(overlap),
            "unknown_cutoffs": [m for m in models.values() if m not in MODEL_CUTOFFS],
            "contamination_status": "unknown" if any(m not in MODEL_CUTOFFS for m in models.values())
                else ("overlap" if overlap else "not_excluded_by_stated_cutoffs"),
            "lead_time_kind": "historical_simulation" if (run.clock or {}).get("mode") == "historical"
                else "recorded_observation"}


async def replay_run(run_id: str, *, checkpointer: Any = None) -> dict[str, Any]:
    """Re-run a recorded run with its frozen pins and clock, LLM cache only."""
    from services.workflow import engine

    with SessionLocal() as db:
        r = db.get(WorkflowRun, run_id)
        pack, rest = r.preset.split("/", 1)
        name = rest.rpartition("@")[0]
        pins = (r.pins or {}).get("config") or {}
        clock = Clock.from_dict(r.clock)
        params = {k: v for k, v in (r.params or {}).items() if k != "__preset_body__"}
    prev = os.environ.get("LLM_MODE")
    os.environ["LLM_MODE"] = "cache_only"
    try:
        new = await engine.run_preset(pack, name, clock=Clock.replay(clock.as_of, clock.window_days), params=params,
                                      pins=pins, trigger="replay", checkpointer=checkpointer)
    finally:
        if prev is not None:
            os.environ["LLM_MODE"] = prev
        else:
            os.environ.pop("LLM_MODE", None)
    return {"original": run_id, "replay": new["id"], "same_fingerprint": new["fingerprint"] == r.fingerprint,
            "cost_usd": new["cost_usd"], "status": new["status"]}


def _runs_on(db, day: date) -> list[WorkflowRun]:
    from services.workflow.clock import parse_dt

    runs = db.execute(select(WorkflowRun).where(WorkflowRun.preset.like("%frontier.events%"),
                                                WorkflowRun.status == "succeeded")
                      .order_by(WorkflowRun.created_at)).scalars().all()
    out = []
    for r in runs:
        a = parse_dt((r.clock or {}).get("as_of"))
        if a and a.date() == day:
            out.append(r)
    return out


def prerequisites(db, day: date) -> dict[str, Any]:
    """What a replay of ``day`` needs, and what this database is missing (fresh DB → every line says why)."""
    from sqlalchemy import func

    from db.config_models import ConfigObject
    from db.llm_models import LLMCache
    from db.platform_models import SourceItem

    lo = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
    hi = lo + timedelta(days=1)
    n_cfg = db.execute(select(func.count()).select_from(ConfigObject).where(
        ConfigObject.pack == "frontier", ConfigObject.status == "active")).scalar_one()
    n_items = db.execute(select(func.count()).select_from(SourceItem).where(
        SourceItem.available_at >= lo - timedelta(days=1), SourceItem.available_at < hi)).scalar_one()
    n_cache = db.execute(select(func.count()).select_from(LLMCache)).scalar_one()
    runs = _runs_on(db, day)
    missing = []
    if not n_cfg:
        missing.append("no active frontier config (run `make register`, or restore data/demo.dump with `make demo`)")
    if not n_items:
        missing.append(f"no items available on {day} (backfill that window with `make backfill`, or restore the demo dump)")
    if not n_cache:
        missing.append("the LLM cache is empty: a cache_only replay would abstain at every LLM step "
                       "(restore data/llm_cache.dump, or run the day once live)")
    if not runs:
        missing.append(f"no recorded frontier.events run with as_of on {day}: nothing pinned to compare the "
                       "fingerprint against (the replay would run on the CURRENT config, unpinned)")
    return {"date": day.isoformat(), "active_config": n_cfg, "items_that_day": n_items, "llm_cache_rows": n_cache,
            "recorded_runs": [r.id for r in runs], "missing": missing}


async def golden_replay(day: str | date | None = None, *, checkpointer: Any = None) -> dict[str, Any]:
    """I12: re-run a real day from cached LLM responses with the pinned versions, offline, at $0, and show the
    alerts that appear. Without a date, the latest recorded day. Never silently skipped: a database that cannot
    replay the day returns ``status="not_runnable"`` with the list of what is missing."""
    from services.workflow.clock import parse_dt

    with SessionLocal() as db:
        if day is None:
            last = db.execute(select(WorkflowRun).where(WorkflowRun.preset.like("%frontier.events%"),
                                                        WorkflowRun.status == "succeeded")
                              .order_by(WorkflowRun.created_at.desc()).limit(1)).scalar_one_or_none()
            if last is None:
                pre = prerequisites(db, datetime.now(timezone.utc).date())
                return {"status": "not_runnable", "date": None, "missing": [
                    "no recorded frontier.events run in this database; pass --date for a backfilled day"]
                    + pre["missing"][:3], "prerequisites": pre}
            day = parse_dt(last.clock["as_of"]).date()
        if isinstance(day, str):
            day = date.fromisoformat(day)
        pre = prerequisites(db, day)
    blocking = [m for m in pre["missing"] if not m.startswith("no recorded")]
    if blocking:
        return {"status": "not_runnable", "date": day.isoformat(), "missing": pre["missing"], "prerequisites": pre}
    results = []
    if pre["recorded_runs"]:
        for rid in pre["recorded_runs"]:
            results.append(await replay_run(rid, checkpointer=checkpointer))
    else:
        from services.workflow import engine

        prev = os.environ.get("LLM_MODE")
        os.environ["LLM_MODE"] = "cache_only"
        try:
            as_of = datetime.combine(day, datetime.max.time().replace(microsecond=0), tzinfo=timezone.utc)
            new = await engine.run_preset("frontier", "frontier.events", clock=Clock.replay(as_of, 1),
                                          params={"skip_sync": True}, trigger="replay", checkpointer=checkpointer)
        finally:
            if prev is not None:
                os.environ["LLM_MODE"] = prev
        results.append({"original": None, "replay": new["id"], "same_fingerprint": None, "cost_usd": new["cost_usd"],
                        "status": new["status"], "warning": "unpinned: no recorded run that day"})
    with SessionLocal() as db:
        from db.insight_models import Alert, Insight

        lo = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
        alerts = [{"alert_id": a.id, "audience": a.audience, "title": a.title, "tier": i.tier}
                  for a, i in db.execute(select(Alert, Insight).join(Insight, Insight.id == Alert.insight_id)
                                         .where(Insight.available_at >= lo - timedelta(days=1),
                                                Insight.available_at < lo + timedelta(days=1))).all()]
    ok = all(r["status"] == "succeeded" for r in results) and all(r["same_fingerprint"] in (True, None) for r in results)
    return {"status": "reproduced" if ok else "diverged", "date": day.isoformat(), "runs": results,
            "cost_usd": round(sum(r["cost_usd"] or 0 for r in results), 6), "alerts": alerts,
            "prerequisites": pre}


def cutoff_after(model: str, as_of: datetime) -> bool:
    from services.workflow.clock import parse_dt

    c = MODEL_CUTOFFS.get(model)
    return bool(c and parse_dt(c) > as_of)
