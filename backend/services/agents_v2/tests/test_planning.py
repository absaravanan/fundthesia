"""Plan rules (``planning.apply_update``), plan status, hook decisions and spec keys — no database or model."""

import pytest

from services.agents_v2 import hooks, planning
from services.agents_v2.middleware import AgentRun


def _plan(*statuses):
    return [{"id": f"s{i}", "step": f"Step {i}", "status": st} for i, st in enumerate(statuses)]


def test_replace_derives_ids_and_defaults_pending():
    plan = planning.apply_update(None, [{"step": "Read the 10-Q liquidity note", "status": "in_progress"},
                                        {"step": "Size the funding gap"}])
    assert [s["id"] for s in plan] == ["read_the_10_q_liquidity_note", "size_the_funding_gap"]
    assert [s["status"] for s in plan] == ["in_progress", "pending"]
    assert planning.status(plan) == "incomplete" and "next: read_the_10_q" in planning.summary(plan)


def test_merge_patches_by_id_and_appends_new_steps():
    cur = _plan("in_progress", "pending")
    plan = planning.apply_update(cur, [{"id": "s0", "status": "completed"}, {"id": "s1", "status": "in_progress"},
                                       {"step": "Independent check"}], merge=True)
    assert [s["status"] for s in plan] == ["completed", "in_progress", "pending"]
    assert plan[2]["id"] == "independent_check"


def test_legacy_shape_still_accepted():
    plan = planning.apply_update(None, [{"step": "a", "status": "done"}, {"content": "b", "status": "todo"}])
    assert [s["status"] for s in plan] == ["completed", "pending"]
    assert planning.legacy_steps(plan)[0] == {"id": "a", "step": "a", "status": "completed"}


@pytest.mark.parametrize("items,merge,message", [
    ([{"step": "a", "status": "in_progress"}, {"step": "b", "status": "in_progress"}], False, "exactly one step in_progress"),
    ([{"step": "a", "status": "skipped"}], False, "add a note"),
    ([{"step": "a", "status": "blocked", "note": " "}], False, "add a note"),
    ([{"status": "pending"}], False, "needs step text"),
    ([{"id": "nope", "status": "completed"}], True, "unknown step id"),
    ([{"step": f"s{i}"} for i in range(13)], False, "at most 12"),
    ([], False, "at least one step"),
])
def test_invalid_updates_explain_the_fix(items, merge, message):
    with pytest.raises(planning.PlanError, match=message):
        planning.apply_update(_plan("pending"), items, merge=merge)


def test_completed_step_cannot_reopen():
    with pytest.raises(planning.PlanError, match="already completed"):
        planning.apply_update(_plan("completed"), [{"id": "s0", "status": "pending"}], merge=True)


def test_status_closed_steps():
    assert planning.status(None) == "none"
    assert planning.status(_plan("completed", "skipped")) == "complete"
    assert planning.status(_plan("completed", "pending")) == "incomplete"


def test_default_modes_by_tier():
    assert planning.default_mode("reader", 0) == "off"
    assert planning.default_mode("writer", 6) == "optional"
    assert planning.default_mode("analyst", 3) == "optional"
    assert planning.default_mode("analyst", 8) == "required"
    assert planning.instructions("off", goals=True) == ""
    assert "call update_plan first" in planning.instructions("required", goals=False)
    assert "update_goal" in planning.instructions("optional", goals=True)


def _run(**kw):
    run = AgentRun(run_id="r", agent_id="a", thread_id="t", budget_usd=1, max_rounds=8, clock=None, tier="analyst")
    for k, v in kw.items():
        setattr(run, k, v)
    return run


def test_plan_incomplete_hook_continues_only_with_open_steps():
    open_ = hooks.plan_incomplete(hooks.HookEvent(run=_run(), plan=_plan("completed", "in_progress"), goal=None))
    assert open_.action == "continue" and "s1 (in_progress)" in open_.reason
    assert hooks.plan_incomplete(hooks.HookEvent(run=_run(), plan=_plan("completed"), goal=None)).action == "allow"
    assert hooks.plan_incomplete(hooks.HookEvent(run=_run(), plan=[], goal=None)).action == "allow"
    honest = hooks.plan_incomplete(hooks.HookEvent(run=_run(), plan=_plan("pending"), goal=None,
                                                   structured={"status": "incomplete"}))
    assert honest.action == "allow"


def test_goal_hook_nudges_once_per_turn():
    goal = {"status": "active", "done_when": [{"text": "gap sized", "met": False}]}
    run = _run()
    assert hooks.goal_incomplete(hooks.HookEvent(run=run, plan=[], goal=goal)).action == "continue"
    run.goal_nudged = True
    assert hooks.goal_incomplete(hooks.HookEvent(run=run, plan=[], goal=goal)).action == "allow"
    assert hooks.goal_incomplete(hooks.HookEvent(run=_run(), plan=[], goal={**goal, "status": "complete"})).action == "allow"


def test_round_hooks_remind_without_blocking():
    run = _run(planning="required", rounds=2)
    assert "update_plan" in hooks.plan_required(hooks.HookEvent(run=run, plan=[], goal=None, extra={"tool_calls": 1}))
    assert hooks.plan_required(hooks.HookEvent(run=run, plan=[], goal=None, extra={"tool_calls": 0})) is None
    stale = _run(rounds=6, last_plan_round=1)
    text = hooks.plan_stale(hooks.HookEvent(run=stale, plan=_plan("in_progress"), goal=None))
    assert text and "no update_plan for 5" in text
    assert hooks.plan_stale(hooks.HookEvent(run=stale, plan=_plan("in_progress"), goal=None)) is None  # once per window


def test_spec_planning_keys_validate():
    from services.agents_v2.spec import from_body
    from services.config.store import ConfigError

    spec = from_body({"front": {"id": "x", "trust_tier": "analyst", "max_tool_rounds": 8}, "text": ""})
    assert spec.planning_mode == "required" and "plan_incomplete" in spec.hook_names and "goal_incomplete" in spec.hook_names
    writer = from_body({"front": {"id": "w", "trust_tier": "writer", "max_tool_rounds": 4}, "text": ""})
    assert writer.planning_mode == "optional" and writer.hook_names == ["plan_incomplete"]
    custom = from_body({"front": {"id": "c", "trust_tier": "analyst", "planning": "optional", "hooks": ["plan_incomplete"]}, "text": ""})
    assert custom.hook_names == ["plan_incomplete"]
    with pytest.raises(ConfigError, match="unknown hooks"):
        from_body({"front": {"id": "b", "trust_tier": "analyst", "hooks": ["nope"]}, "text": ""})
    with pytest.raises(ConfigError, match="planning must be"):
        from_body({"front": {"id": "b", "trust_tier": "analyst", "planning": "always"}, "text": ""})
