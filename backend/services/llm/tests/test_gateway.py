import pytest
from pydantic import BaseModel

from services.llm import budget, gateway
from services.llm.prompts import PromptError, inline
from services.llm.providers import ProviderResponse
from services.llm.roles import PolicyError, check_judge_family, resolve
from services.llm.types import Abstain, LLMResult, Usage
from tests.helpers import put, seed_profiles


class Out(BaseModel):
    label: str
    score: float


P = inline("unit", "Classify.", "Text: {{text}}")


async def test_cache_hit_then_miss_on_version_or_setting_change(db, fake_llm):
    seed_profiles(db)
    fake_llm.script = lambda req: {"label": "x", "score": 0.5}
    r1 = await gateway.call("triage", P, {"text": "a"}, schema=Out)
    assert isinstance(r1, LLMResult) and not r1.cache_hit and r1.parsed.label == "x" and r1.cost_usd > 0
    r2 = await gateway.call("triage", P, {"text": "a"}, schema=Out)
    assert r2.cache_hit and r2.cost_usd == 0 and len(fake_llm.calls) == 1
    # new prompt version → miss
    await gateway.call("triage", inline("unit", "Classify.", "Text: {{text}}", version=2), {"text": "a"}, schema=Out)
    assert len(fake_llm.calls) == 2
    # resolved-setting change (temperature) → miss
    await gateway.call("triage", P, {"text": "a"}, schema=Out, overrides={"temperature": 0.7})
    assert len(fake_llm.calls) == 3
    # cache_only replay of the original → hit at $0
    import os
    os.environ["LLM_MODE"] = "cache_only"
    r3 = await gateway.call("triage", P, {"text": "a"}, schema=Out)
    assert r3.cache_hit
    miss = await gateway.call("triage", P, {"text": "zzz"}, schema=Out)
    assert isinstance(miss, Abstain) and miss.reason == "cache_miss"


async def test_malformed_repairs_once_then_abstains(db, fake_llm):
    seed_profiles(db)
    replies = iter(["not json", '{"label": "ok", "score": 1}'])
    fake_llm.script = lambda req: next(replies)
    r = await gateway.call("triage", P, {"text": "b"}, schema=Out)
    assert isinstance(r, LLMResult) and r.outcome == "repaired" and r.parsed.score == 1
    fake_llm.script = lambda req: "still not json"
    r = await gateway.call("triage", P, {"text": "c"}, schema=Out)
    assert isinstance(r, Abstain) and r.reason == "schema"
    # failures are not cached
    fake_llm.script = lambda req: {"label": "late", "score": 0}
    r = await gateway.call("triage", P, {"text": "c"}, schema=Out)
    assert isinstance(r, LLMResult) and not r.cache_hit


async def test_truncated_abstains_and_drops_tool_calls(db, fake_llm):
    seed_profiles(db)
    fake_llm.script = lambda req: ProviderResponse(content='{"label": "x"', finish_reason="length",
                                                   tool_calls=[{"id": "1", "name": "publish", "args": {}}],
                                                   usage=Usage(10, 500))
    r = await gateway.call("triage", P, {"text": "d"}, schema=Out)
    assert isinstance(r, Abstain) and r.reason == "truncated"
    fake_llm.script = lambda req: ProviderResponse(content="{}", finish_reason=None)
    r = await gateway.call("triage", P, {"text": "e"}, schema=Out)
    assert isinstance(r, Abstain) and r.reason == "provider_error"


async def test_budget_skip_hold_degrade(db, fake_llm):
    seed_profiles(db)
    fake_llm.script = lambda req: {"label": "x", "score": 0.1}
    await gateway.call("triage", P, {"text": "spend"}, schema=Out, ref={"workflow": "wf1"})
    budget.set_budget(db, scope="workflow", scope_key="wf1", period="day", cap_usd=1e-9, action="skip_llm")
    db.commit()
    r = await gateway.call("triage", P, {"text": "more"}, schema=Out, ref={"workflow": "wf1"})
    assert isinstance(r, Abstain) and r.reason == "budget_skip" and r.degraded
    budget.set_budget(db, scope="workflow", scope_key="wf1", period="day", cap_usd=1e-9, action="hold")
    db.commit()
    r = await gateway.call("triage", P, {"text": "more2"}, schema=Out, ref={"workflow": "wf1"})
    assert isinstance(r, Abstain) and r.reason == "budget_hold"
    from db.llm_models import BudgetEvent, HeldCall
    assert db.query(HeldCall).count() == 1 and db.query(BudgetEvent).count() == 2
    budget.set_budget(db, scope="workflow", scope_key="wf1", period="day", cap_usd=1e-9, action="degrade",
                      degrade_to="cheap")
    db.commit()
    r = await gateway.call("triage", P, {"text": "more3"}, schema=Out, ref={"workflow": "wf1"})
    assert isinstance(r, Abstain)  # a cheaper model cannot spend beyond an exhausted hard scope
    # other workflows unaffected
    r = await gateway.call("triage", P, {"text": "other"}, schema=Out, ref={"workflow": "wf2"})
    assert isinstance(r, LLMResult) and r.model == "fake/cheap"


def test_hard_caps_only_shrink(db):
    budget.ensure_hard_budgets(db)
    with pytest.raises(budget.BudgetError):
        budget.set_budget(db, scope="global", scope_key="*", period="total", cap_usd=1000)
    budget.set_budget(db, scope="global", scope_key="*", period="total", cap_usd=50)


def test_same_family_judge_rejected_and_policy_clip(strict_judge_family):
    writer = resolve("writer", profile_body={"model": "anthropic/claude-sonnet-5-5"})
    with pytest.raises(PolicyError):
        check_judge_family(resolve("judge_a", profile_body={"model": "anthropic/claude-haiku-5-5"}), writer)
    check_judge_family(resolve("judge_a", profile_body={"model": "openai/gpt-5.2"}), writer)
    with pytest.raises(PolicyError):
        resolve("x", profile_body={"model": "evil/model"})
    s = resolve("x", profile_body={"model": "fake/a", "max_output_tokens": 99999, "max_tool_rounds": 5}, tier="reader")
    assert s.max_output_tokens == 8000 and s.max_tool_rounds == 0
    s = resolve("x", profile_body={"model": "fake/a"}, block_llm={"model": "fake/b", "temperature": 0.3},
                run_override={"temperature": 0.1}, pack_override={"max_output_tokens": 100}, tier="analyst")
    assert (s.model, s.temperature, s.max_output_tokens) == ("fake/b", 0.1, 100)


def test_prompts_must_be_date_free():
    with pytest.raises(PromptError):
        inline("bad", "Today is {{today}}", "x")


async def test_pack_override_from_config(db, fake_llm):
    seed_profiles(db)
    put(db, "evpack", "pack", "evpack", {"name": "evpack", "model_overrides": {"extract": {"model": "fake/ev"}}})
    from services.config.store import ConfigView
    view = ConfigView(db=db, pack="evpack")
    fake_llm.script = lambda req: "plain"
    r = await gateway.call("extract", P, {"text": "f"}, view=view)
    assert r.model == "fake/ev" and "evpack/pack/evpack" in view.pins
