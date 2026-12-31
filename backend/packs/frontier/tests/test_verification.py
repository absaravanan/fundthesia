"""M4 done-when: a fabricated quote, a drifted number, an off-map ticker and a post-as_of date are each caught and
visible in the Filtered view with the rule that fired; T3 revises once then drops; T4 blocks a forecast but ships
the event; the ledgers verify end to end."""

from db.insight_models import Alert, Insight, InsightLedger, SuppressionLog
from packs.frontier.tests import fixtures as fx
from packs.frontier.tests.test_pipeline import _replay
from services.verify.ledger import verify_decision_log, verify_insight_ledger

IREN = fx.STORIES[2]


async def _one(db, fake_llm, **script_kw):
    fx.seed_items(db, stories=[IREN])
    fake_llm.script = fx.script(stories=[IREN], **script_kw)
    run = await _replay()
    assert run["status"] == "succeeded", run["error"]
    db.expire_all()
    return {r.rule for r in db.query(SuppressionLog).all()}, db.query(Insight).all()


async def test_drifted_number_redacted(frontier, fake_llm):
    rules, ins = await _one(frontier, fake_llm, claim_override={
        "iren_terms": "IREN's Anthropic contract is about $40m per MW. It is 90% prepaid."})
    assert "t2_number_drift" in rules
    assert ins and "$40m" not in ins[0].claim


async def test_post_as_of_date_caught(frontier, fake_llm):
    rules, ins = await _one(frontier, fake_llm, claim_override={
        "iren_terms": "IREN's Anthropic contract starts on 2026-12-25 and is 90% prepaid."})
    assert "t2_future_date" in rules and "2026-12-25" not in ins[0].claim


async def test_off_map_ticker_caught(frontier, fake_llm):
    rules, ins = await _one(frontier, fake_llm, claim_override={
        "iren_terms": "IREN's Anthropic deal is bad news for TSLA and is 90% prepaid."})
    assert "t2_off_map_ticker" in rules


async def test_t3_issue_revised_once_then_kept(frontier, fake_llm):
    issue = [{"claim_index": 0, "type": "unsupported", "note": "term length not in quotes"}]
    rules, ins = await _one(frontier, fake_llm, judge_issues=issue, revise_ok=True)
    assert ins and ins[0].claim.startswith("Revised:")


async def test_t3_issue_persisting_drops(frontier, fake_llm):
    issue = [{"claim_index": 0, "type": "contradicted", "note": "quotes say otherwise"}]
    rules, ins = await _one(frontier, fake_llm, judge_issues=issue, revise_ok=False)
    assert not ins and "t3_contradicted" in rules


async def test_t4_blocks_forecast_without_panel_but_ships_event(frontier, fake_llm):
    rules, ins = await _one(frontier, fake_llm)
    assert ins[0].forecast is None and ins[0].field_status["forecast"] == "blocked"
    assert "t4_blocked_forecast" in rules
    assert frontier.query(Alert).filter_by(audience="investment").count() == 1  # the event still ships


async def test_ledgers_verify_and_detect_tampering(frontier, fake_llm):
    db = frontier
    await _one(db, fake_llm)
    assert verify_insight_ledger(db) == (True, None) and verify_decision_log(db) == (True, None)
    row = db.query(InsightLedger).order_by(InsightLedger.seq).first()
    row.event = "tampered"
    db.commit()
    ok, bad = verify_insight_ledger(db)
    assert not ok and bad == row.seq
