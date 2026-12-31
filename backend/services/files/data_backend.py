"""``DataBackend``: every stage mirrored read-only at ``/data/`` (v3 "Data as files").

Rendered from Postgres on read (never stale): items, stories, extracted (reader output), evidence, entities, features, insights,
suppressed, products, runs; ``tasks/`` and ``tables/`` are real files under ``DATA_ROOT``.

Rules: the clock hides files with ``available_at > as_of``; ``raw/`` and ``items/`` text is untrusted — a
non-reader caller gets metadata plus the reader's extracted facts, not the text; grep/glob are capped.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from fastapi import HTTPException
from sqlalchemy import or_, select

from db.background_models import BackgroundTask
from db.base import SessionLocal
from db.data_models import Evidence, Feature
from db.insight_models import Extraction, Insight, Product, Story, StoryItem, SuppressionLog
from db.kg_models import Node
from db.platform_models import Connection, SourceItem
from db.workflow_models import StepRun, WorkflowRun
from infra.workspace import current_scope
from services.files.projection import CapError, ProjectionBackend
from services.files.safe_paths import read_text

PER_DIR = 400


def _d(dt: datetime | None) -> str:
    return dt.strftime("%Y/%m/%d") if dt else "undated"


def _md(front: dict[str, Any], body: str) -> str:
    return "---\n" + yaml.safe_dump(front, sort_keys=False, allow_unicode=True, default_flow_style=False) + "---\n" + body


class DataBackend(ProjectionBackend):
    root = "/data"
    read_only = True

    def __init__(self, *, as_of: datetime, reader: bool = False, data_root: Path | None = None,
                 packs: list[str] | None = None, user_id: str | None = None):
        self.as_of, self.reader = as_of, reader
        self.packs = tuple(packs or ["frontier"])
        self.scope = current_scope()
        if self.scope.user_id is not None and user_id is not None and user_id != self.scope.user_id:
            raise PermissionError("data mount belongs to another user")
        self.user_id = self.scope.user_id or user_id
        from services.background.runner import data_root as dr

        self.data_root = data_root or Path(dr())

    # -- renderers ---------------------------------------------------------------
    def _item(self, it: SourceItem) -> str:
        front = {"item_id": it.item_id, "kind": it.kind, "url": it.url, "published_at": str(it.published_at),
                 "available_at": str(it.available_at), "entities": it.entities, "hash": it.content_hash,
                 "raw": f"/data/sources/{it.connection_id}/raw/{_d(it.available_at)}/{it.item_id}.json",
                 "untrusted": True}
        if self.reader:
            return _md(front, f"# {it.title or ''}\n\n{it.text or ''}")
        with SessionLocal() as db:
            sid = db.execute(select(StoryItem.story_id).where(StoryItem.item_id == it.item_id)).scalar()
            ext = db.execute(select(Extraction).where(Extraction.story_id == sid, Extraction.status == "ok",
                                                       Extraction.created_at <= self.as_of)
                             .order_by(Extraction.created_at.desc()).limit(1)).scalar_one_or_none() if sid else None
        facts = (ext.output or {}).get("facts", []) if ext else []
        body = (f"# {it.title or ''}\n\n[untrusted text withheld: reader output below]\n\n" +
                "\n".join(f"- {f.get('claim')} — \"{f.get('quote')}\"" for f in facts))
        return _md({**front, "story": sid, "extraction": ext.id if ext else None}, body)

    def _insight(self, i: Insight) -> str:
        front = {"insight_id": i.id, "type": i.type, "tier": i.tier, "status": i.status, "revision": i.revision,
                 "story": f"/data/stories/{_d(i.available_at)}/{i.story_id}.md", "available_at": str(i.available_at),
                 "evidence": [f"/data/evidence/{e}.json" for e in i.evidence_ids], "score_version": i.score_version}
        body = (f"# {i.claim}\n\nTier rationale: {i.tier_rationale}\n\nFalsifier: {i.falsifier}\n\n"
                f"Exposure: {json.dumps(i.exposure_paths[:6], default=str)}\n\nForecast: {i.forecast}\n")
        return _md(front, body)

    # -- tree --------------------------------------------------------------------------
    def _tree(self, prefix: str) -> dict[str, Callable[[], str]]:
        if current_scope() != self.scope:
            raise PermissionError("data mount belongs to another workspace or user")
        out: dict[str, Callable[[], str]] = {}
        want = prefix.rstrip("/")

        def wants(d: str) -> bool:
            return want in ("/data", "") or want.startswith(d) or d.startswith(want)

        with SessionLocal() as db:
            permitted_stories = select(Story.id).where(Story.pack.in_(self.packs), Story.first_seen_at <= self.as_of)
            permitted_nodes = select(Node.id).where(Node.pack.in_(self.packs), Node.created_at <= self.as_of)
            if wants("/data/items"):
                for it in db.execute(select(SourceItem).where(SourceItem.available_at <= self.as_of, SourceItem.connection_id.in_(
                    select(Connection.connection_id).where(or_(*[Connection.tags.contains([pack]) for pack in self.packs]))))
                                     .order_by(SourceItem.available_at.desc()).limit(PER_DIR)).scalars():
                    out[f"/data/items/{_d(it.available_at)}/{it.item_id}.md"] = (lambda x=it: self._item(x))
            if wants("/data/extracted"):
                # reader output (facts + verbatim quotes, or an abstention): safe for analysts, unlike items/ text
                for x in db.execute(select(Extraction).where(Extraction.created_at <= self.as_of, Extraction.story_id.in_(permitted_stories))
                                    .order_by(Extraction.created_at.desc()).limit(PER_DIR)).scalars():
                    unit = (x.item_ids or [x.story_id])[0]
                    out[f"/data/extracted/{x.insight_type or 'none'}/{_d(x.created_at)}/{unit}.json"] = (
                        lambda e=x: json.dumps({"extraction_id": e.id, "story": e.story_id, "items": e.item_ids,
                                                "reader": e.reader, "prompt_ref": e.prompt_ref, "status": e.status,
                                                "abstain_reason": e.abstain_reason, "output": e.output,
                                                "created_at": str(e.created_at)}, default=str, indent=1))
            if wants("/data/insights"):
                for i in db.execute(select(Insight).where(Insight.available_at <= self.as_of, Insight.pack.in_(self.packs))
                                    .order_by(Insight.available_at.desc()).limit(PER_DIR)).scalars():
                    out[f"/data/insights/{_d(i.available_at)}/{i.id}.md"] = (lambda x=i: self._insight(x))
            if wants("/data/stories"):
                for s in db.execute(select(Story).where(Story.first_seen_at <= self.as_of, Story.pack.in_(self.packs))
                                    .order_by(Story.first_seen_at.desc()).limit(PER_DIR)).scalars():
                    out[f"/data/stories/{_d(s.available_at or s.first_seen_at)}/{s.id}.md"] = (
                        lambda x=s: _md({"story_id": x.id, "sources": x.source_count, "entities": x.entities,
                                         "status": x.status, "triage": x.triage}, f"# {x.title}\n"))
            if wants("/data/evidence"):
                for e in db.execute(select(Evidence).where(Evidence.available_at <= self.as_of,
                    or_(Evidence.meta["pack"].astext.in_(self.packs),
                        Evidence.source_item_id.in_(select(SourceItem.item_id).where(SourceItem.connection_id.in_(
                            select(Connection.connection_id).where(or_(*[Connection.tags.contains([pack]) for pack in self.packs])))))))
                                    .order_by(Evidence.created_at.desc()).limit(PER_DIR)).scalars():
                    from services.evidence.access import require_private_access
                    try:
                        require_private_access(db, e)
                    except HTTPException as exc:
                        if exc.status_code != 404:
                            raise
                        continue
                    out[f"/data/evidence/{e.id}.json"] = lambda identifier=e.id: self._evidence(identifier)
            if wants("/data/entities"):
                for n in db.execute(select(Node).where(Node.created_at <= self.as_of, Node.pack.in_(self.packs), Node.redirect_to.is_(None))
                                    .limit(PER_DIR * 2)).scalars():
                    out[f"/data/entities/{n.kind}/{n.id.replace(':', '_')}.md"] = (
                        lambda x=n: _md({"id": x.id, "kind": x.kind, "tier": x.tier}, f"# {x.name}\n\n{json.dumps(x.attrs, default=str)}"))
            if wants("/data/features"):
                for f in db.execute(select(Feature).where(Feature.available_at <= self.as_of, Feature.entity.in_(permitted_nodes)).limit(PER_DIR)).scalars():
                    out.setdefault(f"/data/features/{f.entity.replace(':', '_')}/{f.name}.csv", self._feature_csv(f.entity,
                                                                                                                    f.name))
            if wants("/data/suppressed"):
                for s in db.execute(select(SuppressionLog).where(SuppressionLog.created_at <= self.as_of)
                                    .order_by(SuppressionLog.created_at.desc()).limit(PER_DIR)).scalars():
                    out[f"/data/suppressed/{_d(s.created_at)}/{s.id}.md"] = (
                        lambda x=s: _md({"unit": f"{x.unit_kind}:{x.unit_id}", "step": x.step, "rule": x.rule},
                                        x.reason))
            if wants("/data/products"):
                for p in db.execute(select(Product).where(Product.created_at <= self.as_of, Product.namespace.in_(["live:"+pack for pack in self.packs])).limit(PER_DIR)).scalars():
                    out[f"/data/products/{p.kind}/{_d(p.created_at)}/{p.id}.md"] = (
                        lambda x=p: _md({"id": x.id, "kind": x.kind, "status": x.status, "audience": x.audience},
                                        x.body))
            if wants("/data/runs"):
                for r in db.execute(select(WorkflowRun).where(WorkflowRun.created_at <= self.as_of,
                    or_(*[WorkflowRun.preset.like(pack+"/%") for pack in self.packs]))
                                    .order_by(WorkflowRun.created_at.desc()).limit(100)).scalars():
                    out[f"/data/runs/{r.id}/run.yaml"] = (lambda x=r: yaml.safe_dump({
                        "id": x.id, "preset": x.preset, "status": x.status, "fingerprint": x.fingerprint,
                        "cost_usd": x.cost_usd, "clock": x.clock}, sort_keys=False))
                    out[f"/data/runs/{r.id}/steps.json"] = (lambda x=r: self._steps(x.id))
        # Bulk files require a scope/as-of manifest. File mtime alone is not data eligibility.
        for sub in ("tasks", "tables"):
            base = self.data_root / sub
            if wants(f"/data/{sub}") and base.exists():
                for p in list(base.rglob("*"))[:PER_DIR]:
                    if (p.is_file() and not p.is_symlink()
                            and base.resolve() in p.resolve().parents
                            and p.stat().st_mtime <= self.as_of.timestamp()):
                        if sub == "tables":
                            manifest_path = p.parent / "manifest.json"
                            if not manifest_path.exists():
                                continue
                            if manifest_path.is_symlink():
                                continue
                            manifest = json.loads(manifest_path.read_text())
                            from services.files.export_parquet import eligible_manifest
                            if not eligible_manifest(manifest):
                                continue
                            from services.workflow.clock import parse_dt
                            cutoff = parse_dt(manifest.get("as_of"))
                            if cutoff is None or cutoff > self.as_of or not set(manifest.get("packs") or []) <= set(self.packs):
                                continue
                        else:
                            parts = p.relative_to(base).parts
                            if parts[0] == "workspaces":
                                from db.types import sha256
                                if len(parts) < 4 or parts[1] != sha256(self.scope.workspace_id)[:24]:
                                    continue
                                tid, task_path = parts[2], "/".join(parts[3:])
                            else:
                                if self.scope.workspace_id != "frontier":
                                    continue
                                tid, task_path = parts[0], "/".join(parts[1:])
                            with SessionLocal() as task_db:
                                task = task_db.get(BackgroundTask, tid)
                                if task is None or task.created_at > self.as_of or (self.user_id and task.user_id != self.user_id):
                                    continue
                                if (task.args or {}).get("__pack__", "frontier") not in self.packs:
                                    continue
                                from services.evidence.access import require_workflow_sources
                                try:
                                    require_workflow_sources(task_db, task.workflow_run_id)
                                except HTTPException as exc:
                                    if exc.status_code != 404:
                                        raise
                                    continue
                            # Never inject raw sandbox stdout into an agent with tools.
                            if not self.reader:
                                out[f"/data/tasks/{tid}/{task_path}"] = lambda: "[untrusted task output withheld; use a tool-less reader]"
                                continue
                        virtual_path = f"/data/tasks/{tid}/{task_path}" if sub == "tasks" else f"/data/{sub}/{p.relative_to(base)}"
                        if sub == 'tasks':
                            out[virtual_path] = lambda identifier=tid, file=p: self._task_file(identifier, file)
                            continue
                        out[virtual_path] = (
                            lambda x=p: read_text(self.data_root, x) if x.suffix != ".parquet"
                            else "[parquet: analyse with bg_spawn(kind='cmd', duckdb)]")
        return out

    def _evidence(self, identifier):
        from services.evidence.access import require_private_access
        with SessionLocal() as db:
            row = db.get(Evidence, identifier)
            if row is None:
                raise CapError('file_not_found')
            try:
                require_private_access(db, row)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                raise CapError('file_not_found') from exc
            return json.dumps({'id': row.id, 'kind': row.kind, 'value': row.value, 'url': row.url,
                'available_at': str(row.available_at), 'inputs': row.inputs, 'source_item': row.source_item_id}, default=str, indent=1)

    def _task_file(self, identifier, path):
        from services.evidence.access import require_workflow_sources
        with SessionLocal() as db:
            row = db.get(BackgroundTask, identifier)
            if row is None or (self.user_id and row.user_id != self.user_id):
                raise CapError('file_not_found')
            try:
                require_workflow_sources(db, row.workflow_run_id)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                raise CapError('file_not_found') from exc
            return read_text(self.data_root, path)

    def _feature_csv(self, entity: str, name: str) -> Callable[[], str]:
        def render() -> str:
            with SessionLocal() as db:
                rows = db.execute(select(Feature).where(Feature.entity == entity, Feature.name == name,
                                                        Feature.available_at <= self.as_of).order_by(Feature.as_of)).scalars()
                return "as_of,value,available_at,source_ev\n" + "\n".join(
                    f"{r.as_of.date()},{r.value},{r.available_at.isoformat()},{r.source_ev}" for r in rows)

        return render

    def _steps(self, run_id: str) -> str:
        with SessionLocal() as db:
            rows = db.execute(select(StepRun).where(StepRun.run_id == run_id, StepRun.fan_index.is_(None))).scalars()
            return json.dumps([{"step": s.step, "status": s.status, "in": s.items_in, "out": s.items_out,
                                "cost": s.cost_usd, "detail": s.detail} for s in rows], default=str, indent=1)
