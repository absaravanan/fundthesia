"""Block modes beyond inline (v3 "Three agent modes"):

* **compile** — an agent writes config once (source config, selectors, field mapping, rule) → saved as a pack
  draft → code runs it on every item. Replays stay reproducible: what runs is versioned config.
* **repair** — code runs; on failure, schema drift or a quiet source, an agent proposes a config fix → draft →
  ``config_test`` → publish (HITL).

Call path for repair: ``step.run_step`` fires ``FAILURE_HOOKS`` on a failed step or on output that breaks the
block's ``output_schema``; :func:`on_step_failure` (installed by the agent runtime) acts when the block's
``impl.mode`` is ``repair``: a block that names a source (``repair.source`` / ``params.source``) gets
:func:`repair_source`, anything else :func:`repair_block`. At most one repair per object per day.

Hard limits stay in the policy layer: compile/repair agents write drafts only; they never change live config.
Exposed as operations ``block_compile`` / ``block_repair`` (draft-only, tools/config.py).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from db.base import SessionLocal
from services.config import store

REPAIR_AGENT = "pack_builder"


def system_operator():
    """Compile/repair run on behalf of the platform, at operator role but with the agent's own (analyst) tier."""
    from services.auth.service import execution_principal

    return execution_principal()


def _json_from(answer: str) -> Any:
    m = re.search(r"\{.*\}", answer or "", re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


async def compile_block(*, pack: str, kind: str, key: str, goal: str, sample: str, agent: str = REPAIR_AGENT,
                        principal: Any = None) -> dict[str, Any]:
    """Ask the agent for a config body (e.g. a crawl recipe for a new site); validate; save as a draft."""
    from services.agents_v2.runner import run_agent

    try:
        from services.agents_v2 import spec as spec_mod

        spec_mod.load(agent, pack)
    except KeyError:
        return {"error": f"unknown agent {agent} for pack {pack}"}
    res = await run_agent(agent, f"Compile a `{kind}` config for pack {pack} (key {key}). Goal: {goal}\n"
                          f"Sample input:\n{sample[:6000]}\nReturn the config body as JSON only.",
                          principal=principal or system_operator(), pack=pack)
    body = _json_from(res["answer"])
    if body is None:
        return {"error": "no JSON config returned", "answer": (res["answer"] or res.get("stopped") or "")[:300]}
    with SessionLocal() as db:
        try:
            row = store.propose(db, pack=pack, kind=kind, key=key, body=body, author=f"agent:{agent}",
                                change_note=f"compiled: {goal[:120]}")
        except store.ConfigError as exc:
            return {"error": f"lint: {exc}", "body": body}
        db.commit()
        return {"draft_id": row.id, "version": row.version, "body": body}


async def repair_source(*, pack: str, source_key: str, error: str, agent: str = REPAIR_AGENT,
                        principal: Any = None) -> dict[str, Any]:
    """A broken or quiet source: propose a fixed source config as a draft, then dry-run it."""
    from services.config.lifecycle import dry_run

    with SessionLocal() as db:
        try:
            current = store.get_active(db, pack, "source", source_key).body
        except store.ConfigNotFound:
            return {"error": f"unknown source {source_key}"}
    out = await compile_block(pack=pack, kind="source", key=source_key, agent=agent, principal=principal,
                              goal=f"repair this source; it fails with: {error}",
                              sample=json.dumps(current, ensure_ascii=False))
    if "draft_id" in out:
        out["dry_run"] = await dry_run([out["draft_id"]])
    return out


async def repair_block(*, pack: str, block: str, error: str, agent: str = REPAIR_AGENT,
                       principal: Any = None) -> dict[str, Any]:
    """A failing or drifting block: propose a fixed block config (mapping, selectors, schema) as a draft."""
    from services.config.lifecycle import dry_run

    with SessionLocal() as db:
        try:
            current = store.get_active(db, pack, "block", block).body
        except store.ConfigNotFound:
            return {"error": f"unknown block config {block}"}
    out = await compile_block(pack=pack, kind="block", key=block, agent=agent, principal=principal,
                              goal=f"repair this block config; it fails with: {error}",
                              sample=json.dumps(current, ensure_ascii=False))
    if "draft_id" in out:
        out["dry_run"] = await dry_run([out["draft_id"]])
    return out


def _once_per_day(ref: str) -> bool:
    """True the first time ``ref`` is repaired today (persisted in the Postgres store)."""
    from services.agents_v2 import memory

    today = datetime.now(timezone.utc).date().isoformat()
    try:
        prev = memory.kv_get(("repairs",), ref) or {}
        if prev.get("day") == today:
            return False
        memory.kv_put(("repairs",), ref, {"day": today})
    except Exception:  # noqa: BLE001 - no store: still repair (drafts are harmless), just not deduped
        return True
    return True


async def on_step_failure(ctx: Any, error: str) -> dict[str, Any] | None:
    """FAILURE_HOOK: repair-mode blocks propose a config fix as a draft (never live config)."""
    block = ctx.block or {}
    impl = block.get("impl") or {}
    if impl.get("mode") != "repair":
        return None
    pack = getattr(ctx.view, "pack", "frontier")
    source = (block.get("repair") or {}).get("source") or (ctx.params or {}).get("source")
    agent = (block.get("repair") or {}).get("agent") or REPAIR_AGENT
    ref = f"{pack}/source/{source}" if source else f"{pack}/block/{block.get('block')}"
    if not _once_per_day(ref):
        return {"repair": ref, "skipped": "already repaired today"}
    if source:
        out = await repair_source(pack=pack, source_key=source, error=error, agent=agent)
    else:
        out = await repair_block(pack=pack, block=block.get("block", ctx.step_id), error=error, agent=agent)
    return {"repair": ref, **{k: v for k, v in out.items() if k in ("draft_id", "version", "error")}}


def install() -> None:
    from services.workflow.step import FAILURE_HOOKS

    if on_step_failure not in FAILURE_HOOKS:
        FAILURE_HOOKS.append(on_step_failure)
