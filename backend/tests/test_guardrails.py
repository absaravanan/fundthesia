"""H31 guardrail-bypass tests: each guardrail has a test that fails if it can be skipped."""

from datetime import datetime, timedelta, timezone

import pytest

from services.config import store
from services.insights.route import downgrade_only, route
from services.llm.prompts import PromptError, inline
from services.llm.roles import PolicyError, check_judge_family, resolve
from services.verify import citations
from services.workflow.preset import PresetError, from_body
from tests.helpers import put


def test_reader_cannot_have_tools(db):
    with pytest.raises(store.ConfigError):
        store.propose(db, pack="p", kind="agent", key="r", body={"front": {"id": "r", "trust_tier": "reader",
                                                                           "max_tool_rounds": 3}, "text": ""})
    assert resolve("x", profile_body={"model": "fake/a", "max_tool_rounds": 9}, tier="reader").max_tool_rounds == 0


def test_untrusted_agent_block_forced_to_reader(db):
    from services.config.store import ConfigView
    from services.workflow.preset import PresetStep, resolve_block

    put(db, "p", "block", "insights.triage", {"block": "insights.triage", "reads_untrusted": True,
                                               "impl": {"kind": "agent", "agent": "orchestrator", "fn": "insights.triage"}})
    rb = resolve_block(ConfigView(db=db, pack="p"), PresetStep(id="t", block="insights.triage"))
    assert rb.kind == "llm" and "tool-less" in rb.forced


def test_infrastructure_block_cannot_be_agent(db):
    with pytest.raises(store.ConfigError):
        store.propose(db, pack="p", kind="block", key="b", body={"block": "b", "infrastructure": True,
                                                                  "impl": {"kind": "llm"}})


def test_verification_cannot_be_removed_from_a_sending_preset():
    with pytest.raises(PresetError, match="verification cannot be removed"):
        from_body({"name": "x", "steps": [{"id": "a", "block": "insights.revise"},
                                          {"id": "s", "block": "insights.send", "input_from": "a"}]}, pack="p")


def test_judge_family_must_differ(strict_judge_family):
    with pytest.raises(PolicyError):
        check_judge_family(resolve("j", profile_body={"model": "openai/gpt-5.2"}),
                           resolve("w", profile_body={"model": "openai/gpt-5-mini"}))


def test_risk_table_only_downgrades():
    assert downgrade_only("digest", "alert") == "digest"
    assert downgrade_only("alert", "suppress") == "suppress"
    assert downgrade_only("high", "critical") == "high"


def test_caps_never_add_alerts(db):
    rules = {"table": {"hit": "first", "inputs": ["audience", "tier"], "outputs": ["decision"],
                       "rows": [{"id": "r1", "when": {"tier": '"high"'}, "then": {"decision": "digest"}},
                                {"id": "r9", "when": {}, "then": {"decision": "suppress"}}]}}
    at = datetime(2026, 11, 7, 12, tzinfo=timezone.utc)
    out = route(db, routing_rules=rules, insight_inputs={"tier": "high"}, story_id="s", audiences=["investment"], at=at,
                caps={"investment": 0}, risk={"investment": "alert"})
    assert out[0].decision == "digest"


def test_quiet_hours_hold_non_urgent(db):
    rules = {"table": {"hit": "first", "inputs": ["audience"], "outputs": ["decision"],
                       "rows": [{"id": "r1", "when": {}, "then": {"decision": "alert"}}]}}
    night = datetime(2026, 11, 7, 23, 30, tzinfo=timezone.utc)  # 00:30 Berlin
    d = route(db, routing_rules=rules, insight_inputs={"tier": "high", "type": "release"}, story_id="s",
              audiences=["investment"], at=night)[0]
    assert d.hold_until is not None and d.hold_until.hour == 7
    d2 = route(db, routing_rules=rules, insight_inputs={"tier": "critical"}, story_id="s2", audiences=["investment"],
               at=night)[0]
    assert d2.hold_until is None


def test_citations_strip_unknown_and_refuse_empty():
    assert citations.check([{"text": "x", "ev": ["ev-00000000"]}], []).refused
    r = citations.check([{"text": "x [ev-deadbeef]", "ev": ["ev-12345678"]}], ["ev-12345678"])
    assert not r.ok and r.stripped == ["ev-deadbeef"] and r.claims[0]["status"] == "struck"
    assert citations.check([{"text": "x [ev-12345678]", "ev": ["ev-12345678"]}], ["ev-12345678"]).ok
    text, removed = citations.strip_unknown("a [ev-12345678] b [ev-deadbeef]", ["ev-12345678"])
    assert text == "" and removed == ["ev-deadbeef"]
    text, removed = citations.strip_unknown("Known [ev-12345678]. Unknown [ev-deadbeef].", ["ev-12345678"])
    assert text == "Known [ev-12345678]." and removed == ["ev-deadbeef"]


def test_send_is_idempotent(db):
    from services.workflow.ledgers import claim_alert

    assert claim_alert(db, story_id="s", audience="investment", rule="r1", period="2026-11-07")
    assert not claim_alert(db, story_id="s", audience="investment", rule="r1", period="2026-11-07")


def test_prompts_are_date_free_and_hard_caps_shrink(db):
    with pytest.raises(PromptError):
        inline("p", "Now is {{now}}", "x")
    from services.llm import budget

    budget.ensure_hard_budgets(db)
    with pytest.raises(budget.BudgetError):
        budget.set_budget(db, scope="global", scope_key="*", period="day", cap_usd=10_000)


def test_clock_clamps_model_dates():
    from services.workflow.clock import Clock

    c = Clock.replay("2026-06-01")
    assert c.clamp(c.as_of + timedelta(days=30)) == c.as_of


def test_licences_and_acronyms_are_not_tickers():
    from services.verify.dates import off_map_tickers

    assert off_map_tickers("Released under the MIT licence with an API and RAG support", {"NVDA"}) == []
    assert off_map_tickers("Bad news for TSLA", {"NVDA"}) == ["TSLA"]


def test_strip_unknown_keeps_a_json_answer_parseable():
    import json

    from services.verify.citations import strip_unknown

    bad = "ev-" + "d" * 64
    answer = json.dumps({"insights": [{"claim": f"Pricing cut [ev-11111111] and [{bad}].",
                                       "evidence": ["ev-11111111", bad]}]})
    text, removed = strip_unknown(answer, {"ev-11111111"})
    assert removed == [bad]
    assert json.loads(text) == {"insights": [{"claim": "Pricing cut [ev-11111111] and .", "evidence": ["ev-11111111"]}]}
    # Prose before the JSON is stripped by sentence; the JSON keeps its structure.
    text, _ = strip_unknown(f"Here is my answer [{bad}].\n```json\n{answer}\n```", {"ev-11111111"})
    assert json.loads(text[text.index("{"):text.rindex("}") + 1])["insights"][0]["evidence"] == ["ev-11111111"]
    assert "Here is my answer" not in text
    # Prose still loses the whole sentence that cites an unknown id.
    assert strip_unknown(f"Kept [ev-11111111]. Dropped [{bad}].", {"ev-11111111"})[0] == "Kept [ev-11111111]."
