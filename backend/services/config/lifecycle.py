"""Change lifecycle (v3): draft → ``config_test`` (dry run on a replay sample, before/after) → shadow →
``config_publish`` (HITL + eval gate) → active; ``config_rollback`` reactivates an earlier version.

``dry_run`` reports, per draft, a unified ``diff`` against the active version and a before/after comparison:

* **source** — ``check()`` with the active config and with the draft (connector check, no save);
* **rules** — re-score the last N insights' features with the active and the draft table: flagged / dropped /
  re-tiered, with examples;
* **insight_type** — validate the last N extractions of that type against the active and the draft schema:
  how many pass before and after, which would newly fail or pass;
* **prompt** — run the active and the draft prompt on a replay sample of recent items through the gateway (same
  budgets, cache and log; ``LLM_MODE=cache_only`` returns cache hits only) and compare outputs; capped at 10 calls
  per side; prompts with an ``eval_suite`` also report the suite they must pass;
* everything else — schema validation plus the diff.

Publishing a prompt or rule on a pack with a gold set requires a passing eval result (``eval_result.passed``).
"""

from __future__ import annotations

import difflib
import json
from typing import Any

from sqlalchemy import select

from db.base import SessionLocal
from db.config_models import ConfigObject
from db.insight_models import Extraction, Insight
from services.config import store
from services.insights import rules as rules_mod

GATED_KINDS = {"prompt", "rules", "insight_type", "block", "model_profile"}
MAX_PROMPT_SAMPLE = 10


def _active(db, d: ConfigObject) -> ConfigObject | None:
    try:
        return store.get_active(db, d.pack, d.kind, d.key, fallback_global=False)
    except store.ConfigNotFound:
        return None


def _diff(before: Any, after: Any) -> str:
    la = json.dumps(before, indent=1, sort_keys=True, ensure_ascii=False, default=str).splitlines() if before else []
    lb = json.dumps(after, indent=1, sort_keys=True, ensure_ascii=False, default=str).splitlines()
    return "\n".join(difflib.unified_diff(la, lb, "active", "draft", lineterm="", n=2))[:8000]


async def _source(d: ConfigObject, active: ConfigObject | None) -> dict[str, Any]:
    from infra.connectors.runtime import check_config

    async def check(body: dict | None) -> dict[str, Any] | None:
        if not body:
            return None
        try:
            r = await check_config(body["connector_type"], body.get("config") or {}, {})
            return {"ok": r.ok, "message": r.message}
        except Exception as exc:  # noqa: BLE001 - an unknown connector type is a lint error, not a crash
            return {"ok": False, "message": f"{type(exc).__name__}: {exc}"[:300]}

    before, after = await check(active.body if active else None), await check(d.body)
    return {"ok": bool(after and after["ok"]), "message": (after or {}).get("message"), "before": before,
            "after": after, "fixed": bool(after and after["ok"] and before is not None and not before["ok"])}


def _rules(db, d: ConfigObject, active: ConfigObject | None, sample: int) -> dict[str, Any]:
    if d.key in {"monitor", "stack_profile", "theme_map"}:
        from services.workspaces.profiles import validate
        validate(d.key, d.body["table"])
        return {"ok": True, "sample": 0, "configuration_only": True}
    problems = rules_mod.validate_table(d.body) if d.body.get("table", {}).get("rows") else []
    rows = db.execute(select(Insight).where(Insight.pack == d.pack).order_by(Insight.created_at.desc())
                      .limit(sample)).scalars().all()
    key = "tier" if d.key == "materiality" else "action" if d.key == "gates" else "decision"
    changes: dict[str, Any] = {"retiered": 0, "dropped": 0, "newly_flagged": 0, "unchanged": 0, "examples": []}
    for ins in rows:
        feats = {**(ins.features or {}), "tier": ins.tier, "type": ins.type}
        try:
            after = rules_mod.evaluate(d.body, feats).first.get(key)
        except (KeyError, TypeError, ValueError) as exc:
            return {"ok": False, "lint": [*problems, f"draft table cannot be evaluated: {type(exc).__name__}: {exc}"],
                    "sample": len(rows)}
        try:
            before = rules_mod.evaluate(active.body, feats).first.get(key) if active else \
                (ins.tier if d.key == "materiality" else None)
        except (KeyError, TypeError, ValueError):
            before = None
        if after == before:
            changes["unchanged"] += 1
            continue
        if d.key == "gates" and after == "drop":
            changes["dropped"] += 1
        elif d.key == "gates" and before == "drop":
            changes["newly_flagged"] += 1
        else:
            changes["retiered"] += 1
        changes["examples"].append({"insight": ins.id, "before": before, "after": after})
    changes["examples"] = changes["examples"][:12]
    return {"lint": problems, "sample": len(rows), "ok": not problems, **changes}


def _insight_type(db, d: ConfigObject, active: ConfigObject | None, sample: int) -> dict[str, Any]:
    import jsonschema

    def passes(schema: dict | None, out: Any) -> bool | None:
        if not schema:
            return None
        return not any(True for _ in jsonschema.Draft202012Validator(schema).iter_errors(out))

    new_schema = (d.body.get("front") or {}).get("schema")
    old_schema = ((active.body.get("front") or {}).get("schema")) if active else None
    try:
        jsonschema.Draft202012Validator.check_schema(new_schema or {})
    except jsonschema.SchemaError as exc:
        return {"ok": False, "error": f"schema: {exc.message}"}
    rows = db.execute(select(Extraction).where(Extraction.insight_type == d.key, Extraction.status == "ok")
                      .order_by(Extraction.created_at.desc()).limit(sample)).scalars().all()
    res: dict[str, Any] = {"ok": True, "sample": len(rows), "pass_before": 0, "pass_after": 0, "newly_failing": [],
                           "newly_passing": []}
    for x in rows:
        out = (x.output or {}).get("insight") or x.output or {}
        b, a = passes(old_schema, out), passes(new_schema, out)
        res["pass_before"] += int(bool(b))
        res["pass_after"] += int(bool(a))
        if b and a is False:
            res["newly_failing"].append(x.id)
        elif b is False and a:
            res["newly_passing"].append(x.id)
    res["newly_failing"], res["newly_passing"] = res["newly_failing"][:12], res["newly_passing"][:12]
    return res


async def _prompt(db, d: ConfigObject, active: ConfigObject | None, sample: int) -> dict[str, Any]:
    from db.platform_models import SourceItem
    from services.llm import gateway
    from services.llm.prompts import PromptError, parse

    try:
        new_p = parse(d.body)
        old_p = parse(active.body) if active else None
    except PromptError as exc:
        return {"ok": False, "error": str(exc)}
    items = db.execute(select(SourceItem).where(SourceItem.text.is_not(None))
                       .order_by(SourceItem.available_at.desc().nullslast()).limit(min(sample, MAX_PROMPT_SAMPLE))
                       ).scalars().all()

    def inputs(it: SourceItem) -> dict[str, Any]:
        item = {"title": it.title or "", "text": (it.text or "")[:6000], "url": it.url or "", "kind": it.kind,
                "source": it.connector_type, "published_at": str(it.published_at)}
        base = {**item, "item": item, "items": [item], "page": item["text"], "document": item["text"]}
        return {v.split(".")[0]: base.get(v.split(".")[0], "") for v in (new_p.variables() |
                                                                           (old_p.variables() if old_p else set()))}

    profile = new_p.role or (d.body.get("front") or {}).get("role") or "extract"
    rows, changed = [], 0
    for it in items:
        inp = inputs(it)
        after = await gateway.call(profile, new_p, inp, ref={"workflow": "config_test", "unit": it.item_id})
        before = await gateway.call(profile, old_p, inp, ref={"workflow": "config_test", "unit": it.item_id}) \
            if old_p else None
        a = getattr(after, "content", None) or f"[abstain: {getattr(after, 'reason', '')}]"
        b = (getattr(before, "content", None) or f"[abstain: {getattr(before, 'reason', '')}]") if before else None
        changed += int(a != b)
        rows.append({"item": it.item_id, "before": (b or "")[:400] if b is not None else None, "after": a[:400]})
    suite = (d.body.get("front") or {}).get("eval_suite")
    return {"ok": True, "sample": len(rows), "changed": changed, "unchanged": len(rows) - changed,
            "examples": rows[:6], "eval_suite": suite,
            "note": "run `make eval` (cache) to score this draft before publish" if suite else None}


async def dry_run(draft_ids: list[str], *, sample: int = 30, principal: Any = None) -> dict[str, Any]:
    from infra.workspace import workspace_id, workspace_scope
    # Check reports belong to shared config. Neither the admin's private
    # research nor another member's working material may enter those reports.
    # This is a read/evaluation scope, not a service grant or runtime activation.
    with workspace_scope(workspace_id()):
        return await _dry_run(draft_ids, sample=sample)


async def _dry_run(draft_ids: list[str], *, sample: int) -> dict[str, Any]:
    out = []
    with SessionLocal() as db:
        drafts = db.execute(select(ConfigObject).where(ConfigObject.id.in_(draft_ids))).scalars().all()
        for d in drafts:
            if d.status not in ("draft", "shadow"):
                out.append({"draft_id": d.id, "error": f"{d.status} is not a draft"})
                continue
            active = _active(db, d)
            base = {"draft_id": d.id, "kind": d.kind, "ref": f"{d.pack}/{d.kind}/{d.key}@{d.version}",
                    "active_version": active.version if active else None,
                    "diff": _diff(active.body if active else None, d.body)}
            try:
                store.validate(d.kind, d.body, pack=d.pack, key=d.key, db=db)
            except store.ConfigError as exc:
                out.append({**base, "ok": False, "error": str(exc)})
                d.eval_result = {**(d.eval_result or {}), "tested_body_hash": store.body_hash(d.body), "dry_run": out[-1]}
                continue
            if d.kind == "source":
                res = await _source(d, active)
            elif d.kind == "rules":
                res = _rules(db, d, active, sample)
            elif d.kind == "insight_type":
                res = _insight_type(db, d, active, sample)
            elif d.kind == "prompt":
                res = await _prompt(db, d, active, sample)
            else:
                suite = (d.body.get("front") or {}).get("eval_suite") if isinstance(d.body, dict) else None
                res = {"ok": True, "eval_suite": suite}
            out.append({**base, **res})
            d.eval_result = {**(d.eval_result or {}), "tested_body_hash": store.body_hash(d.body), "dry_run": {k: v for k, v in out[-1].items() if k != "diff"}}
        db.commit()
    return {"results": out}


def publish(db, draft_ids: list[str], *, mode: str, actor: str, require_checks: bool = False) -> dict[str, Any]:
    if mode not in ("active", "shadow"):
        raise store.ConfigError("publish mode must be active or shadow")
    drafts = list(db.execute(select(ConfigObject).where(ConfigObject.id.in_(draft_ids))
                             .order_by(ConfigObject.pack, ConfigObject.kind, ConfigObject.key)).scalars())
    if len(drafts) != len(set(draft_ids)):
        raise store.ConfigError("one or more drafts do not exist")
    for pack in sorted({d.pack for d in drafts}):
        store.lock_pack(db, pack)
    blocked = []
    seen = set()
    for d in drafts:
        identity = (d.pack, d.kind, d.key)
        if identity in seen:
            raise store.ConfigError("release contains conflicting versions of one config object")
        seen.add(identity)
        store.validate(d.kind, d.body, pack=d.pack, key=d.key, db=db)
        if d.status not in ("draft", "shadow"):
            blocked.append({"draft_id": d.id, "reason": "only drafts/shadow versions may publish"})
        if store.body_hash(d.body) != d.body_hash:
            blocked.append({"draft_id": d.id, "reason": "draft content changed after proposal"})
        ev = d.eval_result or {}
        active = _active(db, d)
        if (active.version if active else None) != d.parent_version:
            blocked.append({"draft_id": d.id, "reason": "active configuration changed; create and test a new draft"})
        if require_checks and (ev.get("tested_body_hash") != d.body_hash or not (ev.get("dry_run") or {}).get("ok")):
            blocked.append({"draft_id": d.id, "reason": "run passing checks for this exact draft before publishing"})
        if ev.get("tested_body_hash") and ev["tested_body_hash"] != d.body_hash:
            blocked.append({"draft_id": d.id, "reason": "test result belongs to a different draft body"})
        if mode == "active" and d.kind in GATED_KINDS and has_gold_set(db, d.pack) and not ev.get("passed"):
            blocked.append({"draft_id": d.id, "reason": "eval gate: no passing eval result for this draft"})
    if blocked:
        return {"published": [], "blocked": blocked}  # never publish a partial release
    # Validate references against the whole proposed release, not a mixture of old live objects and drafts.
    from services.workflow.preset import from_body, resolve_block
    for pack in sorted({d.pack for d in drafts}):
        overlay = store.ConfigView(db, pack)
        for d in drafts:
            if d.pack == pack:
                overlay.pins[f"{d.pack}/{d.kind}/{d.key}"] = d.version
        for d in drafts:
            if d.pack != pack:
                continue
            if d.kind == "preset":
                preset = from_body(d.body, pack=pack, version=d.version)
                for preset_step in preset.steps:
                    resolve_block(overlay, preset_step)
            if d.kind == "block":
                prompt = (d.body.get("impl") or {}).get("prompt")
                if prompt and not overlay.has("prompt", prompt):
                    raise store.ConfigError(f"block references missing prompt {prompt}")
            if d.kind == "insight_type":
                import jsonschema
                jsonschema.Draft202012Validator.check_schema((d.body.get("front") or {}).get("schema") or {})
    done = []
    for d in drafts:
        store.set_status(db, d, mode, actor=actor, approved_by=actor)
        done.append({"draft_id": d.id, "status": mode, "ref": f"{d.pack}/{d.kind}/{d.key}@{d.version}"})
        if d.kind in ("source", "entity", "exposure"):
            from infra import outbox

            outbox.emit(db, "register_changed", {"pack": d.pack})
    releases = {pack: store.release(db, pack, actor=actor).id for pack in sorted({d.pack for d in drafts})}
    return {"published": done, "blocked": [], "releases": releases}


def has_gold_set(db, pack: str) -> bool:
    from sqlalchemy import func

    from db.eval_models import GoldLabel

    return db.execute(select(func.count()).select_from(GoldLabel).where(GoldLabel.pack == pack)).scalar_one() > 0
