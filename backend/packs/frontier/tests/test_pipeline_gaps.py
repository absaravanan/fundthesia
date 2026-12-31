"""Plane 5–6 pipeline gaps (offline): one-way risk table, review-band caveat, replay-safe dup guard / caps, material
revisions and retractions, alert_writer with fallback and questions to ask, shadow bull/bear on the NAV trigger,
deep-dive memo HITL, book review, weekly digests (en / de), follow-up resolution, delivery channels, number badges.

Agents are scripted by replacing ``services.agents_v2.runner.run_agent``; the T3 judge goes through the FakeProvider."""

from __future__ import annotations

import json
import re
from datetime import timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import settings
from db.insight_models import Alert, Correction, Debate, FollowUp, Insight, Product, SuppressionLog, WhyFlagged
from db.platform_models import SourceItem
from db.types import new_id
from packs.frontier.tests import fixtures as fx
from packs.frontier.tests.test_pipeline import _replay
from services.workflow import engine
from services.workflow.clock import Clock

IREN = fx.STORIES[2]


def _res(answer: str = "", *, abstained: bool = False, ev_ids: list[str] | None = None) -> dict:
    return {"answer": answer, "abstained": abstained, "stopped": None, "ev_ids": ev_ids or [], "thread_id": "t",
            "run_id": "r", "interrupt": None, "tool_calls": 0}


@pytest.fixture
def agents(monkeypatch):
    """``agents.handlers[agent_id] = fn(message, evidence_pack) -> dict``; unknown agents abstain."""
    from services.agents_v2 import runner
    from services.insights import agent_call

    class A:
        handlers: dict = {}
        calls: list = []

    async def fake(agent_id, message, *, evidence_pack=None, clock=None, parent_run=None, **kw):
        A.calls.append((agent_id, message))
        h = A.handlers.get(agent_id)
        return h(message, list(evidence_pack or [])) if h else _res(abstained=True)

    A.handlers, A.calls = {}, []
    monkeypatch.setattr(runner, "run_agent", fake)
    monkeypatch.setattr(agent_call, "run_agent", None)
    return A


async def _iren(db, fake_llm, **kw):
    fx.seed_items(db, stories=[IREN])
    fake_llm.script = fx.script(stories=[IREN], **kw)
    run = await _replay()
    assert run["status"] == "succeeded", run["error"]
    db.expire_all()
    return run


def _routing():
    return json.loads((settings.PACKS_DIR / "frontier" / "rules" / "routing.json").read_text())


# ---- 1. one-way risk table ------------------------------------------------------------------------------------------

async def test_risk_reviewer_downgrade_logged_and_one_way(frontier, fake_llm, agents):
    agents.handlers["risk_reviewer"] = lambda m, p: _res('{"downgrade_to": "digest", "reasons": ["single source"]}')
    await _iren(frontier, fake_llm)
    db = frontier
    assert db.query(Alert).filter_by(audience="investment").count() == 0
    row = db.query(SuppressionLog).filter_by(rule="risk_downgrade", audience="investment").one()
    assert row.detail["risk_source"] == "code+agent" and row.detail["to"] == "digest"
    ins = db.query(Insight).one()
    assert db.get(WhyFlagged, ins.id).routing["investment"]["risk"]["source"] == "code+agent"


async def test_risk_code_table_and_agent_cannot_raise(frontier, agents):
    from services.insights import risk

    ins = Insight(id="i1", story_id="s", type="release", claim="x", tier="high", features={"contested": True},
                  confidence=0.7, evidence_ids=[], field_status={})
    agents.handlers["risk_reviewer"] = lambda m, p: _res('{"downgrade_to": "alert"}')
    r = await risk.review(ins, ["investment"], use_agent=True)
    assert r.decisions["investment"] == "digest" and r.reasons["investment"] == ["code:contested"]
    agents.handlers["risk_reviewer"] = lambda m, p: _res(abstained=True)
    ok = Insight(id="i2", story_id="s", type="release", claim="x", tier="high", features={}, confidence=0.7,
                 evidence_ids=[], field_status={})
    r2 = await risk.review(ok, ["investment"], use_agent=True)
    assert r2.decisions["investment"] == "alert" and r2.source == "code" and r2.agent_reason == "abstain"


# ---- 2. review-band numbers caveat the claim ------------------------------------------------------------------------

async def test_review_band_number_caveats_claim(frontier, fake_llm, agents):
    await _iren(frontier, fake_llm, claim_override={
        "iren_terms": "IREN's Anthropic contract is about $23m per MW over five years, 90% prepaid."})
    ins = frontier.query(Insight).one()
    assert "$23m" in ins.claim and ins.features["review_numbers"]
    assert ins.field_status["claim"] == "caveated" and ins.status in ("caveated", "published")
    assert any(b["badge"] == "review" for b in ins.field_status["numbers"])


# ---- 3. dup guard and daily cap on as_of (replay-safe) ---------------------------------------------------------------

def test_dup_guard_and_cap_compare_as_of_not_wall_clock(db):
    from services.insights.route import route

    at = fx.AS_OF
    inputs = {"tier": "critical", "type": "financing", "exposure": "holding"}

    def add(iid, story, as_of):
        db.add(Insight(id=iid, story_id=story, type="financing", claim=f"Historical alert {iid}", available_at=as_of))
        db.add(Alert(id=new_id("alr"), insight_id=iid, story_id=story, audience="investment", rule="r1", title="t",
                     body="b", status="sent", as_of=as_of))

    add("old", "s1", at - timedelta(days=3))  # written now (wall clock) for a moment 3 days before the replay clock
    add("future", "s1", at + timedelta(hours=2))  # later than the replay clock: invisible to it
    db.commit()
    d = route(db, routing_rules=_routing(), insight_inputs=inputs, story_id="s1", audiences=["investment"], at=at,
              caps={"investment": 2})[0]
    assert d.decision == "alert" and not d.clamps
    add("recent", "s1", at - timedelta(hours=2))
    add("other", "s2", at - timedelta(hours=1))
    db.commit()
    d = route(db, routing_rules=_routing(), insight_inputs=inputs, story_id="s1", audiences=["investment"], at=at)[0]
    assert d.decision == "digest" and d.clamps[0]["rule"] == "dup_24h"
    d = route(db, routing_rules=_routing(), insight_inputs=inputs, story_id="s3", audiences=["investment"], at=at,
              caps={"investment": 2})[0]
    assert d.decision == "digest" and d.clamps[0]["rule"] == "daily_cap"


async def test_replayed_alert_records_as_of_and_delivery(frontier, fake_llm, agents):
    await _iren(frontier, fake_llm)
    a = frontier.query(Alert).filter_by(audience="investment").one()
    assert a.as_of == fx.AS_OF
    assert a.delivery["inbox"] == "skipped_replay" and a.delivery["email"] == "skipped_replay"


# ---- 4. material revisions, retractions, corrections log -----------------------------------------------------------

def test_material_change_rules(db):
    from services.insights.revise import material_changes
    from services.insights.route import route

    prev = Insight(claim="OpenAI cut its round to $20bn.", tier="high", entities=["lab:openai"])
    assert material_changes(prev, claim="OpenAI trimmed its round to $20bn.", tier="high",
                            entities=["lab:openai"]) == []
    assert material_changes(prev, claim="OpenAI cut its round to $25bn.", tier="critical",
                            entities=["lab:openai", "org:softbank"]) == ["tier:high->critical",
                                                                         "new_entity:org:softbank", "numbers"]
    inputs = {"tier": "critical", "type": "financing", "change_kind": "update", "material_change": []}
    d = route(db, routing_rules=_routing(), insight_inputs=inputs, story_id="s", audiences=["investment"],
              at=fx.AS_OF)[0]
    assert d.decision == "digest" and d.clamps[0]["rule"] == "revision_not_material"
    inputs["material_change"] = ["numbers"]
    assert route(db, routing_rules=_routing(), insight_inputs=inputs, story_id="s", audiences=["investment"],
                 at=fx.AS_OF)[0].decision == "alert"


async def test_retraction_on_deleted_source_logs_citing_products(frontier, fake_llm, agents):
    from services.insights.revise import retract_deleted_sources

    db = frontier
    await _iren(db, fake_llm)
    ins = db.query(Insight).one()
    db.add(Product(id="prd_x", kind="digest", key="investment_weekly", period="2026-11-07", title="t", body="b",
                   insight_ids=[ins.id], status="published"))
    for it in db.query(SourceItem).all():
        it.meta = {**(it.meta or {}), "deleted": True}
    db.commit()
    out = retract_deleted_sources(db, as_of=fx.AS_OF)
    db.commit()
    assert len(out) == 1
    db.expire_all()
    assert db.get(Insight, ins.id).status == "retracted"
    r = db.get(Insight, out[0])
    assert r.change_kind == "retraction" and r.supersedes_id == ins.id
    c = db.query(Correction).one()
    assert c.kind == "retraction" and c.cited_by[0]["product_id"] == "prd_x" and c.detail["trigger"] == "source_deleted"
    assert retract_deleted_sources(db, as_of=fx.AS_OF) == []  # idempotent


# ---- 5 + 6. alert_writer, checks, fallback, questions to ask ------------------------------------------------------

def _writer_ok(m, pack):
    ev = pack[0]
    body = (f"**What happened.** IREN's Anthropic contract is about $22m per MW over five years [{ev}]\n"
            f"**Action.** Review the IREN position; 90% of the value is prepaid [{ev}]")
    return _res(json.dumps({"title": "IREN contract terms", "body": body,
                            "questions": ["Which later filing would contradict the prepaid terms?", "Any other?"]}))


async def test_alert_writer_used_after_checks_with_questions(frontier, fake_llm, agents):
    agents.handlers["alert_writer"] = _writer_ok
    await _iren(frontier, fake_llm)
    a = frontier.query(Alert).filter_by(audience="investment").one()
    assert a.writer == "alert_writer" and a.title == "IREN contract terms"
    assert "[1]" in a.body and "{ev-" in a.body and "not investment advice" in a.body
    ins = frontier.query(Insight).one()
    assert ins.audience_takes["investment"]["questions"] == ["Which later filing would contradict the prepaid terms?"]
    assert a.action["questions"] == ins.audience_takes["investment"]["questions"]


async def test_alert_writer_bad_output_falls_back_to_code(frontier, fake_llm, agents):
    agents.handlers["alert_writer"] = lambda m, p: _res(json.dumps({
        "body": f"IREN's contract is worth $40m per MW [{p[0]}]\nTSLA will benefit too.", "questions": []}))
    await _iren(frontier, fake_llm)
    a = frontier.query(Alert).filter_by(audience="investment").one()
    assert a.writer == "code" and "$40m" not in a.body
    row = frontier.query(SuppressionLog).filter_by(rule="alert_writer_fallback:checks").one()
    assert any(p.startswith("t2_numbers") for p in row.detail["problems"])
    qs = frontier.query(Insight).one().audience_takes["investment"]["questions"]
    assert 1 <= len(qs) <= 2 and "later filing contradicts this" in qs[0]  # derived from the falsifier


# ---- 7. bull/bear in shadow on the NAV trigger ---------------------------------------------------------------------

async def test_debate_runs_in_shadow_on_held_above_5pct_nav(frontier, fake_llm, agents):
    def bull(m, p):
        return _res(f"Prepayment de-risks the contract [{p[0]}].\n{{\"p\": 0.72}}")

    def bear(m, p):
        return _res(f'IREN said "margins will double next year" [{p[0]}]. Customer concentration is high [{p[0]}].')

    agents.handlers.update({
        "bull_analyst": bull, "bear_analyst": bear,
        "debate_judge": lambda m, p: _res('{"lean": "bull", "p": 0.6, "cruxes": ["prepayment received"]}'),
        "risk_reviewer": lambda m, p: _res('{"downgrade_to": "low"}') if "Downgrade only" in m else _res(abstained=True)})
    await _iren(frontier, fake_llm)
    db = frontier
    ins = db.query(Insight).one()
    d = db.query(Debate).one()
    assert d.trigger == "held_above_5pct_nav" and d.shadow and "IREN" in d.rebuttals["held_above_5pct_nav"]
    assert d.bull["p"] == 0.72 and d.bull["p_source"] == "agent"
    assert d.bear["p_source"] == "code" and d.bear["p"] < 0.5  # own estimate, not a hard-coded 0.0
    assert any("margins will double" in s for s in d.struck)  # T2 quote check struck the invented quote
    assert ins.tier == "critical" and d.risk_veto["requested"] == "low"  # shadow: tier unchanged
    assert db.query(FollowUp).filter_by(kind="crux").count() == 1


# ---- 8. deep-dive memo: checks + HITL approve -------------------------------------------------------------------------

MEMO = ("# Question\nIs the IREN contract material? [{e}]\n# Answer\n- Yes: about $22m per MW over five years, 90% "
        "prepaid [{e}]\n# Evidence\n- Contract terms [{e}]\n# Bull vs bear\n- Prepayment de-risks it [{e}]\n"
        "# Falsifiers\n- A later filing contradicts the terms [{e}]\n# What to watch\n- The next IREN filing [{e}]\n")


async def test_memo_checked_draft_then_approved(frontier, fake_llm, agents):
    from services.auth import Principal
    from services.insights.product_steps import ApprovalError, approve_memo

    await _iren(frontier, fake_llm)
    ins = frontier.query(Insight).one()
    e = ins.evidence_ids[0]
    for a in ("exposure_analyst", "thesis_analyst", "frontier_analyst"):
        agents.handlers[a] = lambda m, p: _res(f"Finding [{p[0]}]", ev_ids=p[:1])
    agents.handlers["memo_writer"] = lambda m, p: _res(MEMO.format(e=e))
    from db.base import SessionLocal
    from infra.workspace import workspace_scope
    from services.auth import create_user
    create_user(frontier, user_id="a1", email="memo-owner@example.org", role="analyst", audiences=["investment"])
    frontier.commit()
    with workspace_scope("frontier", "a1"), SessionLocal() as scoped:
        run = await engine.run_preset("frontier", "deep_dive", params={"insight_id": ins.id, "hitl_publish": True},
                                      checkpointer=InMemorySaver(), trigger="test")
        assert run["status"] == "succeeded", run["error"]
        scoped.expire_all()
        p = scoped.query(Product).filter_by(kind="memo").one()
        assert p.status == "draft" and p.lint["ok"] and "[1]" in p.body, (p.status, p.lint)
        with pytest.raises(PermissionError):
            approve_memo(p.id, Principal("v1", "viewer"))
        out = approve_memo(p.id, Principal("a1", "analyst"))
        assert out["status"] == "published" and out["approved_by"] == "a1"
        with pytest.raises(ApprovalError):
            approve_memo(p.id, Principal("a1", "analyst"))
        # a memo missing sections is blocked and cannot be approved
        agents.handlers["memo_writer"] = lambda m, p: _res(f"Just an opinion [{e}].")
        await engine.run_preset("frontier", "deep_dive", params={"insight_id": ins.id, "hitl_publish": True},
                                checkpointer=InMemorySaver(), trigger="test")
        scoped.expire_all()
        bad = scoped.query(Product).filter_by(kind="memo", status="blocked").one()
        assert any("missing section" in x for x in bad.lint["problems"])
        with pytest.raises(ApprovalError):
            approve_memo(bad.id, Principal("a1", "analyst"))


# ---- 9. book review -----------------------------------------------------------------------------------------------

async def test_book_review_moves_by_code_footnotes_and_strip(frontier, fake_llm, agents):
    await _iren(frontier, fake_llm)

    def writer(m, pack):
        return _res(f"# Attribution\n- Book return is flat [{pack[0]}] [ev-deadbeef]\n# Exposure moves\n"
                    f"- No theme moved [{pack[1]}]\n# What drove it\n- IREN contract terms [{pack[2]}]\n")

    agents.handlers["memo_writer"] = writer
    run = await engine.run_preset("frontier", "frontier.weekly_reviews", clock=Clock.replay(fx.AS_OF, window_days=7),
                                  checkpointer=InMemorySaver(), trigger="test")
    assert run["status"] == "succeeded", run["error"]
    frontier.expire_all()
    p = frontier.query(Product).filter_by(kind="book_review").one()
    assert p.writer == "memo_writer" and p.status == "published", p.lint
    assert "ev-deadbeef" in p.verify["stripped"] and "[1]" in p.body
    assert "themes" in p.sections["moves"] and "concentration_hhi" in p.sections["moves"]
    assert p.insight_ids == [frontier.query(Insight).one().id]  # code selection, not an empty-query search


async def test_book_review_code_fallback(frontier, fake_llm, agents):
    await _iren(frontier, fake_llm)
    run = await engine.run_preset("frontier", "frontier.weekly_reviews", clock=Clock.replay(fx.AS_OF, window_days=7),
                                  checkpointer=InMemorySaver(), trigger="test")
    assert run["status"] == "succeeded", run["error"]
    frontier.expire_all()
    p = frontier.query(Product).filter_by(kind="book_review").one()
    assert p.writer == "code" and p.status == "published", p.lint
    assert "# Exposure moves" in p.body and "Concentration (HHI)" in p.body


# ---- 10. weekly digests, German PM note -----------------------------------------------------------------------------

async def test_weekly_digests_offline_en_and_de(frontier, fake_llm, agents):
    from services.insights.digests import build_digest

    db = frontier
    fx.seed_items(db, stories=[IREN, fx.STORIES[3]])
    fake_llm.script = fx.script(stories=[IREN, fx.STORIES[3]])
    await _replay()

    def german(m, pack):
        assert "German" in m
        return _res(f"# Top-Thema\n- IREN: Vertrag zu rund $22m pro MW, 90% vorausbezahlt [{pack[0]}]\n"
                    f"# Was sich bei den Labs geändert hat\n- DeepSeek veröffentlicht ein offenes Modell [{pack[-1]}]\n"
                    "# Ausblick\nNichts Neues.\n"
                    f"# Ideen\n- IREN halten; Falsifikator: eine spätere Meldung widerspricht [{pack[0]}]\n"
                    "# Abdeckungslücken\nKeine.\n# Wo wir falsch lagen\nNoch nichts abgerechnet.\n")

    agents.handlers["note_writer"] = german
    de = await build_digest(audience="investment", as_of=fx.AS_OF, days=7, language="de")
    assert de["status"] == "published" and de["writer"] == "note_writer", de
    p = db.get(Product, de["product_id"])
    assert p.language == "de" and p.key == "investment_weekly_de" and "Anlageberatung" in p.body
    assert re.search(r"\(\d{2}\.\d{2}\.\d{4}\)", p.body)  # German footnote dates
    agents.handlers.pop("note_writer")
    en = await build_digest(audience="investment", as_of=fx.AS_OF, days=7)
    assert en["status"] == "published" and en["writer"] == "code" and en["fallback"] == "abstain", en
    run = await engine.run_preset("frontier", "frontier.weekly_digest_ai", clock=Clock.replay(fx.AS_OF, window_days=7),
                                  checkpointer=InMemorySaver(), trigger="test")
    assert run["status"] == "succeeded", run["error"]
    db.expire_all()
    ai = db.query(Product).filter_by(key="ai_team_weekly").one()
    assert ai.status == "published" and ai.kind == "digest" and "# What shipped" in ai.body, ai.lint


# ---- 11. follow-ups -------------------------------------------------------------------------------------------------

def test_followups_resolve_and_expire(db):
    from services.insights.followups import expire_due_followups, keywords, match

    due = fx.AS_OF + timedelta(days=30)
    db.add(Insight(id="i0", story_id="s0", type="compute_deal", claim="Source event for the watch conditions"))
    db.add_all([
        FollowUp(id="fu_f", insight_id="i0", kind="falsifier", text="A later filing shows prepayment was not received",
                 rule={"entities": ["lab:anthropic"], "keywords": keywords("later filing prepayment not received")},
                 due_at=due),
        FollowUp(id="fu_c", insight_id="i0", kind="catalyst", text="IREN Q3 results",
                 rule={"entities": ["lab:anthropic"], "types": ["compute_deal"]}, due_at=due),
        FollowUp(id="fu_x", insight_id="i0", kind="falsifier", text="unrelated", rule={"entities": ["lab:anthropic"]},
                 due_at=due),
        FollowUp(id="fu_old", insight_id="i0", kind="watch", text="old", rule={"entities": ["lab:none"]},
                 due_at=fx.AS_OF - timedelta(days=1)),
    ])
    db.commit()
    ins = Insight(id="i9", story_id="s", type="compute_deal", entities=["lab:anthropic"], available_at=fx.AS_OF,
                  claim="IREN filing: prepayment from Anthropic was not received on time.")
    out = {m["follow_up"]: m["status"] for m in match(db, ins)}
    db.commit()
    assert out == {"fu_f": "refuted", "fu_c": "confirmed"}  # a falsifier never resolves on entity alone
    assert expire_due_followups(fx.AS_OF, db=db) == 1
    db.commit()
    assert db.get(FollowUp, "fu_old").status == "expired" and db.get(FollowUp, "fu_x").status == "open"


# ---- 12. delivery -------------------------------------------------------------------------------------------------

def test_delivery_channels_and_signed_webhook(monkeypatch):
    from services import delivery

    sent: dict = {}
    for k in ("APPRISE_URLS", "APPRISE_URLS_INVESTMENT", "APPRISE_URLS_INVESTMENT_SLACK", "WEBHOOK_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APPRISE_URLS_INVESTMENT_EMAIL", "mailto://x@example.com")
    monkeypatch.setenv("WEBHOOK_URL_INVESTMENT", "https://hooks.example/x")
    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret")
    monkeypatch.setattr(delivery, "_apprise_notify", lambda urls, t, b: bool(sent.setdefault("apprise", urls)))
    monkeypatch.setattr(delivery, "_http_post",
                        lambda url, body, headers: sent.update(url=url, body=body, headers=headers) or 202)
    out = delivery.fan_out(channels=["inbox", "email", "slack", "webhook"], audience="investment", title="T", body="B",
                           data={"alert_id": "a1"})
    assert out == {"email": "sent", "slack": "not_configured_or_failed", "webhook": "sent"}
    h = sent["headers"]
    assert delivery.verify("s3cret", sent["body"], int(h["X-Frontier-Timestamp"]), h["X-Frontier-Signature"])
    assert not delivery.verify("wrong", sent["body"], int(h["X-Frontier-Timestamp"]), h["X-Frontier-Signature"])
    assert delivery.fan_out(channels=["webhook"], audience="investment", title="T", body="B", replay=True) == \
        {"webhook": "skipped_replay"}


# ---- 13. computed / quoted badges ----------------------------------------------------------------------------------

async def test_number_badges_quoted_and_computed(frontier, fake_llm, agents):
    from services.verify.badges import badges

    await _iren(frontier, fake_llm)
    ins = frontier.query(Insight).one()
    nums = {n["text"]: n for n in ins.citations[0]["numbers"]}
    assert nums["$22m"]["badge"] == "quoted" and nums["$22m"]["ev"] in ins.evidence_ids
    assert {b["badge"] for b in ins.field_status["numbers"]} == {"quoted"}
    out = badges("Weight 9% and $22m and $99m", quotes=[("ev-1", "about $22m per MW")], computed=[{"value": 9, "unit": "PCT"}])
    assert [b["badge"] for b in out] == ["computed", "quoted", "unsupported"]
    # A bare count is not evidence of percentage points, power or currency.
    assert badges("Weight 9%", computed=[9.0])[0]["badge"] == "unsupported"
