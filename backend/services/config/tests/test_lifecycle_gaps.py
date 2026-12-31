"""Config-time judge ≠ writer family rule; ``config_test`` before/after dry runs; skill ``schema`` field."""

import pytest

from db.insight_models import Extraction, Insight
from services.config import store
from services.config.lifecycle import dry_run
from tests.helpers import prompt_body, put, seed_profiles


def test_judge_family_rule_fails_at_write_time(db, strict_judge_family):
    seed_profiles(db)  # writer/extract fake/*, judge_a fake-judge/*
    with pytest.raises(store.ConfigError, match="different model family"):
        store.propose(db, pack=store.GLOBAL_PACK, kind="model_profile", key="judge_a", body={"model": "fake/other"})
    with pytest.raises(store.ConfigError, match="different model family"):  # the writer side too
        store.propose(db, pack=store.GLOBAL_PACK, kind="model_profile", key="writer", body={"model": "fake-judge/x"})
    store.propose(db, pack=store.GLOBAL_PACK, kind="model_profile", key="judge_a", body={"model": "openai/gpt-5.2"})
    # a pack override that moves extract into the judge's family
    put(db, store.GLOBAL_PACK, "model_profile", "judge_a", {"model": "openai/gpt-5.2"})
    with pytest.raises(store.ConfigError, match="judge_a .* and extract"):
        store.propose(db, pack="ev", kind="pack", key="ev",
                      body={"name": "ev", "model_overrides": {"extract": {"model": "openai/gpt-5-mini"}}})
    store.propose(db, pack="ev", kind="pack", key="ev",
                  body={"name": "ev", "model_overrides": {"extract": {"model": "anthropic/claude-haiku-5-5"}}})
    # agent llm sections: a judge agent on the writer's family, and a writer agent on the judge's family
    with pytest.raises(store.ConfigError, match="judge agent grader"):
        store.propose(db, pack="p", kind="agent", key="grader", body={
            "front": {"id": "grader", "trust_tier": "analyst", "model_role": "judge_a",
                      "llm": {"model": "fake/strong"}}, "text": ""})
    with pytest.raises(store.ConfigError, match="writer agent memo_writer"):
        store.propose(db, pack="p", kind="agent", key="memo_writer", body={
            "front": {"id": "memo_writer", "trust_tier": "writer", "model_role": "writer",
                      "llm": {"model": "openai/gpt-5.2"}}, "text": ""})
    store.propose(db, pack="p", kind="agent", key="memo_writer", body={
        "front": {"id": "memo_writer", "trust_tier": "writer", "model_role": "writer",
                  "llm": {"model": "anthropic/claude-opus-5"}}, "text": ""})


def test_import_rejects_same_family_judge(db, tmp_path, strict_judge_family):
    from services.config.import_export import import_pack

    seed_profiles(db)
    src = tmp_path / "bad"
    (src / "agents").mkdir(parents=True)
    (src / "pack.yaml").write_text("name: bad\n")
    (src / "agents" / "debate_judge.md").write_text(
        "---\nid: debate_judge\ntrust_tier: analyst\nmodel_role: judge_a\nllm: {model: fake/strong}\n---\nJudge.\n")
    with pytest.raises(store.ConfigError, match="same model family|shares a model family"):
        import_pack(db, src)


def test_skill_schema_field_is_validated(db):
    store.propose(db, pack="p", kind="skill", key="s", body={"front": {"id": "s", "version": 1, "schema": "Memo",
                                                                       "requires_tools": []}, "text": "x"})
    with pytest.raises(store.ConfigError, match="schema"):
        store.propose(db, pack="p", kind="skill", key="t", body={"front": {"id": "t", "version": 1, "schema": 3},
                                                                 "text": "x"})


async def test_config_test_rules_before_after_diff(db):
    def table(low_tier: str) -> dict:
        return {"hit": "first", "inputs": ["type", "source_tier"], "outputs": ["tier", "rationale"], "rows": [
            {"id": "m1", "when": {"type": "\"release\""}, "then": {"tier": low_tier, "rationale": "release"}},
            {"id": "m99", "when": {}, "then": {"tier": "low", "rationale": "default"}}]}

    put(db, "p", "rules", "materiality", {"id": "materiality", "table": table("high")})
    from datetime import datetime, timezone

    for i, typ in enumerate(("release", "release", "financing")):
        db.add(Insight(id=f"i{i}", pack="p", story_id=f"s{i}", type=typ, claim="c", tier="high",
                       features={"source_tier": "official"}, status="published",
                       available_at=datetime.now(timezone.utc)))
    db.commit()
    draft = store.propose(db, pack="p", kind="rules", key="materiality",
                          body={"id": "materiality", "description": "v2", "table": table("critical")})
    db.commit()
    res = (await dry_run([draft.id], sample=10))["results"][0]
    assert res["active_version"] == 1 and '"description": "v2"' in res["diff"]
    assert res["sample"] == 3 and res["retiered"] == 2 and res["unchanged"] == 1
    assert {(e["before"], e["after"]) for e in res["examples"]} == {("high", "critical")}
    broken = store.propose(db, pack="p", kind="rules", key="materiality", body={"id": "materiality",
                                                                               "table": {"rows": []}})
    db.commit()
    bad = (await dry_run([broken.id]))["results"][0]
    assert bad["ok"] is False and bad["lint"]


async def test_config_test_source_and_insight_type_before_after(db, monkeypatch):
    from infra.connectors import runtime
    from infra.connectors.base import CheckResult

    async def fake_check(ctype, config, secrets):
        good = config.get("link_pattern") == "/news/[^/]+$"
        return CheckResult(ok=good, message="ok" if good else "index has no links matching link_pattern")

    monkeypatch.setattr(runtime, "check_config", fake_check)
    put(db, "p", "source", "lab_news", {"id": "lab_news", "connector_type": "crawl",
                                        "config": {"index_urls": ["https://lab.example/news"], "link_pattern": "/old/"}})
    d = store.propose(db, pack="p", kind="source", key="lab_news", body={
        "id": "lab_news", "connector_type": "crawl", "config": {"index_urls": ["https://lab.example/news"],
                                                                "link_pattern": "/news/[^/]+$"}})
    schema_v1 = {"type": "object", "properties": {"amount": {"type": "number"}}}
    schema_v2 = {"type": "object", "required": ["counterparty"], "properties": {"counterparty": {"type": "string"}}}
    put(db, "p", "insight_type", "compute_deal", {"front": {"id": "compute_deal", "version": 1, "schema": schema_v1},
                                                  "text": "x"})
    it = store.propose(db, pack="p", kind="insight_type", key="compute_deal", body={
        "front": {"id": "compute_deal", "version": 2, "schema": schema_v2}, "text": "x"})
    db.add(Extraction(id="x1", story_id="s1", item_ids=["i1"], reader="r", insight_type="compute_deal",
                      output={"insight": {"amount": 5}}, status="ok"))
    db.add(Extraction(id="x2", story_id="s2", item_ids=["i2"], reader="r", insight_type="compute_deal",
                      output={"insight": {"counterparty": "IREN"}}, status="ok"))
    db.commit()
    res = {r["kind"]: r for r in (await dry_run([d.id, it.id]))["results"]}
    src = res["source"]
    assert src["before"]["ok"] is False and src["after"]["ok"] is True and src["fixed"] and "link_pattern" in src["diff"]
    ins = res["insight_type"]
    assert ins["sample"] == 2 and ins["pass_before"] == 2 and ins["pass_after"] == 1 and ins["newly_failing"] == ["x1"]
    db.expire_all()
    assert db.get(type(d), d.id).eval_result["dry_run"]["fixed"] is True


async def test_config_test_prompt_replays_sample_before_after(db, fake_llm):
    import uuid

    from db.platform_models import Connection, SourceItem

    seed_profiles(db)
    db.add(Connection(connection_id="c1", connector_type="rss", category="source", name="c", slug="c1", config={},
                      secrets={}))
    db.flush()
    for i in range(3):
        db.add(SourceItem(item_id=str(uuid.uuid4()), connection_id="c1", connector_type="rss", stream="s",
                          external_id=f"e{i}", kind="article", url=f"https://x/{i}", content_hash=f"h{i}",
                          title=f"T{i}", text=f"Lab {i} released a model."))
    put(db, "p", "prompt", "triage", prompt_body("triage", 1, "Old system.", "{{title}}\n{{text}}", role="triage"))
    d = store.propose(db, pack="p", kind="prompt", key="triage",
                      body=prompt_body("triage", 2, "New system.", "{{title}}\n{{text}}", role="triage"))
    db.commit()
    fake_llm.script = lambda req: "keep" if "Old system" in req.messages[0]["content"] or "0" in \
        req.messages[-1]["content"] else "drop"
    res = (await dry_run([d.id], sample=5))["results"][0]
    assert res["sample"] == 3 and res["changed"] == 2 and res["unchanged"] == 1
    assert {e["before"] for e in res["examples"]} == {"keep"}
