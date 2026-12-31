"""``config`` (12: 10 + ``block_compile`` / ``block_repair``): domain packs as configuration. Writes only ever
create drafts; publishing needs approval and the eval gate; agents can never touch the policy layer, verifier gates or hard caps (those are not config)."""

from __future__ import annotations

import difflib
import json
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import select

from db.base import SessionLocal
from db.config_models import ConfigObject
from services.agents_v2.tools.base import TRUST_OPERATOR, Req, ToolContext, ToolError, ToolResult, tool
from services.config import store

CF = dict(family="config", provider="config store", evidence=False)
PROTECTED_KINDS = set()  # every config kind is pack-editable; policy, tiers, verifier and caps are code/admin files


class ListReq(Req):
    pack: str | None = None
    kind: str | None = None
    status: str | None = "active"


@tool("config_list", request=ListReq, description="List config objects (pack, kind, key, version, status). Read-only; "
      "use config_get for a body.", **CF)
def config_list(ctx: ToolContext, req: ListReq):
    with SessionLocal() as db:
        rows = store.list_objects(db, req.pack, req.kind, req.status)
    return ToolResult(data=[{"pack": r.pack, "kind": r.kind, "key": r.key, "version": r.version, "status": r.status}
                            for r in rows[:300]], provenance=ctx.prov("config store"))


class GetReq(Req):
    pack: str
    kind: str
    key: str
    version: int | None = None


@tool("config_get", request=GetReq, description="Read one config object's body (active or a given version).", **CF)
def config_get(ctx: ToolContext, req: GetReq):
    with SessionLocal() as db:
        try:
            r = store.get_version(db, req.pack, req.kind, req.key, req.version) if req.version else \
                store.get_active(db, req.pack, req.kind, req.key)
        except store.ConfigNotFound as exc:
            raise ToolError(str(exc), code="no_data", retry="change_request")
    return ToolResult(data={"version": r.version, "status": r.status, "body": r.body}, provenance=ctx.prov("config"))


class SearchReq(Req):
    query: str = Field(max_length=200)
    pack: str | None = None
    kind: str | None = None


@tool("config_search", request=SearchReq, description="Full-text search over config bodies (prompts, rules, sources, "
      "insight types) to find what to read or change.", **CF)
def config_search(ctx: ToolContext, req: SearchReq):
    with SessionLocal() as db:
        rows = store.list_objects(db, req.pack, req.kind, "active")
    q = req.query.lower()
    hits = [{"pack": r.pack, "kind": r.kind, "key": r.key, "version": r.version} for r in rows
            if q in json.dumps(r.body, ensure_ascii=False).lower() or q in r.key.lower()]
    return ToolResult(data=hits[:50], provenance=ctx.prov("config store"))


class DiffReq(Req):
    pack: str
    kind: str
    key: str
    from_version: int
    to_version: int


@tool("config_diff", request=DiffReq, description="Unified diff between two versions of a config object (e.g. active "
      "vs your draft).", **CF)
def config_diff(ctx: ToolContext, req: DiffReq):
    with SessionLocal() as db:
        try:
            a = store.get_version(db, req.pack, req.kind, req.key, req.from_version).body
            b = store.get_version(db, req.pack, req.kind, req.key, req.to_version).body
        except store.ConfigNotFound as exc:
            raise ToolError(f"unknown version: {exc}", code="no_data", retry="change_request")
    la = json.dumps(a, indent=1, sort_keys=True, ensure_ascii=False).splitlines()
    lb = json.dumps(b, indent=1, sort_keys=True, ensure_ascii=False).splitlines()
    return ToolResult(data={"diff": "\n".join(difflib.unified_diff(la, lb, lineterm="", n=2))[:12000]},
                      provenance=ctx.prov("config"))


class ProposeReq(Req):
    pack: str
    kind: str
    key: str
    body: Any
    note: str = Field(max_length=500)


@tool("config_propose", request=ProposeReq, description="Save a validated DRAFT of a config object. Never changes live "
      "config; validation errors come back like lint. Follow with config_test, then config_publish.",
      read_only=False, hitl=False, draft_only=True, **CF)
def config_propose(ctx: ToolContext, req: ProposeReq):
    with SessionLocal() as db:
        try:
            row = store.propose(db, pack=req.pack, kind=req.kind, key=req.key, body=req.body,
                                author=ctx.principal.actor, change_note=req.note, status="draft")
        except store.ConfigError as exc:
            raise ToolError(str(exc), code="invalid_config", retry="change_request")
        db.commit()
    return ToolResult(data={"draft_id": row.id, "version": row.version}, provenance=ctx.prov("config store"))


class TestReq(Req):
    draft_ids: list[str] = Field(default_factory=list, max_length=20)
    pack: str | None = Field(default=None, description="test all of your open drafts in this pack (up to 50)")
    sample: int = Field(default=30, ge=1, le=500)


@tool("config_test", request=TestReq, description="Dry-run drafts on a replay sample: before/after for prompts, insight "
      "types and rules ('these 12 would be flagged, these 3 dropped'); connector check for sources.", **CF)
async def config_test(ctx: ToolContext, req: TestReq):
    from services.config.lifecycle import dry_run

    ids = list(req.draft_ids)
    if req.pack:
        with SessionLocal() as db:
            ids += [r.id for r in db.execute(select(ConfigObject).where(
                ConfigObject.pack == req.pack, ConfigObject.status == "draft",
                ConfigObject.author == ctx.principal.actor).order_by(ConfigObject.created_at).limit(50)).scalars()]
    res = await dry_run(ids, sample=req.sample, principal=ctx.principal)
    return ToolResult(data=res, provenance=ctx.prov("config lifecycle", method="replay sample"))


class PublishReq(Req):
    draft_ids: list[str] = Field(max_length=20)
    mode: Literal["shadow", "active"] = "shadow"


@tool("config_publish", request=PublishReq, description="Publish drafts to shadow or active. Needs human approval and "
      "the eval gate (prompts and rules with a gold set).", read_only=False, trust_tiers=TRUST_OPERATOR, **CF)
def config_publish(ctx: ToolContext, req: PublishReq):
    from services.config.lifecycle import publish

    with SessionLocal() as db:
        out = publish(db, req.draft_ids, mode=req.mode, actor=ctx.principal.actor)
        db.commit()
    return ToolResult(data=out, provenance=ctx.prov("config lifecycle"))


class RollbackReq(Req):
    pack: str
    kind: str
    key: str
    version: int


@tool("config_rollback", request=RollbackReq, description="Re-activate an earlier (retired) version of a config object. "
      "Needs approval.", read_only=False, trust_tiers=TRUST_OPERATOR, **CF)
def config_rollback(ctx: ToolContext, req: RollbackReq):
    with SessionLocal() as db:
        row = store.rollback(db, req.pack, req.kind, req.key, req.version, actor=ctx.principal.actor)
        db.commit()
    return ToolResult(data={"active": row.version}, provenance=ctx.prov("config store"))


class PackCreateReq(Req):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    title: str = ""
    from_pack: str | None = None


@tool("pack_create", request=PackCreateReq, description="Create a new pack as drafts (optionally copying another pack's "
      "prompts, rules and presets). Starts in draft; shadow and active need approval.", read_only=False, hitl=False,
      draft_only=True, **CF)
def pack_create(ctx: ToolContext, req: PackCreateReq):
    with SessionLocal() as db:
        if store.list_objects(db, req.name, "pack", None):
            raise ToolError("pack exists", code="exists", retry="change_request")
        store.propose(db, pack=req.name, kind="pack", key=req.name, body={"name": req.name, "title": req.title,
                                                                         "status": "draft"},
                      author=ctx.principal.actor, change_note="pack_create")
        copied = 0
        if req.from_pack:
            for r in db.execute(select(ConfigObject).where(ConfigObject.pack == req.from_pack,
                                                           ConfigObject.status == "active",
                                                           ConfigObject.kind.in_(("prompt", "rules", "preset", "block",
                                                                                  "alert_rule", "digest")))).scalars():
                store.propose(db, pack=req.name, kind=r.kind, key=r.key, body=r.body, author=ctx.principal.actor,
                              change_note=f"copied from {req.from_pack}")
                copied += 1
        db.commit()
    return ToolResult(data={"pack": req.name, "copied_drafts": copied}, provenance=ctx.prov("config store"))


class ExportReq(Req):
    pack: str


@tool("pack_export", request=ExportReq, description="Write a pack's active config back to the git layout "
      "(packs/<name>/**) for review. Read-only on live config.", **CF)
def pack_export(ctx: ToolContext, req: ExportReq):
    import settings
    from services.config.import_export import export_pack

    with SessionLocal() as db:
        n = export_pack(db, req.pack, settings.ROOT / "data" / "exports" / req.pack)
    return ToolResult(data={"files": n, "path": f"data/exports/{req.pack}"}, provenance=ctx.prov("config store"))


class BlockCompileReq(Req):
    pack: str
    kind: Literal["source", "block", "rules", "insight_type", "entity_type"]
    key: str
    goal: str = Field(max_length=1000)
    sample: str = Field(default="", max_length=20000, description="a sample of the input (page, feed entry, row)")


@tool("block_compile", request=BlockCompileReq, description="Compile mode: an agent writes a config object once "
      "(source recipe, selectors, mapping, rule) from a goal and a sample; saved as a DRAFT and dry-run. Code then "
      "runs it on every item. Never changes live config.", read_only=False, hitl=False, draft_only=True, **CF)
async def block_compile(ctx: ToolContext, req: BlockCompileReq):
    from services.config.lifecycle import dry_run
    from services.workflow.blocks import compile_block

    out = await compile_block(pack=req.pack, kind=req.kind, key=req.key, goal=req.goal, sample=req.sample,
                              principal=ctx.principal)
    if "draft_id" not in out:
        raise ToolError(out.get("error") or "compile failed", code="invalid_config", retry="change_request")
    out["dry_run"] = await dry_run([out["draft_id"]], sample=10, principal=ctx.principal)
    return ToolResult(data=out, provenance=ctx.prov("blocks", method="compile"))


class BlockRepairReq(Req):
    pack: str
    source: str | None = None
    block: str | None = None
    error: str = Field(max_length=2000, description="the failure or drift the fix must address")


@tool("block_repair", request=BlockRepairReq, description="Repair mode: propose a fix for a broken or drifting source "
      "or block config as a DRAFT and dry-run it. Publishing the fix still needs config_publish (approval).",
      read_only=False, hitl=False, draft_only=True, **CF)
async def block_repair(ctx: ToolContext, req: BlockRepairReq):
    from services.workflow.blocks import repair_block, repair_source

    if bool(req.source) == bool(req.block):
        raise ToolError("give exactly one of source or block", code="invalid_args", retry="change_request")
    out = await (repair_source(pack=req.pack, source_key=req.source, error=req.error, principal=ctx.principal)
                 if req.source else repair_block(pack=req.pack, block=req.block, error=req.error,
                                                 principal=ctx.principal))
    if "draft_id" not in out:
        raise ToolError(out.get("error") or "repair failed", code="no_data", retry="change_request")
    return ToolResult(data=out, provenance=ctx.prov("blocks", method="repair"))
