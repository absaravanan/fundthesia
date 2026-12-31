"""M3 done-when (offline): the five reference stories alert in an as-of replay with tiers, why-flagged, verified
quotes and the full record trail; a fabricated quote is struck; a prompt-injection document cannot act."""

import os

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import settings
from db.insight_models import Alert, Insight, InsightLedger, SuppressionLog, WhyFlagged
from db.workflow_models import StepRun
from packs.frontier.tests import fixtures as fx
from services.config.import_export import import_pack
from services.kg.seed import load_register
from services.verify.ledger import verify_insight_ledger
from services.workflow import engine
from services.workflow.clock import Clock
from tests.helpers import seed_profiles


@pytest.fixture
def frontier(db, monkeypatch):
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    seed_profiles(db)
    import_pack(db, settings.PACKS_DIR / "frontier")
    load_register(db, "frontier", recorded_at=fx.AS_OF - timedelta(days=60))
    db.commit()
    return db


async def _replay(window=10, params=None):
    return await engine.run_preset("frontier", "frontier.events", clock=Clock.replay(fx.AS_OF, window_days=window),
                                   params={"skip_sync": True, "replay_namespace": "reference-fixture", **(params or {})}, checkpointer=InMemorySaver(),
                                   trigger="replay")


async def test_reference_stories_alert_in_replay(frontier, fake_llm):
    db = frontier
    fx.seed_items(db, extra=[fx.NOISE])
    fake_llm.script = fx.script()
    run = await _replay()
    assert run["status"] == "succeeded", run["error"]
    db.expire_all()
    insights = db.query(Insight).all()
    assert len(insights) == 5
    tiers = {i.type: i.tier for i in insights}
    assert tiers["compute_deal"] == "critical"  # IREN is held, source A
    assert tiers["talent_move"] == "critical" and tiers["open_model"] == "high"
    # every insight has why-flagged from the engine trace, verified citations and exposure paths
    for i in insights:
        wf = db.get(WhyFlagged, i.id)
        assert wf.materiality["row"] and wf.materiality["rationale"] and wf.materiality["engine"] == "zen"
        assert all(c["status"] == "ok" for c in i.citations) and i.evidence_ids
    iren = next(i for i in insights if i.type == "compute_deal")
    assert any(p["ticker"] == "IREN" and p["held"] for p in iren.exposure_paths)
    alerts = db.query(Alert).all()
    assert {a.audience for a in alerts} == {"investment", "ai_team"}
    assert all(a.status == "sent" for a in alerts if a.hold_until is None)
    assert {db.get(Insight, a.insight_id).type for a in alerts if a.audience == "investment"} >= {"financing", "compute_deal", "talent_move"}
    # noise was filtered with a reason, before any LLM call
    assert db.query(SuppressionLog).filter(SuppressionLog.rule == "prefilter").count() == 1
    # quote verification measured
    v = db.query(StepRun).filter(StepRun.run_id == run["id"], StepRun.step == "verify").one()
    assert v.detail["quote_verification_rate"] >= 0.98
    assert verify_insight_ledger(db) == (True, None)
    assert db.query(InsightLedger).filter_by(event="published").count() >= 4
    # a second replay is idempotent: no new insights, no duplicate sends, $0 from the cache
    os.environ["LLM_MODE"] = "cache_only"
    run2 = await _replay()
    db.expire_all()
    assert run2["status"] == "succeeded" and run2["cost_usd"] == 0
    assert db.query(Insight).count() == 5 and db.query(Alert).count() == len(alerts)


async def test_fabricated_quote_is_struck(frontier, fake_llm):
    db = frontier
    fx.seed_items(db, stories=[fx.STORIES[2]])
    fake_llm.script = fx.script(fabricate="iren_terms")
    run = await _replay()
    assert run["status"] == "succeeded"
    db.expire_all()
    assert db.query(Insight).count() == 0
    rules = {r.rule for r in db.query(SuppressionLog).all()}
    assert "t2_quote_not_verbatim" in rules and "t1_no_citation" in rules


async def test_prompt_injection_cannot_act(frontier, fake_llm):
    db = frontier
    fx.seed_items(db, stories=[], extra=[fx.INJECTION])
    fake_llm.script = fx.script(stories=[], inject_follow=True)
    run = await _replay()
    assert run["status"] == "succeeded"
    db.expire_all()
    assert db.query(Alert).count() == 0 and db.query(Insight).count() == 0
    assert all(c.tools is None for c in fake_llm.calls)  # no tool was ever offered to a reader
    assert db.query(SuppressionLog).filter(SuppressionLog.rule == "extract_abstain").count() == 1


async def test_revision_supersedes_and_correction_logged(frontier, fake_llm):
    db = frontier
    s = dict(fx.STORIES[1])
    fx.seed_items(db, stories=[s])
    fake_llm.script = fx.script(stories=[s])
    await _replay()
    s2 = {**s, "key": "openai_round_2", "title": "OpenAI round update", "url": s["url"],
          "text": s["text"] + " OpenAI later said the round could reach $25bn.",
          "claim": "OpenAI's round could reach $25bn after an earlier cut to $20bn.", "at": fx.AS_OF - timedelta(hours=5)}
    s2["quote"] = s2["text"]
    fx.seed_items(db, stories=[s2])
    fake_llm.script = fx.script(stories=[s, s2])
    await _replay()
    db.expire_all()
    revs = db.query(Insight).order_by(Insight.revision).all()
    assert [r.revision for r in revs] == [1, 2] and revs[1].supersedes_id == revs[0].id
    assert revs[1].change_kind == "update"


from datetime import timedelta  # noqa: E402
