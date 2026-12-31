"""Command line: ``uv run python -m services.cli <command>`` (the Makefile targets call these).

    register              import packs, load the register (entities, exposure, theses), reconcile connections
    backfill --days N     sync every enabled connection with a backfill window, then build panels
    coverage [--days N]   write docs/coverage.md
    pack-export PACK      write a pack from the DB back to git layout (+ the frozen register snapshot)
    register-import PATH  import a frozen register snapshot into an empty database
    eval [--gate] [--cache-only] [--scripted] [--candidate JSON]
                          regenerate docs/eval_numbers.json; --gate evaluates the working-tree change vs the champion
    eval-record [--live] [--probes]   freeze the current prompts/models/rules as the gate champion
    golden-replay [--date YYYY-MM-DD] replay a recorded day from the LLM cache with pinned versions ($0)
    gold-import PATH [--rater R] [--split S] / gold-export PATH   gold labels as CSV or JSONL
    gold-jury [--limit N]               cross-family jury labels for unlabelled stories (gateway; cache_only in CI)
    gold-kappa                          Cohen's / Fleiss' kappa report
    gate-recall-sample [--n N] [--out PATH]   random suppressed units to label (split gate_recall)
    settle                              daily settlement + scorecards + decay watch, now
    purge PERSON_ID --actor A [--reason R]    GDPR erasure with a hashed tombstone
    retention [--days N]                apply the retention policy now
    ops-check                           dead-man + canary + watchdog checks (run from host cron, outside the worker)
    showcase                            write docs/showcase.md (five insights and what happened next)

Full end-to-end runs (live network, real LLM spend) happen only when the operator runs them.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import settings
from db.base import SessionLocal


def cmd_register(args) -> dict:
    from db.workspace_models import Workspace
    from infra.workspace import workspace_id
    from services.boot import bootstrap
    from services.config import store
    from services.config.import_export import import_pack
    from services.kg.reconcile import reconcile
    from services.kg.seed import load_register
    from services.workspaces.runtime import resolve
    with SessionLocal() as db:
        legacy = db.get(Workspace, workspace_id()).created_by == "migration"
        args.pack = args.pack or resolve(db).default_pack
        if legacy:
            out = bootstrap()
        else:
            path = settings.PACKS_DIR / args.pack
            if path.is_dir():
                out = {"imported": import_pack(db, path)}
            else:
                store.get_active(db, args.pack, "pack", args.pack, fallback_global=False)
                out = {"imported": 0}
            db.commit()
    from services.workflow.clock import parse_dt

    with SessionLocal() as db:
        out["register"] = load_register(db, args.pack, recorded_at=parse_dt(args.seed_as_of))
        out["reconcile"] = reconcile(db, pack=args.pack)
        db.commit()
    return out


async def _backfill(days: int, tags: list[str] | None, limit: int | None, run_pipeline: bool = True) -> dict:
    from sqlalchemy import select

    from db.platform_models import Connection
    from infra.connectors.runtime import sync_connection
    from services.features.prices import build_panel

    started = datetime.now(timezone.utc)

    with SessionLocal() as db:
        q = select(Connection.connection_id, Connection.tags).where(Connection.is_enabled.is_(True),
                                                                    Connection.category != "mcp")
        ids = [cid for cid, t in db.execute(q) if not tags or set(tags) <= set(t or [])][: limit or None]
    results = {}
    for cid in ids:
        try:
            r = await sync_connection(cid, trigger="backfill", backfill_days=days)
            results[cid] = {"status": r["status"], "new": r.get("new", 0)}
        except Exception as exc:  # noqa: BLE001 - keep going; the run record has the error
            results[cid] = {"status": "failed", "error": str(exc)[:200]}
    with SessionLocal() as db:
        bars = build_panel(db)
        db.commit()
    out = {"connections": len(ids), "price_bars": bars, "results": results}
    from services.workspaces.runtime import resolve
    with SessionLocal() as db:
        runtime = resolve(db)
    out.update(await _post_sync(started, days, pack=runtime.default_pack))
    if run_pipeline and runtime.monitor_preset:
        from services.workflow import engine
        from services.workflow.clock import Clock

        try:
            run = await engine.run_preset(runtime.default_pack, runtime.monitor_preset, clock=Clock.live(window_days=days),
                                          params={"skip_sync": True}, trigger="api", triggered_by="cli:backfill")
            out["pipeline"] = {"run_id": run["id"], "status": run["status"], "cost_usd": run["cost_usd"],
                               "error": run.get("error")}
        except Exception as exc:  # noqa: BLE001 - report, the sync results above still stand
            out["pipeline"] = {"status": "failed", "error": str(exc)[:300]}
    elif run_pipeline:
        out["pipeline"] = {"status": "skipped", "reason": "no default monitoring workflow configured"}
    return out


async def _post_sync(started: datetime, days: int, pack: str) -> dict:
    """After the connector syncs: backfill triage through Message Batches (batch price; the pipeline's triage is
    then a cache hit), Form D, fundamentals, discovery. Each step reports its own failure; none blocks the rest."""
    from sqlalchemy import select

    from db.insight_models import Story

    out: dict = {}

    async def guard(name, coro_fn):
        try:
            out[name] = await coro_fn()
        except Exception as exc:  # noqa: BLE001 - keep going; report the step's error
            out[name] = {"status": "failed", "error": str(exc)[:300]}

    with SessionLocal() as db:
        story_ids = list(db.execute(select(Story.id).where(Story.first_seen_at >= started)).scalars())

    async def triage():
        if not story_ids:
            return {"status": "skipped", "reason": "no new stories (stories are created by the pipeline's cluster "
                                                  "step; the pipeline's own triage runs instead)"}
        from services.llm.batches import triage_backfill

        return await triage_backfill(pack, story_ids)

    async def form_d():
        from services.ingest.form_d import ingest_form_d

        return await ingest_form_d(since=started - timedelta(days=days))

    async def fundamentals():
        from services.ingest.fundamentals_sync import sync_fundamentals

        return await sync_fundamentals()

    async def discovery():
        from services.ingest.discovery_jobs import run_discovery

        return await run_discovery()

    from services.config import store
    from services.workspaces.runtime import resolve
    with SessionLocal() as db:
        enabled = set(resolve(db).periodic_tasks)
        has_triage = store.ConfigView(db, pack).has("prompt", "news_triage")
    if has_triage or not story_ids:
        await guard("triage_batches", triage)
    else:
        out["triage_batches"] = {"status": "skipped", "reason": "no triage prompt configured"}
    if "ingest.form_d" in enabled:
        await guard("form_d", form_d)
    if "ingest.fundamentals" in enabled:
        await guard("fundamentals", fundamentals)
    if enabled & {"ingest.discovery_daily", "ingest.discovery_weekly"}:
        await guard("discovery", discovery)
    return out


def cmd_backfill(args) -> dict:
    return asyncio.run(_backfill(args.days, args.tags, args.limit, run_pipeline=not args.no_pipeline))


def cmd_historical_collect(args) -> dict:
    from services.ingest.historical import collect
    return asyncio.run(collect(dataset=args.dataset, start=args.start, end=args.end, days=args.days,
        sources=args.sources, connection_ids=args.connections, execute=args.execute, max_records=args.max_records,
        concurrency=args.concurrency, out=args.out, retry_complete=args.retry_complete,
        connection_timeout=args.connection_timeout))


def cmd_historical_process(args) -> dict:
    from services.ingest.historical import process
    return asyncio.run(process(manifest_path=args.manifest, period_days=args.period_days,
        max_periods=args.max_periods, reports=args.reports, retry_failed=args.retry_failed, max_items=args.max_items,
        budget_usd=args.budget_usd, period_index=args.period_index,
        defer_incomplete=args.defer_incomplete, retry_deferred=args.retry_deferred,
        decision_concurrency=args.decision_concurrency, complete_period=args.complete_period,
        intake_enabled=args.intake_enabled, budget_workflow=args.budget_workflow,
        cluster_batch_size=args.cluster_batch_size, step_budget_usd=args.step_budget_usd,
        retry_item_ids=args.retry_item_ids.split(",") if args.retry_item_ids else None))


def cmd_coverage(args) -> dict:
    from services.kg.coverage import report, write_markdown

    with SessionLocal() as db:
        rep = report(db, days=args.days)
    write_markdown(rep, settings.ROOT / "docs" / "coverage.md")
    return {"labs": len(rep["labs"]), "path": "docs/coverage.md"}


def cmd_pack_export(args) -> dict:
    from services.config.import_export import export_pack
    from services.kg.snapshot import export_snapshot

    out_dir = Path(args.out or settings.PACKS_DIR / args.pack)
    with SessionLocal() as db:
        n = export_pack(db, args.pack, out_dir)
        snap = export_snapshot(db, settings.ROOT / "data" / f"register_{args.pack}.json.gz")
    return {"objects": n, "snapshot": snap}


def cmd_register_import(args) -> dict:
    from services.kg.snapshot import import_snapshot

    with SessionLocal() as db:
        stats = import_snapshot(db, Path(args.path))
        db.commit()
    return stats


def cmd_eval(args) -> dict:
    from services.evals.run import run_all

    overrides = json.loads(Path(args.candidate).read_text()) if args.candidate else None
    out = run_all(gate=args.gate, cache_only=args.cache_only or settings.LLM_MODE == "cache_only",
                  scripted=args.scripted, overrides=overrides)
    return {"fingerprint": out["fingerprint"], "gate": out["gate"], "path": "docs/eval_numbers.json"}


def cmd_eval_record(args) -> dict:
    from services.evals.gate import record

    return asyncio.run(record(source="live" if args.live else "reference", probes=args.probes))


def cmd_golden_replay(args) -> dict:
    from services.evals.replay import golden_replay

    out = asyncio.run(golden_replay(args.date))
    if out["status"] != "reproduced":
        print(json.dumps(out, indent=2, default=str))
        raise SystemExit(f"golden replay {out['status']}: " + "; ".join(out.get("missing") or []))
    return out


def cmd_gold_import(args) -> dict:
    from services.evals import gold

    with SessionLocal() as db:
        out = gold.import_labels(db, args.path, rater=args.rater, split=args.split)
        db.commit()
    return out


def cmd_gold_export(args) -> dict:
    from services.evals import gold

    with SessionLocal() as db:
        return {"rows": gold.export_labels(db, args.path, audience=args.audience, split=args.split),
                "path": args.path}


def cmd_gold_jury(args) -> dict:
    from sqlalchemy import select

    from db.eval_models import GoldLabel
    from db.insight_models import Insight
    from services.evals import gold

    with SessionLocal() as db:
        done = {g.story_id for g in db.execute(select(GoldLabel).where(GoldLabel.rater.like("jury:%"))).scalars()}
        sids = [s for (s,) in db.execute(select(Insight.story_id).distinct()) if s not in done][: args.limit]
        out = asyncio.run(gold.jury_label(db, sids, audience=args.audience))
        db.commit()
    return out


def cmd_gold_kappa(args) -> dict:
    from services.evals import gold

    with SessionLocal() as db:
        return {"labels": gold.agreement(db, audience=args.audience),
                "material_vs_not": gold.agreement(db, audience=args.audience, binary=True)}


def cmd_retier(args) -> dict:
    """Re-apply the active materiality/scoring/routing rules to stored insights (dry run unless --apply)."""
    from services.insights.retier import retier

    with SessionLocal() as db:
        out = retier(db, pack=args.pack, apply=args.apply)
        if args.apply:
            db.commit()
    return out


def cmd_contributors(args) -> dict:
    """Assess contributors using the configured research mode and retain candidate decisions."""
    from services.kg import contributors

    with SessionLocal() as db:
        out = asyncio.run(contributors.compute_async(db, candidates=not args.no_candidates))
        db.commit()
    return out


def cmd_gate_recall_sample(args) -> dict:
    from services.evals import gold

    with SessionLocal() as db:
        out = gold.gate_recall_sample(db, args.n, out=args.out)
    out.pop("rows", None)
    return out


def cmd_settle(args) -> dict:
    from services.evals import settle

    return settle.daily()


def cmd_purge(args) -> dict:
    from services.ops import compliance

    return compliance.purge_person(args.person, actor=args.actor, reason=args.reason)


def cmd_retention(args) -> dict:
    from services.ops import compliance

    return compliance.apply_retention(args.days)


def cmd_ops_check(args) -> dict:
    from services.ops import canary, heartbeat, watchdog

    return {"dead_man": heartbeat.check_dead_man(), "watchdog": watchdog.run(), "canary": canary.check_latest()}


def cmd_showcase(args) -> dict:
    from services.evals import showcase

    with SessionLocal() as db:
        return showcase.write(db)


def _catalog_id(value):
    import re
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value):
        raise argparse.ArgumentTypeError("invalid catalog identifier")
    return value


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fundthesia")
    p.add_argument("--workspace", required=True, help="immutable target workspace ID")
    authority = p.add_mutually_exclusive_group(required=True)
    authority.add_argument("--user", help="existing member whose current workspace grants authorize this command")
    authority.add_argument("--service", action="store_true", help="explicit local workspace maintenance identity")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("register")
    r.add_argument("--pack", default=None, type=_catalog_id)
    r.add_argument("--seed-as-of", default=None, help="treat the curated seed as known from this date (replays)")
    b = sub.add_parser("backfill")
    b.add_argument("--days", type=int, default=90)
    b.add_argument("--tags", nargs="*")
    b.add_argument("--limit", type=int)
    b.add_argument("--no-pipeline", action="store_true", help="sync only; skip the configured monitoring workflow")
    hist = sub.add_parser("historical-collect", help="Fixed-window all-source collection with isolated cursors and coverage manifest")
    hist.add_argument("--dataset", required=True)
    hist.add_argument("--start")
    hist.add_argument("--end")
    hist.add_argument("--days", type=int, default=90)
    hist.add_argument("--sources", nargs="+")
    hist.add_argument("--connections", nargs="+")
    hist.add_argument("--execute", action="store_true", help="Actually fetch sources; default is an inventory-only dry run")
    hist.add_argument("--max-records", type=int, default=10000)
    hist.add_argument("--concurrency", type=int, default=2)
    hist.add_argument("--connection-timeout", type=int, default=900)
    hist.add_argument("--retry-complete", action="store_true")
    hist.add_argument("--out")
    hp = sub.add_parser("historical-process", help="Chronological research on a frozen historical collection")
    hp.add_argument("--manifest", required=True)
    hp.add_argument("--period-days", type=int, default=7)
    hp.add_argument("--max-periods", type=int, default=1)
    hp.add_argument("--max-items", type=int, default=150, help="Maximum source items in one resumable period batch")
    hp.add_argument("--budget-usd", type=float, help="Lower the run spending cap for one batch; requires max-periods=1 without reports")
    hp.add_argument("--period-index", type=int, help="Explicit zero-based weekly-window sample; one batch, no reports or period synthesis")
    hp.add_argument("--defer-incomplete", action="store_true", help="Queue unfinished selected items explicitly so a later batch can process unseen items; never marks them complete")
    hp.add_argument("--retry-deferred", action="store_true", help="Select previously deferred items instead of unseen items, preserving cached successful unit decisions")
    hp.add_argument("--retry-item-ids", help="Explicit comma-separated subset of recorded deferred IDs; requires --retry-deferred")
    hp.add_argument("--step-budget-usd", type=float, help="Explicit per-run step override, bounded by --budget-usd; shared defaults unchanged")
    hp.add_argument("--decision-concurrency", type=int, default=1, help="Concurrent independent model calls (1–32, per-stage bounded); event membership remains ordered")
    hp.add_argument("--complete-period", action="store_true", help="Run period synthesis only when the last remaining source batch clears; deferred work prevents completion")
    hp.add_argument("--intake-enabled", action="store_true", help="Use model-owned source intake before attribution; retain separate intake/downstream counts")
    hp.add_argument("--budget-workflow", help="Use an existing hard workflow-total budget shared by all completion attempts")
    hp.add_argument("--cluster-batch-size", type=int, default=1, help="Optional ordered model event assignment batches (1–12); model owns duplicate/event decisions")
    hp.add_argument("--reports", action="store_true")
    hp.add_argument("--retry-failed", action="store_true")
    c = sub.add_parser("coverage")
    c.add_argument("--days", type=int, default=90)
    e = sub.add_parser("pack-export")
    e.add_argument("pack")
    e.add_argument("--out")
    ri = sub.add_parser("register-import")
    ri.add_argument("path")
    ev = sub.add_parser("eval")
    ev.add_argument("--gate", action="store_true")
    ev.add_argument("--cache-only", action="store_true")
    ev.add_argument("--scripted", action="store_true", help="L3 with scripted models (fresh DB / CI only)")
    ev.add_argument("--candidate", help='JSON overrides, e.g. {"prompt:news_reader": "path/to/prompt.md"}')
    er = sub.add_parser("eval-record")
    er.add_argument("--live", action="store_true", help="record through the gateway (spends)")
    er.add_argument("--probes", action="store_true", help="also record blinded reads (with --live)")
    gr = sub.add_parser("golden-replay")
    gr.add_argument("--date", default=None)
    gi = sub.add_parser("gold-import")
    gi.add_argument("path")
    gi.add_argument("--rater")
    gi.add_argument("--split")
    ge = sub.add_parser("gold-export")
    ge.add_argument("path")
    ge.add_argument("--audience")
    ge.add_argument("--split")
    gj = sub.add_parser("gold-jury")
    gj.add_argument("--limit", type=int, default=150)
    gj.add_argument("--audience", default="investment")
    gk = sub.add_parser("gold-kappa")
    gk.add_argument("--audience", default="investment")
    gs = sub.add_parser("gate-recall-sample")
    gs.add_argument("--n", type=int, default=50)
    gs.add_argument("--out", default=str(settings.ROOT / "data" / "labels" / "gate_recall_sample.csv"))
    co = sub.add_parser("contributors")
    co.add_argument("--no-candidates", action="store_true", help="score only; do not file register candidates")
    rr = sub.add_parser("retier")
    rr.add_argument("--pack", default="frontier", type=_catalog_id)
    rr.add_argument("--apply", action="store_true", help="write the new tiers (default: dry run)")
    sub.add_parser("settle")
    pu = sub.add_parser("purge")
    pu.add_argument("person")
    pu.add_argument("--actor", required=True)
    pu.add_argument("--reason", default="GDPR erasure request")
    rt = sub.add_parser("retention")
    rt.add_argument("--days", type=int, default=None)
    sub.add_parser("ops-check")
    sub.add_parser("showcase")
    args = p.parse_args(argv)
    fn = {"historical-process": cmd_historical_process, "historical-collect": cmd_historical_collect, "register": cmd_register, "backfill": cmd_backfill, "coverage": cmd_coverage,
          "pack-export": cmd_pack_export, "register-import": cmd_register_import, "eval": cmd_eval,
          "eval-record": cmd_eval_record, "golden-replay": cmd_golden_replay, "gold-import": cmd_gold_import,
          "gold-export": cmd_gold_export, "gold-jury": cmd_gold_jury, "gold-kappa": cmd_gold_kappa,
          "gate-recall-sample": cmd_gate_recall_sample, "settle": cmd_settle, "purge": cmd_purge,
          "retention": cmd_retention, "retier": cmd_retier, "contributors": cmd_contributors, "ops-check": cmd_ops_check, "showcase": cmd_showcase}[args.cmd]
    from infra.workspace import WorkspaceAuthority, workspace_scope
    from services.auth.service import execution_principal, workspace_service
    with workspace_scope(args.workspace, args.user):
        if args.service:
            # Explicit legacy setup keeps Make/CI usable after a fresh migration
            # or disposable test schema reset. It grants no human membership.
            if args.workspace == "frontier":
                from services.workspaces import ensure_frontier
                with SessionLocal() as db:
                    ensure_frontier(db)
                    db.commit()
            with workspace_service(args.workspace):
                result = fn(args)
        else:
            principal = execution_principal()
            if principal.read_only or not principal.at_least("operator"):
                p.error("CLI maintenance requires a writable workspace operator")
            if args.cmd in {"register", "register-import", "gold-import", "purge", "retention"} and not principal.at_least("admin"):
                p.error("configuration imports, deletion and retention require a workspace administrator")
            with workspace_scope(args.workspace, args.user, authority=WorkspaceAuthority.for_principal(principal)):
                result = fn(args)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
