"""Planner preset (v3): an agent builds the workflow as a DAG over the block catalog; code validates it; the engine
runs it like any preset (run viewer, checkpoints, HITL, replay); a useful plan can be saved as a preset draft.

Validation: blocks exist; ``input_from`` contracts line up (``output`` type of the source matches the step's
``input``, ``Any`` matches anything, ``list[x]`` feeds a fan-out of ``x``); the summed ``budget_usd`` fits the caps;
hard limits hold (no tool-using block over untrusted text; verify/publish gate before alert/send).

Surfaces: the operation ``workflow_plan_run`` (tools/platform.py) and the ``planner`` preset, whose single block
``planner.plan_and_run`` takes ``params.goal``.
"""

from __future__ import annotations

import json
import re
from typing import Any

from services.workflow.preset import PresetError, from_body
from services.workflow.step import STEPS, _load_step_modules, step

# Blocks that read untrusted text whatever their config says (the readers' steps). Config blocks add theirs with
# ``reads_untrusted: true``.
UNTRUSTED_STEPS = {"insights.normalise", "insights.prefilter", "insights.triage", "insights.extract", "insights.rate"}


def catalog() -> list[dict[str, Any]]:
    _load_step_modules()
    return [s.contract() for s in STEPS.values() if s.name != "planner.plan_and_run"]


def untrusted_blocks(view: Any = None) -> set[str]:
    """Steps and config blocks that read untrusted text (an agent there would be a prompt-injection hole)."""
    out = {n for n in UNTRUSTED_STEPS}
    if view is not None:
        for row in view.list("block"):
            if (row.body or {}).get("reads_untrusted"):
                out.add(row.key)
    return out


def _block_kind(view: Any, name: str, spec_kind: str | None) -> str | None:
    if view is not None and view.has("block", name):
        return (view.body("block", name).get("impl") or {}).get("kind")
    return spec_kind


def _compatible(out_t: str | None, in_t: str | None, fan_out: bool) -> bool:
    if not out_t or not in_t or "Any" in (out_t, in_t) or in_t == "None":
        return True
    if fan_out:
        m = re.match(r"list\[(.+)\]", out_t)
        return bool(m) and (m.group(1) == in_t or in_t == "dict")
    return out_t == in_t or (out_t.startswith("list[") and in_t.startswith("list["))


def validate(plan: dict[str, Any], *, budget_usd: float = 2.0, untrusted_blocks: set[str] | None = None,
             view: Any = None) -> list[str]:
    _load_step_modules()
    problems = []
    try:
        p = from_body(plan, pack="_planner")
    except (PresetError, KeyError) as exc:
        return [f"structure: {exc}"]
    total = 0.0
    for s in p.steps:
        spec = STEPS.get(s.block)
        has_cfg = view is not None and view.has("block", s.block)
        if spec is None and not has_cfg:
            problems.append(f"{s.id}: unknown block {s.block}")
            continue
        if s.block == "planner.plan_and_run":
            problems.append(f"{s.id}: a plan cannot nest the planner")
            continue
        kind = _block_kind(view, s.block, spec.kind if spec else None)
        total += (view.body("block", s.block).get("budget_usd") if has_cfg else None) or \
            (spec.budget_usd if spec else 0.0) or 0.0
        if kind == "agent" and s.block in (untrusted_blocks or set()):
            problems.append(f"{s.id}: an agent block cannot read untrusted text (hard limit)")
        for src in s.input_from:
            src_spec = STEPS.get(p.step(src).block)
            if src_spec and spec and not _compatible(src_spec.output, spec.input, s.fan_out):
                problems.append(f"{s.id}: input {spec.input} does not match {src}'s output {src_spec.output}")
    if total > budget_usd:
        problems.append(f"budget: blocks sum to ${total:.2f} > ${budget_usd:.2f}")
    return problems


async def plan_and_run(goal: str, *, pack: str = "frontier", budget_usd: float = 2.0, save_as: str | None = None,
                       principal: Any = None, run: bool = True) -> dict[str, Any]:
    from db.base import SessionLocal
    from services.agents_v2.runner import run_agent
    from services.auth.service import execution_principal
    from services.config import store
    from services.workflow import engine

    res = await run_agent("planner", f"Goal: {goal}\nBlock catalog: {json.dumps(catalog())[:12000]}\n"
                          f"Budget: ${budget_usd}. Return the JSON plan only.", principal=principal or execution_principal(), pack=pack)
    m = re.search(r"\{.*\}", res["answer"], re.DOTALL)
    if not m:
        return {"error": "planner returned no JSON plan", "answer": res["answer"][:500]}
    try:
        plan = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        return {"error": f"planner returned invalid JSON: {exc}", "answer": res["answer"][:500]}
    plan.setdefault("caps", {})["budget_usd"] = budget_usd
    with SessionLocal() as db:
        view = store.ConfigView(db=db, pack=pack)
        problems = validate(plan, budget_usd=budget_usd, untrusted_blocks=untrusted_blocks(view), view=view)
    if problems:
        return {"error": "plan rejected", "problems": problems, "plan": plan}
    out: dict[str, Any] = {"plan": plan}
    if run:
        actor = principal.actor if principal is not None else "system"
        out["run"] = await engine.run_preset(pack, plan["name"], preset_body=plan, trigger="agent", triggered_by=actor)
    if save_as:
        with SessionLocal() as db:
            row = store.propose(db, pack=pack, kind="preset", key=save_as, body={**plan, "name": save_as},
                                author="agent:planner", change_note=f"saved plan for: {goal[:100]}")
            db.commit()
            out["draft_id"] = row.id
    return out


@step("planner.plan_and_run", kind="agent", input="None", output="dict", budget_usd=0.75)
async def planner_block(ctx, inp):
    """Planner preset: the planner agent emits a DAG over the block catalog; code validates and runs it."""
    goal = (ctx.params or {}).get("goal")
    if not goal:
        from services.workflow.step import DataError

        raise DataError("planner preset needs params.goal")
    return await plan_and_run(goal, pack=ctx.view.pack, budget_usd=float(ctx.params.get("budget_usd", 2.0)),
                              save_as=ctx.params.get("save_as"))
