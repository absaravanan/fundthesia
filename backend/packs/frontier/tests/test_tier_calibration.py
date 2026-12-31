"""Tier calibration found on the real 90-day backfill (20 Nov): routine safety posts were critical, frontier releases
fell to the default low row (embedding novelty is unknown on a cold start), and the AI-team digest ignored the routing
table. Also the number lint's "x"-multiple and ticker-suffix cases that blocked a real digest."""

from __future__ import annotations

import json
from datetime import timedelta

import settings
from db.insight_models import Insight, WhyFlagged
from db.types import new_id, now
from services.insights import rules as rules_mod
from services.insights.retier import _rated_inputs
from services.verify import numbers

PACK = settings.PACKS_DIR / "frontier"
MATERIALITY = json.loads((PACK / "rules" / "materiality.json").read_text())
ROUTING = json.loads((PACK / "rules" / "routing.json").read_text())


def _tier(**f):
    base = {"type": "release", "source_tier": "official", "exposure": "theme", "novelty": 1.0, "corroboration": 1,
            "person_tier": None, "lab_tier": 1, "rated_materiality": None, "rated_ai_relevance": None}
    return rules_mod.evaluate(MATERIALITY, {**base, **f}, engine="python").first["tier"]


def test_routine_safety_post_is_not_critical():
    assert _tier(type="safety_event", rated_materiality=1) == "medium"
    assert _tier(type="safety_event") == "medium"  # unrated too: no type is critical on its own
    assert _tier(type="safety_event", corroboration=2, rated_materiality=2) == "high"


def test_release_tier_follows_rated_materiality_and_keeps_unrated_behaviour():
    assert _tier(rated_materiality=2) == "high"  # e.g. a frontier model launch
    assert _tier(rated_materiality=1) == "medium"  # a repo or minor feature from a tier-1 lab
    assert _tier() == "high"  # no ratings (cache-only replay): the original m6 row


def test_open_model_tier_follows_ai_relevance():
    assert _tier(type="open_model", rated_ai_relevance=3) == "high"
    assert _tier(type="open_model", rated_ai_relevance=2) == "medium"
    assert _tier(type="open_model", rated_ai_relevance=1, exposure=None) == "low"


def test_rated_novelty_fills_unknown_embedding_novelty():
    ratings = {k: {"score": v} for k, v in (("novelty", 3), ("materiality", 2), ("ai_team_relevance", 1))}
    f = _rated_inputs({"novelty": None, "rating": {"ratings": ratings}})
    assert f["novelty"] == 1.0 and f["novelty_source"] == "rated"
    assert f["rated_materiality"] == 2 and f["rated_ai_relevance"] == 1
    assert _rated_inputs({"novelty": 0.2, "rating": {"ratings": ratings}})["novelty"] == 0.2


def test_open_models_stay_out_of_the_investment_digest():
    decide = lambda **i: rules_mod.evaluate(ROUTING, i, engine="python").first["decision"]  # noqa: E731
    assert decide(audience="investment", type="open_model", tier="medium", exposure="theme") == "suppress"
    assert decide(audience="ai_team", type="open_model", tier="medium", exposure="theme") == "digest"
    assert decide(audience="investment", type="safety_event", tier="medium", exposure="theme") == "digest"


def test_number_lint_multiples_and_ticker_suffixes():
    assert [r.verdict for r in numbers.check_text("3.8x baseline", [{"ratio": 3.8}])] == ["pass"]
    assert numbers.parse("- 9984.T, MU, AVGO") == []
    assert [n.value for n in numbers.parse("fell -5% to $-4m")] == [-5.0, -4_000_000.0]


def test_evidence_pack_honours_routing_per_audience(frontier):
    from services.insights.products.note import evidence_pack

    db = frontier

    def stored(tier, typ, routing):
        ins = Insight(namespace="live:frontier", id=new_id("ins"), story_id=new_id("sto"), pack="frontier", type=typ,
                      claim=f"{typ} {tier}", tier=tier, change_kind="new", status="verified", evidence_ids=[],
                      available_at=now() - timedelta(days=1))
        db.add(ins)
        db.flush()
        db.add(WhyFlagged(insight_id=ins.id, features={}, gates={}, materiality={}, routing=routing,
                          score_version="test"))
        return ins.id

    paper = stored("low", "research", {"ai_team": {"decision": "digest"}, "investment": {"decision": "suppress"}})
    model = stored("medium", "open_model", {"ai_team": {"decision": "digest"}, "investment": {"decision": "suppress"}})
    deal = stored("high", "compute_deal", {"ai_team": {"decision": "suppress"}, "investment": {"decision": "alert"}})
    db.commit()
    window = {"start": now() - timedelta(days=7), "end": now()}
    ai = evidence_pack(db, audience="ai_team", **window)["insight_ids"]
    inv = evidence_pack(db, audience="investment", **window)["insight_ids"]
    assert paper in ai and model in ai  # routed below the lens tier floor
    assert deal in inv and model not in inv and paper not in inv
