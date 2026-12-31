"""In-process agent hooks, selected per agent spec (``hooks: [...]``).

Same decision contract as Codex/Claude Code ``Stop`` hooks — ``allow``, ``continue`` (send the agent back with a
reason) or ``stop`` — but registered Python functions instead of shell commands, so they add no execution surface.
``PlanningMiddleware`` runs them; it also enforces the hard caps (nudges per turn, rounds left, budget stop), so a
hook cannot loop an agent.

Events:
* ``on_stop``  — the model produced its final answer (no tool calls);
* ``on_round`` — before a model call (returns a reminder message, never blocks).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from services.agents_v2 import planning


@dataclass
class HookDecision:
    action: Literal["allow", "continue", "stop"] = "allow"
    reason: str = ""


@dataclass
class HookEvent:
    run: Any  # AgentRun
    plan: list[dict[str, Any]]
    goal: dict[str, Any] | None
    answer: str = ""
    structured: Any = None
    extra: dict[str, Any] = field(default_factory=dict)


ON_STOP: dict[str, Callable[[HookEvent], HookDecision]] = {}
ON_ROUND: dict[str, Callable[[HookEvent], str | None]] = {}


def on_stop(name: str):
    def deco(fn):
        ON_STOP[name] = fn
        return fn
    return deco


def on_round(name: str):
    def deco(fn):
        ON_ROUND[name] = fn
        return fn
    return deco


def _structured_incomplete(structured: Any) -> bool:
    status = getattr(structured, "status", None) if structured is not None else None
    if status is None and isinstance(structured, dict):
        status = structured.get("status")
    return status == "incomplete"


@on_stop("plan_incomplete")
def plan_incomplete(ev: HookEvent) -> HookDecision:
    open_ = planning.open_steps(ev.plan)
    if not open_ or _structured_incomplete(ev.structured):
        return HookDecision()
    names = "; ".join(f"{s['id']} ({s['status']}): {s['step']}" for s in open_[:6])
    return HookDecision("continue", f"Your plan still has open steps: {names}. Finish them, or call update_plan to mark "
                        "them skipped or blocked with a note, then give your final answer. If you cannot finish, say "
                        "plainly what is incomplete.")


@on_stop("goal_incomplete")
def goal_incomplete(ev: HookEvent) -> HookDecision:
    g = ev.goal
    if not g or g.get("status") != "active" or _structured_incomplete(ev.structured):
        return HookDecision()
    # Only nudge once per turn about the goal: another turn will continue it.
    if ev.run.goal_nudged:
        return HookDecision()
    crit = g.get("done_when") or []
    if not crit:
        return HookDecision("continue", "The active goal has no done-when criteria. Propose 2-5 with "
                            "update_goal(status=\"active\", criteria=[...]) before you finish this turn.")
    unmet = [c["text"] for c in crit if not c.get("met")]
    if not unmet:
        return HookDecision("continue", "Every goal criterion looks met. If that is supported by retained evidence, "
                            "call update_goal(status=\"complete\") with the ev- ids for each criterion.")
    return HookDecision("continue", "The goal is still active. Open criteria: " + "; ".join(unmet[:5]) +
                        ". Work on them now if you can; if they are met, call update_goal(status=\"complete\") with "
                        "evidence ids; if you are blocked, call update_goal(status=\"blocked\"). Otherwise end the turn "
                        "with a short progress note; the goal continues next turn.")


@on_stop("research_gate")
def research_gate(ev: HookEvent) -> HookDecision:
    if ev.run.research_required and ev.run.research_validation is None and not ev.run.research_gate_nudged:
        return HookDecision("continue", "The goal declares a research completion check. Call research_review_gate "
                            "against the goal questions before your final brief.")
    return HookDecision()


@on_round("plan_required")
def plan_required(ev: HookEvent) -> str | None:
    if ev.run.planning == "required" and not ev.plan and ev.run.rounds == 2 and ev.extra.get("tool_calls", 0) > 0:
        return ("Planning reminder: this task uses tools; call update_plan with your steps now (skip only if the "
                "whole task is one lookup).")
    return None


@on_round("plan_stale")
def plan_stale(ev: HookEvent) -> str | None:
    if not planning.open_steps(ev.plan):
        return None
    since = ev.run.rounds - ev.run.last_plan_round
    if since >= ev.run.stale_rounds and ev.run.rounds - ev.run.last_stale_reminder >= ev.run.stale_rounds:
        ev.run.last_stale_reminder = ev.run.rounds
        return (f"Plan check: no update_plan for {since} model calls. Current plan:\n{planning.render(ev.plan)}\n"
                "Update step statuses if they changed (merge=true patches by id).")
    return None


def defaults(mode: str, *, has_goal_tools: bool = True) -> list[str]:
    if mode == "off":
        return []
    out = ["plan_incomplete"]
    if mode == "required":
        out += ["plan_required", "plan_stale"]
    if has_goal_tools:
        out += ["goal_incomplete", "research_gate"]
    return out


def validate(names: list[str]) -> list[str]:
    bad = [n for n in names if n not in ON_STOP and n not in ON_ROUND]
    if bad:
        raise ValueError(f"unknown hooks {bad}; known: {sorted({*ON_STOP, *ON_ROUND})}")
    return names
