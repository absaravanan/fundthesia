"""Rated scoring inputs (``insights.rate`` → code scoring in ``gates_tier``), the second-order implications trigger
after ``route``, and the precision@k validation helper. Offline: the fake provider answers the rating prompt, the
background-task spawner is replaced, and the gold set is synthetic."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
import yaml

import settings
from db.background_models import BackgroundTask
from db.base import SessionLocal
from db.eval_models import GoldLabel
from db.insight_models import Insight
from db.types import new_id, now
from packs.frontier.tests import fixtures as fx
from services.insights import implications
from services.insights import rate as rate_mod
from services.insights import rules as rules_mod
from services.workflow.clock import Clock

PACK = settings.PACKS_DIR / "frontier"
SCORING = json.loads((PACK / "rules" / "scoring.json").read_text())
MATERIALITY = json.loads((PACK / "rules" / "materiality.json").read_text())
CFG = rate_mod.scoring_config(SCORING)


def _ratings(m, n, i, a):
    return {k: {"score": v, "reason": "fixture"} for k, v in zip(rate_mod.RUBRIC, (m, n, i, a))}


def _features(**kw):
    base = {"type": "capability", "source_tier": "press", "exposure": None, "novelty": None, "corroboration": 1,
            "person_tier": None, "lab_tier": None, "verified_citations": 1, "abstained": False, "duplicate": False,
            "in_window": True}
    return {**base, **kw}


# ---- 1. the formula ------------------------------------------------------------------------------------------------

def test_scoring_config_is_the_pack_file_and_weights_are_explicit():
    assert CFG["weights"] == SCORING["table"]["weights"]
    assert abs(sum(CFG["weights"].values()) - 1.0) < 1e-9


def test_score_formula_matches_documented_weights():
    f = _features(source_tier="official", exposure="theme", novelty=0.6, corroboration=2)
    s = rate_mod.score(f, _ratings(3, 2, 1, 0), CFG)
    w = CFG["weights"]
    expected = (w["materiality"] * 1.0 + w["novelty"] * (0.5 * 2 / 3 + 0.5 * 0.6) + w["relevance"] * 0.67
                + w["authority"] * 0.9 + w["corroboration"] * 2 / 3)
    assert s["score"] == pytest.approx(expected, abs=1e-4)
    assert s["inputs"]["relevance"] == pytest.approx(0.67)  # exposure beats a 1/3 investment rating


def test_unknown_inputs_are_left_out_not_zeroed():
    s = rate_mod.score(_features(source_tier=None, corroboration=None), _ratings(3, 3, 3, 3), CFG)
    assert s["score"] == pytest.approx(1.0) and s["inputs"]["authority"] is None


def test_no_ratings_keeps_the_rules_tier():
    for ratings in (None, {}, {"materiality": {"score": 3}}, _ratings(3, 3, 3, 3) | {"novelty": {"score": 7}}):
        assert rate_mod.adjust_tier("medium", _features(), ratings, CFG) == ("medium", None)


def test_promotion_is_one_step_and_capped_at_high():
    strong = _ratings(3, 3, 3, 3)
    f = _features(source_tier="official", corroboration=3)
    assert rate_mod.adjust_tier("medium", f, strong, CFG)[0] == "high"
    assert rate_mod.adjust_tier("low", f, strong, CFG)[0] == "medium"
    tier, trace = rate_mod.adjust_tier("high", f, strong, CFG)
    assert tier == "high" and trace["move"] == "kept"  # critical comes only from the rules table
    # a high score without a material rating does not promote
    assert rate_mod.adjust_tier("medium", f, _ratings(1, 3, 3, 3), CFG)[0] == "medium"


def test_demotion_needs_low_score_and_low_materiality():
    weak = _ratings(0, 0, 0, 0)
    f = _features(source_tier="social", corroboration=1)
    tier, trace = rate_mod.adjust_tier("high", f, weak, CFG)
    assert tier == "medium" and trace["move"] == "lowered" and trace["base_tier"] == "high"
    assert rate_mod.adjust_tier("low", f, weak, CFG)[0] == "low"
    # a held name keeps relevance at 1.0, so the score stays above the demotion bar
    assert rate_mod.adjust_tier("high", _features(source_tier="social", exposure="holding"), weak, CFG)[0] == "high"


# ---- 2. the rate step and gates_tier ---------------------------------------------------------------------------------

_OPEN: list = []


@pytest.fixture
def mk(frontier):
    """Step contexts over the imported pack. Torn down before the DB fixture: a ConfigView keeps its session open,
    and an open transaction would block the DB reset."""
    yield _ctx
    while _OPEN:
        _OPEN.pop().close()


def _ctx(step: str, *, clock=None, params=None):
    from services.config.store import ConfigView
    from services.workflow.step import StepContext, get_step

    db = SessionLocal()
    _OPEN.append(db)
    view = ConfigView(db=db, pack="frontier")
    block = view.body("block", step) if view.has("block", step) else None
    return StepContext(run_id=new_id("run"), workflow="frontier/frontier.events@test", step_id=step.split(".")[-1],
                       clock=clock or Clock.replay(fx.AS_OF, window_days=10), view=view, spec=get_step(step),
                       params=dict(params or {}), block=block)


def _draft(sid="sto_1", claim="IREN's Anthropic contract is about $22m per MW over five years."):
    return {"story_id": sid, "claim": claim, "type": "compute_deal", "entities": ["lab:anthropic"], "themes": [],
            "citations": [{"text": claim, "quote": "about $22m per MW over five years", "status": "ok", "ev": []}]}


def _rating_script(scores=(3, 2, 2, 1)):
    base = fx.script()

    def reply(req):
        system = req.messages[0]["content"]
        system = system if isinstance(system, str) else system[0]["text"]
        if "You rate one verified research insight" in system:
            return {k: {"score": v, "reason": "fixture"} for k, v in zip(rate_mod.RUBRIC, scores)}
        return base(req)
    return reply


def test_rate_block_and_preset_are_wired():
    blocks = yaml.safe_load((PACK / "blocks" / "core_blocks.yaml").read_text())
    rate_block = next(b for b in blocks if b["block"] == "insights.rate")
    assert rate_block["reads_untrusted"] is True and rate_block["impl"]["kind"] == "llm"
    assert rate_block["cache"] == "by_input_hash" and rate_block["budget_usd"] > 0
    from services.workflow.preset import ancestors, from_body
    p = from_body(yaml.safe_load((PACK / "presets" / "frontier_events.yaml").read_text()), pack="frontier")
    assert "rate" in ancestors(p, "features") and "verify" in ancestors(p, "rate")
    assert {"verify", "publish_gate"} <= ancestors(p, "alert")


async def test_rate_step_stores_ratings(mk, fake_llm):
    from services.insights.steps import rate

    fake_llm.script = _rating_script()
    ctx = mk("insights.rate")
    out = await rate(ctx, [_draft()])
    assert out[0]["rating_status"] == "rated"
    assert out[0]["ratings"]["materiality"] == {"score": 3, "reason": "fixture"}
    assert ctx.notes == {"rated": 1, "abstained": 0}
    assert "Recent similar claims" in json.dumps(fake_llm.calls[-1].messages)
    assert all(c.tools is None for c in fake_llm.calls)  # a tool-less reader


async def test_rate_step_abstains_gracefully_when_unscripted(mk, fake_llm):
    from services.insights.steps import rate

    fake_llm.script = fx.script()  # answers like a reader: fails the rating schema
    out = await rate(mk("insights.rate"), [_draft()])
    assert out[0]["ratings"] is None and out[0]["rating_status"].startswith("abstained")
    assert out[0]["claim"] == _draft()["claim"]


async def test_rate_step_off_switch_makes_no_call(mk, fake_llm):
    from services.insights.steps import rate

    fake_llm.script = _rating_script()
    out = await rate(mk("insights.rate", params={"rate": False}), [_draft()])
    assert out[0]["ratings"] is None and not fake_llm.calls


def test_recent_similar_claims_reads_history(frontier, monkeypatch):
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    db = frontier
    written = fx.AS_OF - timedelta(days=3)
    for c in ("IREN signs a compute contract with Anthropic", "OpenAI cuts its funding round",
              "DeepSeek releases a model"):
        ins = db.get(Insight, _insight(db, claim=c, available_at=written))
        # retained history as the database trigger writes it (the test schema has no triggers)
        state = {"workspace_id": ins.workspace_id, "id": ins.id, "story_id": ins.story_id, "type": ins.type,
                 "namespace": ins.namespace, "status": ins.status, "claim": c, "available_at": written.isoformat()}
        ins.history = [{"at": written.isoformat(), "state": state}]
    db.commit()
    rows = rate_mod.recent_similar_claims(db, "IREN compute contract with Anthropic", fx.AS_OF,
                                          namespace="live:frontier", k=2)
    assert len(rows) == 2 and rows[0]["claim"] == "IREN signs a compute contract with Anthropic"
    # read as of the clock: before the claims were written there is no history to compare with
    assert rate_mod.recent_similar_claims(db, "IREN", written - timedelta(days=1), namespace="live:frontier") == []


def test_features_falls_back_to_verified_drafts_when_rate_abstained():
    from services.insights.steps import _drafts_in

    d = _draft()
    assert _drafts_in({"rate": None, "verify": [d]}) == [d]
    assert _drafts_in({"rate": [{**d, "ratings": None}], "verify": [d]})[0]["ratings"] is None
    assert _drafts_in([d]) == [d] and _drafts_in(None) == []


def test_gates_tier_applies_scoring_only_with_ratings(mk):
    from services.insights.steps import gates_tier

    def draft(sid, ratings):
        f = _features(type="capability", source_tier="official", exposure="theme", novelty=0.5, corroboration=3)
        if ratings is not None:
            f["rating"] = {"status": "rated", "ratings": ratings}
        return {**_draft(sid), "features": f}

    ctx = mk("insights.gates_tier")
    out = {d["story_id"]: d for d in gates_tier(ctx, [draft("a", None), draft("b", _ratings(3, 3, 3, 3)),
                                                     draft("c", _ratings(0, 0, 0, 0))])}
    assert out["a"]["tier"] == "high" and "scoring" not in out["a"]["trace"]["materiality"]  # rule m6
    assert out["b"]["tier"] == "high" and out["b"]["features"]["rating"]["move"] == "kept"
    c = out["c"]
    assert c["features"]["rating"]["base_tier"] == "high"
    assert c["tier"] == rate_mod.adjust_tier("high", c["features"], _ratings(0, 0, 0, 0), CFG)[0]
    assert out["b"]["score_version"].endswith(f"-s{rules_mod.rules_hash(SCORING)}")
    assert len(out["b"]["order_key"]) == 3 and len(out["a"]["order_key"]) == 2


# ---- 3. implications trigger ----------------------------------------------------------------------------------------

def _insight(db, *, tier="critical", claim="IREN's Anthropic contract is prepaid.", paths=None, theses=None,
             available_at=None, change_kind="new", status="verified"):
    ins = Insight(namespace="live:frontier", id=new_id("ins"), story_id=new_id("sto"), pack="frontier",
                  type="compute_deal", claim=claim, tier=tier, change_kind=change_kind, status=status,
                  exposure_paths=[{"ticker": "IREN", "held": True, "direction": "supplier"}] if paths is None else paths,
                  thesis_impacts=theses or [], available_at=available_at or fx.AS_OF, evidence_ids=["ev_1"])
    db.add(ins)
    db.flush()
    return ins.id


@pytest.fixture
def spawned(monkeypatch):
    from services.background import runner

    calls = []

    async def fake_spawn(**kw):
        calls.append(kw)
        return f"bg_{len(calls)}"

    monkeypatch.setattr(runner, "spawn", fake_spawn)
    return calls


async def test_implications_enqueue_caps_and_eligibility(frontier, mk, spawned, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "live")
    db = frontier
    ids = [_insight(db) for _ in range(4)]
    ids += [_insight(db, tier="medium"), _insight(db, paths=[]), _insight(db, tier="high", paths=[],
            theses=[{"thesis": "T3", "impact": "supports"}]), _insight(db, change_kind="retraction")]
    db.commit()
    ctx = mk("insights.route", clock=Clock.live())
    rec = await implications.enqueue(ctx, ids)
    assert rec["eligible"] == 5  # 4 critical with a path + 1 high with a thesis impact
    assert len(rec["enqueued"]) == 3 and len(spawned) == 3  # default per-run cap
    assert [s["reason"] for s in rec["skipped"]] == ["run_cap", "run_cap"]
    call = spawned[0]
    assert call["kind"] == "agent" and call["target"] == "exposure_analyst" and call["tier"] == "analyst"
    assert call["idempotency_key"].startswith("implications:") and "Cite a source" in call["args"]["brief"]
    assert call["budget_usd"] <= 2.0


async def test_implications_day_cap_and_dedupe(frontier, mk, spawned, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "live")
    db = frontier
    ids = [_insight(db) for _ in range(3)]
    db.add(BackgroundTask(id="bg_prev", kind="agent", target="exposure_analyst", spawned_by="workflow:x",
                          args={"__request_key__": f"implications:{ids[0]}"}, status="succeeded", created_at=now()))
    db.commit()
    rec = await implications.enqueue(mk("insights.route", clock=Clock.live(),
                                          params={"implications_max_per_day": 2}), ids)
    reasons = {s["insight_id"]: s["reason"] for s in rec["skipped"]}
    assert reasons[ids[0]] == "already_enqueued" and rec["day_used_before"] == 1
    assert len(rec["enqueued"]) == 1 and list(reasons.values()).count("day_cap") == 1


async def test_implications_noop_in_replay_and_cache_only(frontier, mk, spawned, monkeypatch):
    db = frontier
    ids = [_insight(db)]
    db.commit()
    assert (await implications.enqueue(mk("insights.route"), ids))["skipped"] == "replay"
    monkeypatch.setenv("LLM_MODE", "cache_only")
    assert (await implications.enqueue(mk("insights.route", clock=Clock.live()), ids))["skipped"] == "cache_only"
    monkeypatch.setenv("LLM_MODE", "live")
    assert (await implications.enqueue(mk("insights.route", clock=Clock.live(), params={"implications": False}),
                                       ids))["skipped"] == "disabled"
    assert not spawned


# ---- 4. validation helper -------------------------------------------------------------------------------------------

def test_precision_at_k_synthetic():
    rows = [
        {"story_id": "s1", "base_tier": "high", "rated_tier": "medium", "rated": True, "score": 0.2},
        {"story_id": "s2", "base_tier": "medium", "rated_tier": "high", "rated": True, "score": 0.9},
        {"story_id": "s3", "base_tier": "high", "rated_tier": "high", "rated": True, "score": 0.8},
        {"story_id": "s4", "base_tier": "low", "rated_tier": "low", "rated": False},
        {"story_id": "unlabelled", "base_tier": "critical", "rated_tier": "critical"},
    ]
    gold = {"s1": "low", "s2": "high", "s3": "critical", "s4": "irrelevant"}
    r = rate_mod.precision_at_k(rows, gold, ks=(1, 2, 4))
    assert r["labelled"] == 4 and r["rated"] == 3 and r["changed_tiers"] == 2
    assert r["without_ratings"]["p@2"] == 0.5 and r["with_ratings"]["p@2"] == 1.0
    assert r["without_ratings"]["alert_precision"] == 0.5 and r["with_ratings"]["alert_precision"] == 1.0
    assert r["with_ratings"]["p@4"] == r["without_ratings"]["p@4"] == 0.5
    assert rate_mod.precision_at_k([], gold)["with_ratings"]["p@5"] is None


def test_compare_tiers_against_gold_labels(frontier):
    db = frontier

    def stored(features, label):
        iid = _insight(db)
        ins = db.get(Insight, iid)
        ins.features = features
        db.add(GoldLabel(id=new_id("gold"), pack="frontier", story_id=ins.story_id, audience="investment",
                         label=label, rater="user:test", split="validation"))
        return ins.story_id

    rated = {"status": "rated"}
    good = stored(_features(source_tier="official", exposure="theme", novelty=0.5, corroboration=3,
                            rating={**rated, "ratings": _ratings(3, 3, 3, 1)}, type="research"), "high")
    noise = stored(_features(type="capability", source_tier="official", exposure="theme", novelty=0.5,
                             rating={**rated, "ratings": _ratings(0, 0, 0, 0)}, corroboration=1), "low")
    db.commit()
    r = rate_mod.compare_tiers(db, materiality=MATERIALITY, scoring=SCORING, audience="investment", ks=(1,))
    assert r["labelled"] == 2 and r["rated"] == 2
    assert r["without_ratings"]["p@1"] == 0.0  # the rules put the noisy capability item first (m6 → high)
    assert r["with_ratings"]["p@1"] == 1.0 and r["changed_tiers"] >= 1
    assert good != noise
