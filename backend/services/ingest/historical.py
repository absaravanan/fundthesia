"""Fixed-window, resumable collection across configured source connections.

The manifest is a public operational receipt, not credentials or a claim of historical live detection.
Connector cursors are isolated by dataset + interval while source rows remain idempotent by provider identity.
"""
from __future__ import annotations

import asyncio
import fcntl
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from db.base import SessionLocal
from db.platform_models import Connection, SourceItem
from db.types import sha256
from infra.connectors.registry import get_connector_class
from infra.connectors.runtime import sync_connection
from infra.workspace import workspace_id
from services.workflow.clock import parse_dt

DEFAULT_SOURCES = ("rss", "crawl", "site_map", "page_diff", "arxiv", "github", "huggingface", "x", "youtube",
                   "job_board", "edgar", "openalex", "bluesky", "gdelt")


def interval(start: str | None, end: str | None, days: int = 90):
    stop = parse_dt(end) if end else datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    begin = parse_dt(start) if start else stop - timedelta(days=days)
    if not begin or not stop or begin >= stop or stop > datetime.now(timezone.utc):
        raise ValueError("Historical collection requires a valid past interval start < end")
    return begin, stop


def _write(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    os.replace(temp, path)


def _exclusive_manifest(fn):
    """Serialize collection and processing for one dataset across CLI processes."""
    @wraps(fn)
    async def guarded(**kwargs):
        path = Path(kwargs.get("manifest_path") or kwargs.get("out") or
                    Path(__file__).resolve().parents[3] / "data" / "historical" /
                    f"{workspace_id()}-{kwargs.get('dataset', '')}.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix(path.suffix + ".lock").open("a") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Another collector or processor owns this dataset; retry after it finishes") from exc
            try:
                return await fn(**kwargs)
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    return guarded


def inventory(start, end, *, sources=None, connection_ids=None):
    with SessionLocal() as db:
        rows = list(db.scalars(select(Connection).where(Connection.is_enabled.is_(True),
            Connection.connector_type.in_(sources or DEFAULT_SOURCES)).order_by(Connection.connector_type, Connection.name)))
        if connection_ids:
            wanted = set(connection_ids)
            rows = [r for r in rows if r.connection_id in wanted]
            if wanted - {r.connection_id for r in rows}:
                raise ValueError("Some selected connections are unavailable, disabled, or outside selected source types")
        result = []
        for row in rows:
            total, oldest, newest = db.execute(select(func.count(SourceItem.item_id), func.min(SourceItem.published_at),
                func.max(SourceItem.published_at)).where(SourceItem.connection_id == row.connection_id,
                SourceItem.published_at >= start, SourceItem.published_at < end)).one()
            spec = get_connector_class(row.connector_type).spec
            result.append({"id": row.connection_id, "name": row.name, "type": row.connector_type,
                "config_hash": sha256(row.config or {}), "cost": spec.cost,
                "supports_backfill": spec.supports_backfill,
                "stored_window": {"items": total, "oldest": oldest, "newest": newest},
                "entity": (row.meta or {}).get("entity"),
                "limits": {k: v for k, v in (row.config or {}).items() if k in
                    ("max_pages", "history_max_pages", "monthly_read_cap", "history_mode", "max_backfill_pages",
                     "max_repos_per_org", "limit_per_author", "max_results")}})
        return result


def coverage(result: dict) -> str:
    streams = [s for k, s in result.get("streams", {}).items() if not k.startswith("_") and not s.get("not_applicable")]
    if result.get("status") == "failed":
        return "failed"
    if any(s.get("budget_stopped") for s in streams):
        return "budget_stopped"
    if any(s.get("unavailable") or s.get("skipped") for s in streams):
        return "partial" if result.get("fetched") else "unavailable"
    if not streams:
        return "unverified"
    if all(s.get("window_covered") is True for s in streams) and not any(s.get("errors") for s in streams):
        return "empty_success" if not result.get("fetched") else "complete_accessible_query"
    return "partial"  # absence of coverage evidence is never success


@_exclusive_manifest
async def collect(*, dataset: str, start=None, end=None, days=90, sources=None, connection_ids=None,
                  execute=False, max_records=10000, concurrency=2, out: str | None = None,
                  retry_complete=False, connection_timeout=900) -> dict[str, Any]:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", dataset):
        raise ValueError("dataset must be a short filename-safe identifier")
    if not 1 <= concurrency <= 8 or max_records < 1 or connection_timeout < 1:
        raise ValueError("Invalid collection limits")
    begin, stop = interval(start, end, days)
    manifest_path = Path(out) if out else Path(__file__).resolve().parents[3] / "data" / "historical" / f"{workspace_id()}-{dataset}.json"
    source_inventory = inventory(begin, stop, sources=sources, connection_ids=connection_ids)
    identity = {"workspace": workspace_id(), "dataset": dataset,
                "window": {"start": begin.isoformat(), "end": stop.isoformat(), "end_exclusive": True}}
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    if previous and any(previous.get(k) != v for k, v in identity.items()):
        raise ValueError("Existing manifest belongs to another workspace/window; choose a new dataset ID")
    if execute and previous.get("capture_cutoff"):
        raise ValueError("This dataset has a frozen processing cutoff; collect new captures under a new dataset ID")
    combined_inventory = {r["id"]: r for r in previous.get("inventory", [])}
    combined_inventory.update({r["id"]: r for r in source_inventory})
    manifest = {**previous, **identity, "format": "historical-collection/v1", "inventory": list(combined_inventory.values()),
                "updated_at": datetime.now(timezone.utc).isoformat(), "mode": "collect" if execute else "dry_run",
                "limits": {"records_per_connection": max_records, "concurrency": concurrency,
                           "seconds_per_connection": connection_timeout},
                "results": previous.get("results", {}),
                "limitations": ["This is retrospective public-content collection, not proof of earlier observation.",
                    "Current metrics, biographies and mutable documents do not reconstruct historical state.",
                    "Incomplete pagination, missing dates, and inaccessible sources remain explicit gaps."]}
    if execute or not previous:
        _write(manifest_path, manifest)
    if not execute:
        return {"manifest": str(manifest_path), "mode": "dry_run", "window": identity["window"],
                "connections": source_inventory, "note": "No source requests made. Use --execute to collect."}
    semaphore = asyncio.Semaphore(concurrency)

    async def one(conn):
        cid = conn["id"]
        prior = manifest["results"].get(cid, {})
        if (not retry_complete and prior.get("coverage") in ("complete_accessible_query", "empty_success")
                and prior.get("config_hash") == conn["config_hash"]):
            return
        async with semaphore:
            manifest["results"][cid] = {**prior, "status": "running", "config_hash": conn["config_hash"],
                "started_at": datetime.now(timezone.utc).isoformat()}
            _write(manifest_path, manifest)
            try:
                result = await asyncio.wait_for(sync_connection(cid, trigger=f"history:{dataset}",
                    window_start=begin, window_end=stop, historical_scope=dataset, max_records=max_records,
                    backfill_days=max(1, (stop - begin).days)), timeout=connection_timeout)
                result["coverage"] = coverage(result)
                if result["coverage"] == "empty_success" and conn["stored_window"]["items"]:
                    result["coverage"] = "complete_accessible_query"
            except TimeoutError:
                result = {"status": "interrupted", "coverage": "partial", "reason": "connection_timeout; persisted batches can resume"}
            except Exception as exc:
                result = {"status": "failed", "coverage": "failed", "error": f"{type(exc).__name__}: {exc}"[:600]}
            manifest["results"][cid] = {**result, "config_hash": conn["config_hash"],
                "attempts": int(prior.get("attempts", 0)) + 1, "finished_at": datetime.now(timezone.utc).isoformat()}
            manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
            _write(manifest_path, manifest)

    await asyncio.gather(*(one(conn) for conn in source_inventory))
    manifest["mode"] = "collection_finished"
    after = {r["id"]: r for r in previous.get("inventory_after", [])}
    after.update({r["id"]: r for r in inventory(begin, stop, sources=sources, connection_ids=connection_ids)})
    manifest["inventory_after"] = list(after.values())
    manifest.setdefault("collection_runs", []).append({"finished_at": datetime.now(timezone.utc).isoformat(),
        "connections": [r["id"] for r in source_inventory], "limits": manifest["limits"]})
    _write(manifest_path, manifest)
    return {"manifest": str(manifest_path), "window": identity["window"], "connections": len(source_inventory),
            "coverage": {cid: r.get("coverage") for cid, r in manifest["results"].items()},
            "items_in_window": sum(r["stored_window"]["items"] for r in manifest["inventory_after"]),
            "note": "Collection only; research processing and live notifications are not started."}


@_exclusive_manifest
async def process(*, manifest_path: str, period_days: int = 7, max_periods: int = 1,
                  reports: bool = False, retry_failed: bool = False, max_items: int = 150,
                  budget_usd: float | None = None, period_index: int | None = None,
                  defer_incomplete: bool = False, retry_deferred: bool = False,
                  decision_concurrency: int = 1, complete_period: bool = False,
                  intake_enabled: bool = False, budget_workflow: str | None = None,
                  cluster_batch_size: int = 1, step_budget_usd: float | None = None,
                  retry_item_ids: list[str] | None = None) -> dict[str, Any]:
    """Chronological retrospective research, isolated from live alerts and frozen to captured bytes.

    Only complete whole-day intervals are supported so each period maps exactly to Clock.window_days.
    An existing in-flight run is never restarted automatically merely because this CLI was interrupted.
    """
    from db.workflow_models import StepRun, WorkflowRun
    from services.workflow import engine
    from services.workflow.clock import Clock
    from services.workspaces.runtime import resolve

    path = Path(manifest_path)
    manifest = json.loads(path.read_text())
    if manifest.get("workspace") != workspace_id() or manifest.get("format") != "historical-collection/v1":
        raise ValueError("Historical manifest does not belong to the current workspace")
    if manifest.get("mode") != "collection_finished":
        raise ValueError("Finish collection before freezing a retrospective processing cutoff")
    begin, stop = interval(manifest["window"]["start"], manifest["window"]["end"])
    if not 1 <= max_items <= 1000:
        raise ValueError("max_items must be between 1 and 1000")
    if not 1 <= decision_concurrency <= 32:
        raise ValueError("decision_concurrency must be between 1 and 32")
    if not 1 <= cluster_batch_size <= 12:
        raise ValueError("cluster_batch_size must be between 1 and 12")
    if not 1 <= period_days <= 90 or not 1 <= max_periods <= 90:
        raise ValueError("period_days and max_periods must be between 1 and 90")
    if step_budget_usd is not None and (budget_usd is None or not math.isfinite(step_budget_usd)
            or step_budget_usd <= 0 or step_budget_usd > budget_usd):
        raise ValueError("step_budget_usd requires a positive value no greater than budget_usd")
    if budget_usd is not None:
        if not math.isfinite(budget_usd) or budget_usd <= 0:
            raise ValueError("budget_usd must be finite and positive")
        if max_periods != 1 or reports:
            raise ValueError("A bounded spending retry requires max_periods=1 and reports=False")
    if (stop - begin).total_seconds() % 86400:
        raise ValueError("Retrospective processing requires a whole-day interval")
    if "capture_cutoff" not in manifest:
        manifest["capture_cutoff"] = datetime.now(timezone.utc).isoformat()
    captured = parse_dt(manifest["capture_cutoff"])
    journal = manifest.setdefault("processing", {})
    expected_periods = {}
    planned = begin
    while planned < stop:
        period_end = min(stop, planned + timedelta(days=period_days))
        expected_periods[planned] = period_end
        planned = period_end
    for recorded_start, entry in journal.items():
        start_at = parse_dt(recorded_start)
        if (start_at not in expected_periods or parse_dt(entry["start"]) != start_at
                or parse_dt(entry["end"]) != expected_periods[start_at]):
            raise ValueError("Processing period boundaries are frozen once journaled; resume with the original period_days")
    if period_index is not None:
        if not 0 <= period_index < len(expected_periods):
            raise ValueError("period_index must select an existing frozen window")
        if max_periods != 1 or reports:
            raise ValueError("Explicit window sampling requires max_periods=1 and reports=False")
    with SessionLocal() as db:
        runtime = resolve(db)
        pack, preset = runtime.default_pack, runtime.monitor_preset
        from services.config.store import ConfigView
        preset_body = None
        if budget_usd is not None and preset:
            preset_body = json.loads(json.dumps(ConfigView(db, pack).body("preset", preset)))
            caps = preset_body.setdefault("caps", {})
            configured = caps.get("budget_usd")
            caps["budget_usd"] = min(float(configured), budget_usd) if configured is not None else budget_usd
            caps["max_fan_out"] = max(int(caps.get("max_fan_out", 200)), max_items)
            caps["max_concurrency"] = decision_concurrency
            if step_budget_usd is not None:
                caps["step_budget_usd"] = min(step_budget_usd, caps["budget_usd"])
        if budget_workflow:
            from db.llm_models import Budget
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+", budget_workflow):
                raise ValueError("Invalid budget workflow name")
            bound = db.scalar(select(Budget).where(Budget.scope == "workflow",
                Budget.scope_key == f"{pack}/{budget_workflow}@0", Budget.period == "total", Budget.hard.is_(True)))
            if bound is None:
                raise ValueError("The completion workflow must already have an explicit hard total budget")
            if preset_body is None:
                preset_body = json.loads(json.dumps(ConfigView(db, pack).body("preset", preset)))
            preset_body["name"] = budget_workflow
        report_presets = [(row.key, row.body) for row in ConfigView(db, pack).list("preset")
                          if any(step.get("block") == "products.digest" for step in row.body.get("steps", []))] if reports else []
    if not preset:
        raise ValueError("No monitoring workflow configured for this workspace")
    namespace = f"history-{manifest['dataset']}"
    processed = 0
    cursor = list(expected_periods)[period_index] if period_index is not None else begin
    process_stop = expected_periods[cursor] if period_index is not None else stop
    while cursor < process_stop and processed < max_periods:
        boundary = min(stop, cursor + timedelta(days=period_days))
        days = (boundary - cursor).days
        key = cursor.isoformat()
        existing = journal.get(key, {})
        if existing.get("status") == "succeeded":
            cursor = boundary
            continue
        if existing.get("run_id"):
            with SessionLocal() as db:
                stored = db.get(WorkflowRun, existing["run_id"])
                state = stored.status if stored else None
            if state in ("running", "queued", "pending"):
                return {"manifest": str(path), "status": "waiting", "run_id": existing["run_id"], "period": key}
            if state and not retry_failed and existing.get("status") != "partial_capacity":
                return {"manifest": str(path), "status": "needs_retry", "run_id": existing["run_id"],
                        "run_status": state, "note": "Inspect terminal run; --retry-failed authorizes another attempt"}
            if defer_incomplete and existing.get("incomplete_stages") and state not in ("running", "queued", "pending"):
                with SessionLocal() as db:
                    stored = db.get(WorkflowRun, existing["run_id"])
                    prior_selection = (stored.params or {}).get("source_item_ids", []) if stored else []
                if prior_selection:
                    existing["deferred_item_ids"] = list(dict.fromkeys([
                        *existing.get("deferred_item_ids", []), *prior_selection]))
                    attempts = existing.setdefault("deferred_attempts", [])
                    if not any(row["run_id"] == existing["run_id"] for row in attempts):
                        attempts.append({"run_id": existing["run_id"], "item_ids": prior_selection,
                            "incomplete_stages": existing["incomplete_stages"]})
        from db.types import new_id
        run_id = new_id("run")
        clock = Clock.retrospective(boundary - timedelta(microseconds=1), captured_at=captured, window_days=days)
        from services.evidence.snapshots import ids_in_window
        with SessionLocal() as db:
            eligible = ids_in_window(db, clock)
            eligible = list(db.scalars(select(SourceItem.item_id).where(SourceItem.item_id.in_(eligible),
                SourceItem.kind.notin_(("price_bar", "site_section"))).order_by(SourceItem.published_at, SourceItem.item_id)))
        completed = existing.get("completed_item_ids", [])
        completed_set = set(completed)
        remaining = [iid for iid in eligible if iid not in completed_set]
        deferred = [iid for iid in existing.get("deferred_item_ids", []) if iid in remaining]
        if defer_incomplete and intake_enabled:
            intake_pending = [row for row in existing.get("intake_pending", []) if row.get("unit") in remaining]
            deferred = list(dict.fromkeys([*deferred, *(row["unit"] for row in intake_pending)]))
            existing["deferred_item_ids"] = deferred
            existing["deferred_intake_reasons"] = intake_pending
        deferred_set = set(deferred)
        available = [iid for iid in remaining if (iid in deferred_set if retry_deferred else iid not in deferred_set)]
        if retry_item_ids is not None:
            if (not retry_deferred or len(retry_item_ids) > 1000
                    or len(retry_item_ids) != len(set(retry_item_ids))
                    or not set(retry_item_ids).issubset(deferred_set)):
                raise ValueError("retry_item_ids must be unique recorded deferred IDs in this frozen period")
            available = [iid for iid in available if iid in set(retry_item_ids)]
        if retry_deferred and not available:
            _write(path, manifest)
            return {"manifest": str(path), "status": "no_deferred_items", "period": key}
        if not available and remaining:
            _write(path, manifest)
            return {"manifest": str(path), "status": "pending_deferred_items", "period": key,
                    "remaining_items": len(remaining), "deferred_items": len(deferred),
                    "note": "Unfinished items remain pending; use --retry-deferred after inspecting their recorded reasons."}
        selected = available[:max_items]
        full_review_after_unresolved_intake = [row["unit"] for row in existing.get("intake_pending", [])
            if row.get("unit") in selected] if retry_deferred and not intake_enabled else []
        sampling = None if period_index is None else {"selection": "chronological_prefix",
            "period_index": period_index, "preceding_incomplete_periods": sum(
                journal.get(at.isoformat(), {}).get("status") != "succeeded" for at in expected_periods if at < cursor)}
        journal[key] = {**existing, "run_id": run_id, "status": "starting", "start": cursor.isoformat(),
            "end": boundary.isoformat(), "eligible_items": len(eligible), "selected_items": len(selected),
            "remaining_items": len(remaining), "completed_item_ids": completed,
            "deferred_item_ids": deferred, "unattempted_items": len(remaining) - len(deferred),
            "incomplete_stages": [], "error": None, "cost_usd": None,
            "requested_budget_usd": budget_usd, "sampling": sampling,
            "full_review_after_unresolved_intake": full_review_after_unresolved_intake}
        _write(path, manifest)
        params = {"skip_sync": True, "research_historical": True, "replay_namespace": namespace,
                  "historical_dataset": manifest["dataset"], "implications": False,
                  "analyst": (period_index is None or complete_period) and len(remaining) <= len(selected),
                  "source_item_ids": selected, "max_items": max_items,
                  "research_decisions": {"cluster_max_items": max_items,
                    "ranking_max_candidates": max(200, max_items),
                    "attribution_concurrency": decision_concurrency, "triage_concurrency": decision_concurrency,
                    "assessment_concurrency": decision_concurrency, "judge_concurrency": decision_concurrency,
                    "routing_concurrency": decision_concurrency,
                    "intake_enabled": intake_enabled, "intake_concurrency": decision_concurrency,
                    "cluster_batch_size": cluster_batch_size,
                    **({"cluster_batch_profile": "cluster_batch", "cluster_batch_context_chars": cluster_batch_size * 6000}
                        if cluster_batch_size > 1 else {})}}
        if sampling is not None:
            params["historical_sampling"] = sampling
        try:
            if budget_usd is not None:
                from services.llm.budget import set_budget
                with SessionLocal() as db:
                    # The gateway checks this run-scoped ledger ceiling under its spend lock,
                    # including concurrent fan-out reservations. Never change global limits.
                    run_budget = set_budget(db, scope="run", scope_key=run_id, period="total",
                                            cap_usd=preset_body["caps"]["budget_usd"], action="skip_llm")
                    run_budget.hard = True
                    db.commit()
            result = await engine.run_preset(pack, preset, clock=clock, params=params,
                trigger="replay", triggered_by="cli:historical-process", run_id=run_id,
                preset_body=preset_body)
            journal[key].update({"status": result.get("status"), "cost_usd": result.get("cost_usd"), "error": result.get("error")})
            with SessionLocal() as db:
                step_rows = list(db.scalars(select(StepRun).where(StepRun.run_id == run_id)))
                incomplete = [{"step": r.step, "status": r.status, "detail": r.detail} for r in step_rows
                    if r.status in ("failed", "abstained") or any((r.detail or {}).get(k) for k in
                        ("pending", "deferred_by_capacity", "over_cap", "pending_selection_capacity"))
                    or ((r.detail or {}).get("attribution") or {}).get("pending")]
            from services.ingest.completion import account_run
            with SessionLocal() as db:
                accounting = account_run(db, run_id, selected, f"replay:{pack}:{namespace}")
            journal[key]["source_accounting"] = accounting
            journal[key]["synthesis_pending"] = accounting.get("synthesis_pending", [])
            journal[key]["incomplete_stages"] = incomplete
            intake_decisions = {}
            for step_row in step_rows:
                if step_row.status == "succeeded":
                    intake_decisions.update(((step_row.detail or {}).get("intake") or {}).get("dispositions") or {})
            terminal_intake = [iid for iid in accounting["completed_item_ids"]
                if intake_decisions.get(iid) in ("background", "exclude")]
            previous_terminal = existing.get("intake_terminal_item_ids", [])
            journal[key]["intake_terminal_item_ids"] = list(dict.fromkeys([*previous_terminal, *terminal_intake]))
            previous_downstream = existing.get("downstream_completed_item_ids",
                [iid for iid in completed if iid not in set(previous_terminal)])
            journal[key]["downstream_completed_item_ids"] = previous_downstream
            for disposition in ("background", "exclude"):
                field = f"intake_{disposition}_item_ids"
                journal[key][field] = list(dict.fromkeys([*existing.get(field, []),
                    *[iid for iid in terminal_intake if intake_decisions[iid] == disposition]]))
            proved = accounting["completed_item_ids"]
            pending_items = accounting["deferred_item_ids"]
            journal[key]["completed_item_ids"] = list(dict.fromkeys([*completed, *proved]))
            journal[key]["downstream_completed_item_ids"] = list(dict.fromkeys([
                *previous_downstream, *[iid for iid in proved if iid not in set(terminal_intake)]]))
            journal[key]["remaining_items"] = len(remaining) - len(proved)
            journal[key].setdefault("runs", []).append({"id": run_id, "status": result.get("status"),
                "cost_usd": result.get("cost_usd"), "selected_items": len(selected),
                "selected_item_ids": selected, "incomplete_stages": incomplete,
                "source_accounting": accounting,
                "intake_terminal_items": len(terminal_intake), "intake_dispositions": intake_decisions,
                "retry_deferred": retry_deferred,
                "full_review_item_ids": selected if retry_deferred and not intake_enabled else []})
            journal[key]["deferred_item_ids"] = [iid for iid in deferred if iid not in proved]
            if pending_items:
                journal[key]["status"] = "incomplete_deferred" if defer_incomplete else "incomplete"
                if defer_incomplete:
                    journal[key]["deferred_item_ids"] = list(dict.fromkeys([
                        *journal[key]["deferred_item_ids"], *pending_items]))
            elif journal[key]["remaining_items"]:
                journal[key]["status"] = "partial_capacity"
            elif accounting.get("synthesis_pending"):
                journal[key]["status"] = "synthesis_pending"
            elif sampling is not None and not complete_period:
                journal[key]["status"] = "sampled_complete"
            journal[key]["deferred_item_ids"] = [iid for iid in journal[key]["deferred_item_ids"]
                if iid not in set(journal[key]["completed_item_ids"])]
            journal[key]["unattempted_items"] = journal[key]["remaining_items"] - len(journal[key]["deferred_item_ids"])
            if reports and journal[key]["status"] == "succeeded":
                report_results = []
                for report_key, report_body in report_presets:
                    report_body = json.loads(json.dumps(report_body))
                    for report_step in report_body.get("steps", []):
                        if report_step.get("block") == "products.digest":
                            report_step["params"] = {**report_step.get("params", {}), "days": days}
                    report = await engine.run_preset(pack, report_key, clock=clock, params=params,
                        trigger="replay", triggered_by="cli:historical-process", preset_body=report_body)
                    report_results.append({"preset": report_key, "run_id": report["id"], "status": report["status"]})
                journal[key]["reports"] = report_results
                if any(r["status"] != "succeeded" for r in report_results):
                    journal[key]["status"] = "report_failed"
        except Exception as exc:
            journal[key].update({"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:600]})
            if defer_incomplete:
                journal[key]["deferred_item_ids"] = list(dict.fromkeys([*deferred, *selected]))
                journal[key]["status"] = "incomplete_deferred"
                journal[key]["unattempted_items"] = len(remaining) - len(journal[key]["deferred_item_ids"])
                journal[key].setdefault("runs", []).append({"id": run_id, "status": "failed",
                    "selected_item_ids": selected, "error": journal[key]["error"], "retry_deferred": retry_deferred,
                    "full_review_item_ids": selected if retry_deferred and not intake_enabled else []})
        _write(path, manifest)
        processed += 1
        if journal[key]["status"] != "succeeded":
            break  # later periods must not run with missing earlier context unnoticed
        cursor = boundary
    return {"manifest": str(path), "namespace": namespace, "capture_cutoff": captured.isoformat(),
            "processed_this_run": processed, "periods": {k: {a: b for a, b in v.items() if a not in ("completed_item_ids", "incomplete_stages")} for k, v in journal.items()},
            "note": ("Explicit chronological-prefix window sample; incomplete earlier windows and unselected items remain unprocessed. "
                     if period_index is not None else "") +
                    "Retrospective analysis of later-captured content; no historical live-detection claim or live delivery."}
