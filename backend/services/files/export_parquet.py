"""Scheduled Parquet snapshots under ``/data/tables/<table>/snapshot=<ts>/`` for sandbox analysis and Databricks
(F-interfaces: nightly Parquet export). Immutable, named by time; written with DuckDB's Postgres scanner-free path
(rows fetched via SQLAlchemy, written by DuckDB)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import or_, select, union

from db.base import SessionLocal
from db.data_models import Evidence, Feature, PriceBar
from db.insight_models import Alert, DecisionLog, Insight, Story, SuppressionLog
from db.kg_models import Edge, Node
from db.llm_models import LLMCall
from db.platform_models import Connection, SourceItem
from db.types import sha256
from db.workflow_models import WorkflowRun
from infra.workspace import current_scope

TABLES = ["insights", "items", "stories", "evidence", "features", "price_bars", "suppression_log", "decision_log",
          "alerts", "kg_nodes", "kg_edges", "workflow_runs", "llm_calls"]


def export(out_root: Path, tables: list[str] | None = None, *, pack: str = "frontier", as_of: datetime | None = None) -> dict[str, int]:
    import duckdb

    if any(t not in TABLES for t in (tables or TABLES)):
        raise ValueError("only catalogued tables may be exported")

    as_of = as_of or datetime.now(timezone.utc)
    ts = as_of.strftime("%Y%m%dT%H%M%S%fZ")
    namespace = "live:" + pack
    node_ids = select(Node.id).where(Node.pack == pack)
    connections = select(Connection.connection_id).where(Connection.tags.contains([pack]))
    items = select(SourceItem.item_id).where(SourceItem.connection_id.in_(connections))
    story_ids = select(Story.id).where(Story.pack == pack, Story.namespace == namespace)
    insight_ids = select(Insight.id).where(Insight.pack == pack, Insight.namespace == namespace)
    queries = {
        "insights": select(Insight).where(Insight.pack == pack, Insight.namespace == namespace, Insight.available_at <= as_of),
        "stories": select(Story).where(Story.pack == pack, Story.namespace == namespace, Story.first_seen_at <= as_of),
        "kg_nodes": select(Node).where(Node.pack == pack, Node.created_at <= as_of),
        "kg_edges": select(Edge).where(Edge.src.in_(node_ids), Edge.recorded_at <= as_of),
        "items": select(SourceItem).where(SourceItem.item_id.in_(items), SourceItem.available_at <= as_of),
        "evidence": select(Evidence).where(or_(Evidence.meta["pack"].astext == pack, Evidence.source_item_id.in_(items)), Evidence.available_at <= as_of),
        "features": select(Feature).where(Feature.entity.in_(node_ids), Feature.available_at <= as_of),
        "price_bars": select(PriceBar).where(PriceBar.available_at <= as_of),
        "suppression_log": select(SuppressionLog).where(SuppressionLog.created_at <= as_of, SuppressionLog.unit_id.in_(union(story_ids, insight_ids))),
        "decision_log": select(DecisionLog).where(DecisionLog.namespace == namespace, DecisionLog.t0 <= as_of),
        "alerts": select(Alert).where(Alert.namespace == namespace, Alert.created_at <= as_of),
        "workflow_runs": select(WorkflowRun).where(WorkflowRun.preset.startswith(pack + "/"), WorkflowRun.created_at <= as_of),
        "llm_calls": select(LLMCall).where(LLMCall.workflow.startswith(pack + "/"), LLMCall.ts <= as_of),
    }
    scope = current_scope()
    owner_key = sha256(scope.user_id)[:24] if scope.user_id else "shared"
    root = out_root / "tables" / "workspaces" / sha256(scope.workspace_id)[:24] / owner_key
    stats = {}
    con = duckdb.connect()
    for t in tables or TABLES:
        with SessionLocal() as db:
            rows = [{col.name: getattr(row, col.name) for col in row.__table__.columns} for row in db.scalars(queries[t])]
        d = root / sha256(pack)[:24] / t / f"snapshot={ts}"
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "rows.jsonl"
        tmp.write_text("\n".join(json.dumps(dict(r), default=str) for r in rows))
        parquet = d / "part-0.parquet"
        if rows:
            source_path = str(tmp).replace("'", "''")
            target_path = str(parquet).replace("'", "''")
            con.execute(f"COPY (SELECT * FROM read_json_auto('{source_path}')) TO '{target_path}' (FORMAT PARQUET)")
        from services.ops.recovery import file_digest
        manifest = {"workspace_id": scope.workspace_id, "visibility": "private" if scope.user_id else "workspace", "owner_id": scope.user_id, "packs": [pack], "as_of": as_of.isoformat(), "table": t, "rows": len(rows),
                    "files": {parquet.name: file_digest(parquet)} if rows else {}}
        (d / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))
        tmp.unlink()
        stats[t] = len(rows)
    con.close()
    return stats


def scoped_view(data_root: Path, target: Path, *, packs: list[str], as_of: datetime) -> Path:
    """Materialize only checksummed, eligible pack snapshots into a sandbox's readonly input mount."""
    import shutil

    from services.ops.recovery import file_digest
    from services.workflow.clock import parse_dt

    root = data_root / "tables"
    target.mkdir(parents=True, exist_ok=True)
    for path in root.rglob("manifest.json") if root.exists() else []:
        if path.is_symlink() or root.resolve() not in path.resolve().parents:
            continue
        manifest = json.loads(path.read_text())
        if not eligible_manifest(manifest):
            continue
        at = parse_dt(manifest.get("as_of"))
        if not at or at > as_of or not manifest.get("packs") or not set(manifest["packs"]) <= set(packs):
            continue
        for name, digest in manifest.get("files", {}).items():
            src = path.parent / name
            if src.name != name or src.is_symlink() or not src.is_file() or file_digest(src) != digest:
                raise ValueError("invalid scoped snapshot manifest")
            dst = target / path.parent.relative_to(root) / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    return target


def eligible_manifest(manifest: dict) -> bool:
    scope = current_scope()
    return (manifest.get("workspace_id") == scope.workspace_id
            and (manifest.get("visibility") == "workspace" or
                 (manifest.get("visibility") == "private" and scope.user_id is not None
                  and manifest.get("owner_id") == scope.user_id)))
