"""Agent step plans: the rules behind ``update_plan``, plan status, and the shared planning instructions.

Modelled on Codex ``update_plan`` (one step in progress, short steps, close every step before the final answer) and
ather's ``apply_conversation_plan_update`` (merge-by-id patches, explicit skipped/blocked closes). The plan lives in
the agent graph state (``PlanningMiddleware``) so it survives HITL resume, follow-up turns and compaction.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["pending", "in_progress", "completed", "skipped", "blocked"]
OPEN = ("pending", "in_progress")
CLOSED = ("completed", "skipped", "blocked")
MAX_STEPS = 12
MAX_STEP_CHARS = 160
_LEGACY = {"done": "completed", "complete": "completed", "todo": "pending", "running": "in_progress",
           "active": "in_progress", "cancelled": "skipped", "failed": "blocked"}


class PlanError(ValueError):
    pass


class PlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=64, description="Stable short id such as 'size_gap'; derived from "
                           "the step text when omitted. Required to patch a step with merge=true.")
    step: str | None = Field(default=None, max_length=MAX_STEP_CHARS, description="Short outcome, 5-10 words.")
    status: Status | None = Field(default=None, description="pending | in_progress | completed | skipped | blocked")
    note: str | None = Field(default=None, max_length=300, description="Required for skipped or blocked: why.")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:48] or "step"


def _legacy_status(value: Any) -> Any:
    return _LEGACY.get(str(value).lower(), value) if isinstance(value, str) else value


def normalize_items(raw: list[Any]) -> list[dict[str, Any]]:
    """Accept the Codex/ather item shape and the legacy ``{step, status: done}`` shape."""
    items = []
    for value in raw or []:
        if isinstance(value, BaseModel):
            value = value.model_dump(exclude_none=True)
        if isinstance(value, str):
            value = {"step": value}
        if not isinstance(value, dict):
            raise PlanError("each plan item must be an object with step and status")
        item = {k: v for k, v in value.items() if v is not None}
        if "content" in item and "step" not in item:  # ather / write_todos spelling
            item["step"] = item.pop("content")
        if "status" in item:
            item["status"] = _legacy_status(item["status"])
        items.append(item)
    return items


def apply_update(current: list[dict[str, Any]] | None, items: list[Any], *, merge: bool = False) -> list[dict[str, Any]]:
    """Return the next plan or raise ``PlanError`` with a message the model can act on."""
    current = [dict(s) for s in (current or [])]
    patches = normalize_items(items)
    if not patches:
        raise PlanError("a plan needs at least one step")
    by_id = {s["id"]: s for s in current}
    if merge and current:
        out = [dict(s) for s in current]
        index = {s["id"]: i for i, s in enumerate(out)}
        for p in patches:
            pid = p.get("id") or (slug(p["step"]) if p.get("step") else None)
            if pid in index:
                out[index[pid]] = {**out[index[pid]], **{k: v for k, v in p.items() if k != "id"}}
            elif p.get("step"):
                out.append({"id": pid, "step": p["step"], "status": p.get("status", "pending"),
                            **({"note": p["note"]} if p.get("note") else {})})
            else:
                raise PlanError(f"unknown step id {pid!r}: new steps need step text")
    else:
        out = []
        for p in patches:
            if not p.get("step"):
                raise PlanError("every step needs step text when replacing the plan (use merge=true to patch by id)")
            out.append({"id": p.get("id") or slug(p["step"]), "step": p["step"], "status": p.get("status", "pending"),
                        **({"note": p["note"]} if p.get("note") else {})})
    seen = set()
    for s in out:
        while s["id"] in seen:
            s["id"] = f"{s['id']}_{len(seen)}"
        seen.add(s["id"])
        if s.get("status") not in OPEN + CLOSED:
            raise PlanError(f"step {s['id']!r}: status must be one of {', '.join(OPEN + CLOSED)}")
        if len(s["step"]) > MAX_STEP_CHARS:
            raise PlanError(f"step {s['id']!r} is longer than {MAX_STEP_CHARS} characters; keep steps short")
        if s["status"] in ("skipped", "blocked") and not (s.get("note") or "").strip():
            raise PlanError(f"step {s['id']!r} is {s['status']}: add a note saying why")
        prior = by_id.get(s["id"])
        if prior and prior.get("status") == "completed" and s["status"] in OPEN:
            raise PlanError(f"step {s['id']!r} is already completed; add a new step instead of reopening it")
    if len(out) > MAX_STEPS:
        raise PlanError(f"at most {MAX_STEPS} steps; merge related steps")
    if sum(1 for s in out if s["status"] == "in_progress") > 1:
        raise PlanError("keep exactly one step in_progress; mark the others pending or completed")
    return out


def open_steps(plan: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [s for s in plan or [] if s.get("status") in OPEN]


def status(plan: list[dict[str, Any]] | None) -> str:
    """``none`` (no plan), ``complete`` (every step closed) or ``incomplete``."""
    if not plan:
        return "none"
    return "incomplete" if open_steps(plan) else "complete"


def summary(plan: list[dict[str, Any]] | None) -> str:
    if not plan:
        return "no plan"
    done = sum(1 for s in plan if s.get("status") in CLOSED)
    nxt = next((s for s in plan if s.get("status") == "in_progress"), None) or next(iter(open_steps(plan)), None)
    return f"{len(plan)} steps · {done} closed" + (f" · next: {nxt['id']}" if nxt else " · all closed")


def render(plan: list[dict[str, Any]] | None) -> str:
    marks = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]", "skipped": "[-]", "blocked": "[!]"}
    return "\n".join(f"{marks.get(s.get('status'), '[ ]')} {s['id']}: {s['step']}" + (f" ({s['note']})" if s.get("note") else "")
                     for s in plan or [])


def legacy_steps(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The ``data.steps`` shape the chat progress panel already reads."""
    return [{"id": s["id"], "step": s["step"], "status": s["status"], **({"note": s["note"]} if s.get("note") else {})}
            for s in plan]


# ---------------------------------------------------------------------------
# Shared prompt block (static, so the cached system prefix stays stable)
# ---------------------------------------------------------------------------

_BASE = """

Planning (update_plan):
- Plan when the work has three or more steps, several sources, delegation or calculations. Skip planning for a single
  lookup, a greeting or a short clarification, and never write a single-step plan.
- Write the plan before your first data tool call. Steps are short outcomes ("Size the funding gap"), not tool names.
- Keep exactly one step in_progress. When a step finishes, mark it completed and the next one in_progress in the same
  update_plan call. Add steps when critique or evidence exposes a gap; update merge=true patches steps by id.
- Before your final answer every step is completed, skipped or blocked. Skipped and blocked steps need a note saying
  why. An incomplete result says so plainly; never invent a conclusion to close a step.
- Do not repeat the plan in your final answer; the interface shows it."""

_REQUIRED = """
- This agent plans every non-trivial task: call update_plan first, before gathering."""

_GOAL = """

Goals (get_goal / update_goal):
- When a goal is active, work toward its done-when criteria across turns. Call update_goal(status="complete") only
  when every criterion is met and cites retained evidence ids. Call update_goal(status="blocked") only for a blocker
  you cannot resolve with the tools you have, and say what would unblock it. Never mark a goal complete to stop."""


def instructions(mode: str, *, goals: bool) -> str:
    if mode == "off":
        return ""
    return _BASE + (_REQUIRED if mode == "required" else "") + (_GOAL if goals else "")


def default_mode(tier: str, max_rounds: int) -> str:
    if tier == "reader" or max_rounds <= 0:
        return "off"
    if tier == "writer" or max_rounds <= 3:
        return "optional"
    return "required"


def workspace_overrides() -> dict[str, Any]:
    """``agent_planning`` from the active workspace configuration ({} when unavailable)."""
    try:
        from db.base import SessionLocal
        from db.workspace_models import Workspace
        from infra.workspace import current_scope
        from services.workspaces import active_config

        with SessionLocal() as db:
            ws = db.get(Workspace, current_scope().workspace_id)
            body = active_config(db, ws).body if ws is not None else {}
        return dict(body.get("agent_planning") or {})
    except Exception:  # noqa: BLE001 - defaults apply when the workspace config cannot be read
        return {}
