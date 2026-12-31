"""Scripted agent runs: plan state, the plan-incomplete stop hook and its caps, thread goals and continuation turns."""

import json
import re

import pytest

from db.config_models import AuditLog
from services.agents_v2 import goals, runner
from services.auth import Principal
from services.llm.providers import ProviderResponse
from tests.helpers import put

ANALYST = Principal(user_id="u1", role="analyst", audiences=("investment",))
EV = re.compile(r"ev-(?:[0-9a-f]{64}|[0-9a-f]{8})(?![0-9a-f])")
HARNESS = "[harness check"


def tc(name, args, i=0):
    return {"id": f"call_{name}_{i}", "name": name, "args": args}


def tools(req):
    return [m for m in req.messages if m["role"] == "tool"]


def users(req):
    return [str(m.get("content")) for m in req.messages if m["role"] == "user"]


def final(text):
    return ProviderResponse(content=text, finish_reason="stop")


def calls(*items):
    return ProviderResponse(content="", finish_reason="tool_calls", tool_calls=list(items))


@pytest.fixture
def agent(frontier):
    put(frontier, "frontier", "agent", "plan_tester", {"front": {
        "id": "plan_tester", "trust_tier": "analyst", "model_role": "orchestrator", "tools": ["core"],
        "max_tool_rounds": 8, "budget_usd": 1.0, "planning": "required"}, "text": "You test planning."})
    return "plan_tester"


OPEN_PLAN = {"plan": [{"id": "read", "step": "Read sources", "status": "in_progress"},
                      {"id": "answer", "step": "Write the answer", "status": "pending"}]}
CLOSE_PLAN = {"merge": True, "plan": [{"id": "read", "status": "completed"}, {"id": "answer", "status": "completed"}]}


async def test_open_plan_is_sent_back_then_closed_and_survives_next_turn(agent, frontier, fake_llm):
    def script(req):
        n, nudged = len(tools(req)), any(HARNESS in u for u in users(req))
        if n == 0:
            return calls(tc("update_plan", OPEN_PLAN))
        if n == 1 and not nudged:
            return final("Answer with the plan still open.")
        if n == 1:
            return calls(tc("update_plan", CLOSE_PLAN, 1))
        return final("Final answer.")

    fake_llm.script = script
    res = await runner.run_agent(agent, "Do a two-step task", principal=ANALYST, thread_id="thr-plan-1")
    assert res["answer"] == "Final answer."
    assert res["plan_status"] == "complete" and res["plan_nudges"] == 1
    assert [s["status"] for s in res["plan"]] == ["completed", "completed"]
    assert res["plan_hooks"][0]["hooks"] == ["plan_incomplete"]
    frontier.expire_all()
    actions = [a for (a,) in frontier.query(AuditLog.action).filter(AuditLog.target == "thr-plan-1")]
    assert "plan:update" in actions and "hook:plan_incomplete" in actions

    # Next turn on the same thread: the plan comes back from the checkpoint, not from the model.
    fake_llm.script = lambda req: final("You're welcome.")
    res2 = await runner.run_agent(agent, "thanks", principal=ANALYST, thread_id="thr-plan-1")
    assert res2["plan_status"] == "complete" and res2["plan"] == res["plan"] and res2["plan_nudges"] == 0


async def test_nudges_stop_at_the_cap_and_answer_says_incomplete(agent, fake_llm):
    def script(req):
        return calls(tc("update_plan", OPEN_PLAN)) if not tools(req) else final("Done, I think.")

    fake_llm.script = script
    res = await runner.run_agent(agent, "Do a two-step task", principal=ANALYST)
    assert res["plan_nudges"] == 2 and res["plan_status"] == "incomplete"
    assert "Plan incomplete: Read sources (in_progress), Write the answer (pending)." in res["answer"]


async def test_no_nudge_with_fewer_than_two_calls_left(frontier, fake_llm):
    put(frontier, "frontier", "agent", "short_planner", {"front": {
        "id": "short_planner", "trust_tier": "analyst", "model_role": "orchestrator", "tools": ["core"],
        "max_tool_rounds": 1, "planning": "required"}, "text": "short"})
    fake_llm.script = lambda req: calls(tc("update_plan", OPEN_PLAN)) if not tools(req) else final("Out of calls.")
    res = await runner.run_agent("short_planner", "go", principal=ANALYST)
    assert res["plan_nudges"] == 0 and res["plan_status"] == "incomplete"


async def test_invalid_plan_returns_a_fixable_error(agent, fake_llm):
    seen = {}

    def script(req):
        if not tools(req):
            return calls(tc("update_plan", {"plan": [{"step": "a", "status": "in_progress"},
                                                      {"step": "b", "status": "in_progress"}]}))
        seen["error"] = json.loads(tools(req)[0]["content"])
        return final("ok")

    fake_llm.script = script
    res = await runner.run_agent(agent, "go", principal=ANALYST)
    assert seen["error"]["code"] == "invalid_plan" and "exactly one step in_progress" in seen["error"]["error"]
    assert res["plan_status"] == "none"


async def test_two_update_plan_calls_in_one_response_are_rejected(agent, fake_llm):
    def script(req):
        if not tools(req):
            return calls(tc("update_plan", OPEN_PLAN, 0), tc("update_plan", CLOSE_PLAN, 1))
        return final("ok")

    fake_llm.script = script
    res = await runner.run_agent(agent, "go", principal=ANALYST)
    assert res["plan_status"] == "none"


async def test_caller_goal_continues_until_completed_with_evidence(agent, fake_llm):
    def script(req):
        latest = users(req)[-1] if users(req) else ""
        msgs = tools(req)
        if latest.startswith("[goal continuation"):
            ev = next(e for m in msgs for e in EV.findall(m["content"]))
            if not any("goal complete" in m["content"] for m in msgs):
                return calls(tc("update_goal", {"status": "complete", "summary": "Gap sized.",
                                                "criteria": [{"text": "funding gap sized", "met": True, "ev_ids": [ev]}]}, 9))
            return final("Goal complete.")
        if not msgs:
            return calls(tc("calc", {"expression": "a-b", "values": {"a": 10, "b": 4}}))
        return final("Progress: computed the gap; more next turn.")

    fake_llm.script = script
    res = await runner.run_agent(agent, "Size the gap", principal=ANALYST, thread_id="thr-goal-1",
                                 goal={"objective": "Size the funding gap", "done_when": ["funding gap sized"],
                                       "max_turns": 3})
    assert res["goal"]["status"] == "complete" and res["goal"]["criteria_met"] == 1
    assert len(res["goal_turns"]) == 2 and res["answer"] == "Goal complete."
    assert goals.get("thr-goal-1")["turns_used"] == 2


async def test_goal_tools_hidden_without_a_goal(agent, fake_llm):
    names = {}

    def script(req):
        names["tools"] = {t.get("name") or t.get("function", {}).get("name") for t in req.tools or []}
        return final("ok")

    fake_llm.script = script
    await runner.run_agent(agent, "hi", principal=ANALYST)
    assert "update_plan" in names["tools"] and not {"get_goal", "update_goal"} & names["tools"]


def test_update_goal_rules(frontier):
    goals.set_goal("thr-goal-2", "Assess dilution", done_when=["dilution table"], user_id="u1")
    with pytest.raises(goals.GoalError, match="unmet criteria"):
        goals.update_from_agent("thr-goal-2", status="complete", summary="", criteria=[], evidence_seen=set())
    with pytest.raises(goals.GoalError, match="retained in this run"):
        goals.update_from_agent("thr-goal-2", status="complete", summary="", evidence_seen=set(),
                                criteria=[{"text": "dilution table", "met": True, "ev_ids": ["ev-0000aaaa"]}])
    with pytest.raises(goals.GoalError, match="already has done-when criteria"):
        goals.update_from_agent("thr-goal-2", status="active", summary="", criteria=["x"], evidence_seen=set())
    out = goals.update_from_agent("thr-goal-2", status="complete", summary="done", evidence_seen={"ev-0000aaaa"},
                                  criteria=[{"text": "dilution table", "met": True, "ev_ids": ["ev-0000aaaa"]}])
    assert out["status"] == "complete"
    with pytest.raises(goals.GoalError, match="only the user can reopen"):
        goals.update_from_agent("thr-goal-2", status="blocked", summary="x", criteria=[], evidence_seen=set())


def test_blocked_becomes_final_only_when_it_repeats(frontier):
    goals.set_goal("thr-goal-3", "Read the 10-K", user_id="u1", max_turns=5)
    first = goals.update_from_agent("thr-goal-3", status="blocked", summary="", criteria=[], evidence_seen=set(),
                                    blocker="The 10-K text is not in the source store")
    assert first["status"] == "active" and "stays active" in first["result"]
    goals.after_turn("thr-goal-3", {"source_evidence_ids": ["ev-1"], "plan": None})
    second = goals.update_from_agent("thr-goal-3", status="blocked", summary="", criteria=[], evidence_seen=set(),
                                     blocker="10-K text is still not in the source store")
    assert second["status"] == "blocked"


def test_safety_stops_and_user_controls(frontier):
    goals.set_goal("thr-goal-4", "Keep going", user_id="u1", max_turns=6)
    assert goals.after_turn("thr-goal-4", {"source_evidence_ids": ["ev-1"]})["continue"] is True
    assert goals.after_turn("thr-goal-4", {"source_evidence_ids": ["ev-1"]})["continue"] is True  # idle 1
    step = goals.after_turn("thr-goal-4", {"source_evidence_ids": ["ev-1"]})  # idle 2
    assert step["continue"] is False and step["goal"]["status"] == "stopped" and "no progress" in step["goal"]["stop_reason"]
    resumed = goals.control("thr-goal-4", "resume", user_id="u1")
    assert resumed["status"] == "active"
    assert goals.control("thr-goal-4", "pause")["status"] == "paused"
    assert goals.after_turn("thr-goal-4", {})["continue"] is False

    goals.set_goal("thr-goal-5", "One turn only", user_id="u1", max_turns=1)
    step = goals.after_turn("thr-goal-5", {"source_evidence_ids": ["ev-1"]})
    assert step["goal"]["status"] == "budget_exhausted" and step["continue"] is False

    goals.set_goal("thr-goal-6", "Wait for approval", user_id="u1")
    step = goals.after_turn("thr-goal-6", {"interrupt": [{"type": "approval"}], "source_evidence_ids": ["ev-1"]})
    assert step["continue"] is False and step["goal"]["status"] == "active"

    with pytest.raises(goals.GoalError, match="unknown goal checks"):
        goals.set_goal("thr-goal-7", "x", checks=["keywords"])
    assert "Done when" in goals.continuation_prompt(goals.get("thr-goal-6")) or "propose" in goals.continuation_prompt(goals.get("thr-goal-6"))
