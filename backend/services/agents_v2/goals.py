"""Thread goals (``/goal``), modelled on Codex goal mode.

A user (``/goal <objective>`` in chat) or a caller (``run_agent(goal=...)``) sets one goal per thread with done-when
criteria, a turn limit and a cost limit. The agent works toward it; when a turn ends with the goal still ``active``
the runtime starts another turn with a continuation prompt, until the agent closes it with ``update_goal`` or a
safety stop fires (turn/cost limit, repeated turns with no progress, repeated failures).

Rules the model cannot get around (enforced here, not in the prompt):
* only a user or caller creates, pauses, resumes or clears a goal; the model may only propose criteria, complete or
  block it;
* ``complete`` needs every criterion met and citing at least one evidence id retained in this run;
* ``blocked`` becomes final only when the same blocker is reported on two consecutive turns (or on the last turn).
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import select

from db.agent_goal_models import AgentGoal
from db.base import SessionLocal
from db.types import now

ACTIVE = "active"
TERMINAL = ("complete", "blocked", "abandoned", "budget_exhausted", "stopped")
DEFAULT_MAX_TURNS = 6
DEFAULT_BUDGET_USD = 3.0
MAX_IDLE_TURNS = 2
MAX_FAILED_TURNS = 2
KNOWN_CHECKS = ("delegation", "research_review_gate")


class GoalError(ValueError):
    pass


def as_dict(g: AgentGoal | None) -> dict[str, Any] | None:
    if g is None:
        return None
    met = sum(1 for c in g.done_when or [] if c.get("met"))
    return {"id": g.id, "thread_id": g.thread_id, "objective": g.objective, "done_when": list(g.done_when or []),
            "checks": list(g.checks or []), "status": g.status, "set_by": g.set_by, "max_turns": g.max_turns,
            "budget_usd": g.budget_usd, "turns_used": g.turns_used, "spent_usd": round(g.spent_usd or 0.0, 4),
            "summary": g.summary, "stop_reason": g.stop_reason, "criteria_met": met,
            "criteria_total": len(g.done_when or []), "plan": g.plan, "agent_id": g.agent_id,
            "updated_at": g.updated_at.isoformat() if g.updated_at else None}


def _row(db, thread_id: str, *, lock: bool = False) -> AgentGoal | None:
    q = select(AgentGoal).where(AgentGoal.thread_id == thread_id)
    if lock:
        q = q.with_for_update()
    return db.scalar(q)


def get(thread_id: str | None) -> dict[str, Any] | None:
    if not thread_id:
        return None
    with SessionLocal() as db:
        return as_dict(_row(db, thread_id))


def active(thread_id: str | None) -> dict[str, Any] | None:
    g = get(thread_id)
    return g if g and g["status"] == ACTIVE else None


def _criteria(values: list[Any] | None) -> list[dict[str, Any]]:
    out = []
    for v in values or []:
        text = (v.get("text") if isinstance(v, dict) else str(v)).strip()
        if text:
            out.append({"text": text[:300], "met": bool(isinstance(v, dict) and v.get("met")),
                        "ev_ids": list((v.get("ev_ids") if isinstance(v, dict) else None) or [])[:12]})
    if len(out) > 8:
        raise GoalError("at most 8 done-when criteria")
    return out


def _audit(action: str, thread_id: str, detail: dict[str, Any], actor: str = "harness") -> None:
    from services import audit

    try:
        with SessionLocal() as db:
            audit.record(db, actor=actor, action=action, target=thread_id, detail=detail)
            db.commit()
    except Exception:  # noqa: BLE001 - audit is best-effort here; the goal row is the source of truth
        pass


def set_goal(thread_id: str, objective: str, *, done_when: list[Any] | None = None, checks: list[str] | None = None,
             max_turns: int | None = None, budget_usd: float | None = None, set_by: str = "user",
             user_id: str | None = None, agent_id: str | None = None) -> dict[str, Any]:
    objective = (objective or "").strip()
    if not objective:
        raise GoalError("a goal needs an objective")
    if len(objective) > 2000:
        raise GoalError("keep the objective under 2000 characters")
    if max_turns is None or budget_usd is None:
        from services.agents_v2 import planning
        overrides = planning.workspace_overrides()
        max_turns = max_turns if max_turns is not None else overrides.get("goal_max_turns")
        budget_usd = budget_usd if budget_usd is not None else overrides.get("goal_budget_usd")
    bad = [c for c in checks or [] if c not in KNOWN_CHECKS]
    if bad:
        raise GoalError(f"unknown goal checks {bad}; known: {', '.join(KNOWN_CHECKS)}")
    with SessionLocal() as db:
        row = _row(db, thread_id, lock=True)
        if row is None:
            row = AgentGoal(thread_id=thread_id)
            db.add(row)
        row.id = f"goal_{uuid.uuid4().hex[:12]}"
        row.objective, row.done_when, row.checks = objective, _criteria(done_when), list(checks or [])
        row.status, row.set_by, row.user_id, row.agent_id = ACTIVE, set_by, user_id, agent_id
        row.max_turns = max(1, min(int(max_turns or DEFAULT_MAX_TURNS), 20))
        row.budget_usd = max(0.0, min(float(budget_usd if budget_usd is not None else DEFAULT_BUDGET_USD), 50.0))
        row.turns_used, row.spent_usd, row.summary, row.stop_reason = 0, 0.0, None, None
        row.blocker, row.idle_streak, row.failure_streak, row.progress, row.plan = None, 0, 0, {}, None
        row.updated_at = now()
        db.commit()
        out = as_dict(row)
    _audit("goal:set", thread_id, {"goal_id": out["id"], "objective": objective[:300], "set_by": set_by,
                                   "max_turns": out["max_turns"], "budget_usd": out["budget_usd"]},
           actor=f"user:{user_id}" if user_id else "harness")
    return out


def control(thread_id: str, action: str, *, user_id: str | None = None) -> dict[str, Any]:
    """User/caller controls: clear (abandon), pause, resume. The model never calls this."""
    with SessionLocal() as db:
        row = _row(db, thread_id, lock=True)
        if row is None:
            raise GoalError("this conversation has no goal")
        if action == "clear":
            row.status, row.stop_reason = "abandoned", "cleared by the user"
        elif action == "pause":
            if row.status != ACTIVE:
                raise GoalError(f"goal is {row.status}, not active")
            row.status = "paused"
        elif action == "resume":
            if row.status not in ("paused", "budget_exhausted", "stopped", "blocked"):
                raise GoalError(f"goal is {row.status}; only a paused or stopped goal can resume")
            row.status, row.stop_reason, row.idle_streak, row.failure_streak, row.blocker = ACTIVE, None, 0, 0, None
            if row.turns_used >= row.max_turns:
                row.max_turns = row.turns_used + max(2, row.max_turns // 2)
            if row.spent_usd >= row.budget_usd:
                row.budget_usd = round(row.spent_usd + max(1.0, row.budget_usd / 2), 2)
        else:
            raise GoalError(f"unknown goal action {action}")
        row.updated_at = now()
        db.commit()
        out = as_dict(row)
    _audit(f"goal:{action}", thread_id, {"goal_id": out["id"], "status": out["status"]},
           actor=f"user:{user_id}" if user_id else "harness")
    return out


def update_from_agent(thread_id: str, *, status: str, summary: str, criteria: list[Any] | None,
                      evidence_seen: set[str], blocker: str | None = None, agent_id: str | None = None) -> dict[str, Any]:
    """``update_goal`` tool body. Returns the goal plus a ``result`` the model reads."""
    from services.agents_v2.middleware import EV

    with SessionLocal() as db:
        row = _row(db, thread_id, lock=True)
        if row is None or row.status != ACTIVE:
            raise GoalError("there is no active goal on this conversation" if row is None
                            else f"the goal is {row.status}; only the user can reopen it")
        given = _criteria(criteria)
        for c in given:
            c["ev_ids"] = [e for e in dict.fromkeys(c["ev_ids"]) if EV.fullmatch(e)]
        result = ""
        if status == "active":
            if row.done_when:
                raise GoalError("the goal already has done-when criteria; work toward them (only the user can change them)")
            if not given:
                raise GoalError("pass the done-when criteria you propose")
            row.done_when = [{**c, "met": False, "ev_ids": []} for c in given]
            result = "criteria recorded; the user can edit them"
        elif status == "complete":
            merged = _merge_criteria(row.done_when or [], given)
            unmet = [c["text"] for c in merged if not c.get("met")]
            ungrounded = [c["text"] for c in merged if c.get("met") and not any(e in evidence_seen for e in c["ev_ids"])]
            if not merged:
                raise GoalError("state the done-when criteria with the evidence ids that meet each one")
            if unmet:
                raise GoalError("not complete; unmet criteria: " + "; ".join(unmet[:5]))
            if ungrounded:
                raise GoalError("each met criterion must cite an evidence id retained in this run; ungrounded: "
                                + "; ".join(ungrounded[:5]))
            row.done_when, row.status, row.summary = merged, "complete", summary[:2000]
            result = "goal complete"
        elif status == "blocked":
            reason = (blocker or summary or "").strip()
            if not reason:
                raise GoalError("say what blocks the goal and what would unblock it")
            prior = row.blocker or {}
            same = _similar(prior.get("reason", ""), reason)
            last_turn = row.turns_used + 1 >= row.max_turns
            if (same and prior.get("turn") == row.turns_used - 1) or last_turn:
                row.status, row.summary, row.stop_reason = "blocked", summary[:2000], reason[:500]
                result = "goal blocked"
            else:
                row.blocker = {"reason": reason[:500], "turn": row.turns_used}
                result = ("blocker recorded; the goal stays active. Try another route next turn. It becomes blocked "
                          "if the same blocker remains on the next turn.")
            if given:
                row.done_when = _merge_criteria(row.done_when or [], given)
        else:
            raise GoalError("status must be complete, blocked or active (to propose criteria)")
        row.updated_at = now()
        db.commit()
        out = as_dict(row)
    _audit("goal:update", thread_id, {"goal_id": out["id"], "requested": status, "status": out["status"],
                                      "criteria_met": out["criteria_met"]}, actor=f"agent:{agent_id or 'unknown'}")
    return {**out, "result": result}


def _merge_criteria(existing: list[dict], given: list[dict]) -> list[dict]:
    if not existing:
        return given
    out = [dict(c) for c in existing]
    for i, c in enumerate(out):
        match = next((g for g in given if _similar(g["text"], c["text"])), None)
        if match is None and len(given) == len(out):
            match = given[i]
        if match:
            out[i] = {**c, "met": match["met"], "ev_ids": match["ev_ids"]}
    return out


def _similar(a: str, b: str) -> bool:
    wa, wb = set(re.findall(r"[a-z0-9]+", a.lower())), set(re.findall(r"[a-z0-9]+", b.lower()))
    return bool(wa and wb) and len(wa & wb) / max(1, min(len(wa), len(wb))) >= 0.6


def after_turn(thread_id: str, result: dict[str, Any], *, failed: bool = False) -> dict[str, Any] | None:
    """Account one finished turn. Returns ``{"continue": bool, "goal": ..., "message": ...}`` or None (no goal)."""
    from services.agents_v2 import planning
    from services.agents_v2.middleware import _run_cost

    with SessionLocal() as db:
        row = _row(db, thread_id, lock=True)
        if row is None:
            return None
        cost = _run_cost(result["run_id"]) if result.get("run_id") else 0.0
        if row.status != ACTIVE:
            # The agent closed the goal during this turn: still count the turn and its cost.
            if result.get("goal_turn") == row.id:
                row.turns_used += 1
                row.spent_usd = (row.spent_usd or 0.0) + cost
                row.updated_at = now()
                db.commit()
            return {"continue": False, "goal": as_dict(row), "message": None}
        row.turns_used += 1
        row.spent_usd = (row.spent_usd or 0.0) + cost
        plan = result.get("plan")
        if plan is not None:
            row.plan = plan
        evidence = len(result.get("source_evidence_ids") or [])
        closed = sum(1 for s in plan or [] if s.get("status") in planning.CLOSED)
        prior = row.progress or {}
        progressed = evidence > int(prior.get("evidence", 0)) or closed > int(prior.get("closed_steps", 0))
        row.progress = {"evidence": max(evidence, int(prior.get("evidence", 0))), "closed_steps": closed}
        row.idle_streak = 0 if progressed else row.idle_streak + 1
        row.failure_streak = row.failure_streak + 1 if failed else 0
        reason = None
        if row.failure_streak >= MAX_FAILED_TURNS:
            row.status, reason = "stopped", f"{row.failure_streak} turns in a row failed"
        elif row.idle_streak >= MAX_IDLE_TURNS:
            row.status, reason = "stopped", f"{row.idle_streak} turns in a row made no progress (no new evidence or closed steps)"
        elif row.spent_usd >= row.budget_usd:
            row.status, reason = "budget_exhausted", f"spent ${row.spent_usd:.2f} of ${row.budget_usd:.2f}"
        elif row.turns_used >= row.max_turns:
            row.status, reason = "budget_exhausted", f"used {row.turns_used} of {row.max_turns} turns"
        elif str(result.get("stopped") or "").startswith("paused"):
            row.status, reason = "stopped", result["stopped"]
        elif result.get("interrupt"):
            reason = "waiting for the user"  # stays active; continues after the user answers
        if row.status != ACTIVE:
            row.stop_reason = reason
        row.updated_at = now()
        db.commit()
        out = as_dict(row)
    go = out["status"] == ACTIVE and not result.get("interrupt")
    _audit("goal:continue" if go else ("goal:" + ("exhausted" if out["status"] == "budget_exhausted" else
                                                    "stopped" if out["status"] == "stopped" else "turn")),
           thread_id, {"goal_id": out["id"], "turn": out["turns_used"], "spent_usd": out["spent_usd"],
                       "status": out["status"], "reason": reason})
    return {"continue": go, "goal": out, "message": continuation_prompt(out) if go else None}


def continuation_prompt(goal: dict[str, Any]) -> str:
    """Codex ``continuation.md`` adapted: budget, progress check, completion audit, blocked audit."""
    from services.agents_v2 import planning

    lines = [f"[goal continuation {goal['turns_used'] + 1}/{goal['max_turns']}] Continue toward the goal.",
             f"Objective: {goal['objective']}"]
    crit = goal.get("done_when") or []
    if crit:
        lines.append("Done when:")
        lines += [f"- [{'x' if c.get('met') else ' '}] {c['text']}" for c in crit]
    else:
        lines.append("No done-when criteria yet: propose 2-5 with update_goal(status=\"active\", criteria=[...]) first.")
    if goal.get("plan"):
        lines.append("Current plan:\n" + planning.render(goal["plan"]))
    lines.append(f"Budget used: {goal['turns_used']}/{goal['max_turns']} turns, ${goal['spent_usd']:.2f}/${goal['budget_usd']:.2f}.")
    lines.append("Progress check: if the last turn added no evidence and closed no steps, change approach instead of "
                 "repeating it. Completion audit: call update_goal(status=\"complete\") only when every criterion is met "
                 "and cites retained evidence ids. Blocked audit: if a blocker cannot be resolved with your tools, call "
                 "update_goal(status=\"blocked\") and say what would unblock it.")
    return "\n".join(lines)


def state_message(goal: dict[str, Any]) -> str:
    crit = goal.get("done_when") or []
    body = "\n".join(f"- [{'x' if c.get('met') else ' '}] {c['text']}" for c in crit) or "- (none yet: propose criteria with update_goal)"
    checks = f"\nHarness checks: {', '.join(goal['checks'])}" if goal.get("checks") else ""
    return (f"Active goal (set by {goal['set_by']}; turn {goal['turns_used'] + 1} of {goal['max_turns']}): "
            f"{goal['objective']}\nDone when:\n{body}{checks}")
