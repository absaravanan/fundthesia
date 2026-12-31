"""The agentic analysis stage: which companies get a dossier, and the code gate on what the agent proposes."""

from datetime import datetime, timezone
from types import SimpleNamespace

from services.insights.analyst import check, pick_entities

NOW = datetime(2026, 11, 20, tzinfo=timezone.utc)


def finding(fid, entities, tier="medium"):
    return SimpleNamespace(id=fid, entities=entities, tier=tier, type="release", claim="c", available_at=NOW,
                           exposure_paths=[], evidence_ids=[])


def test_picks_entities_with_two_findings_ranked_by_tier():
    rows = [finding("a", ["lab:x"], "low"), finding("b", ["lab:x"], "low"), finding("c", ["lab:y"], "critical"),
            finding("d", ["lab:y"], "high"), finding("e", ["lab:z"], "critical")]
    assert [e for e, _ in pick_entities(rows, triggers=None, limit=5)] == ["lab:y", "lab:x"]
    # A live run only analyses companies its new findings touch.
    assert [e for e, _ in pick_entities(rows, triggers={"a"}, limit=5)] == ["lab:x"]


GATE = dict(dossier_ids={"f1", "f2"}, pack_ev={"f1": {"ev-11111111"}, "f2": {"ev-22222222"}},
            seen_ev={"ev-11111111", "ev-22222222", "ev-33333333"}, allowed={"NVDA", "AMZN"},
            held={"AMZN": {"weight": 0.09}})
CLAIM = "Two releases in a fortnight show the lab moving its inference onto Trainium capacity at scale."


def test_gate_accepts_a_cross_finding_insight_and_caps_tier():
    fields, why = check({"claim": CLAIM, "based_on": ["f1", "f2", "made-up"], "evidence": ["ev-11111111", "ev-22222222"],
                         "tickers": [{"ticker": "amzn", "direction": "up", "mechanism": "Trainium demand"},
                                     {"ticker": "TSLA", "direction": "down"}],
                         "priority": "high", "confidence": 1.4}, **GATE)
    assert why == "" and fields["based_on"] == ["f1", "f2"] and fields["confidence"] == 1.0
    assert fields["tickers"] == [{"ticker": "AMZN", "direction": "long", "note": "Trainium demand", "edge_type": "analyst",
                                  "path": "analyst: AMZN", "held": True, "fund_weight": 0.09}]
    assert fields["dropped_tickers"] == ["TSLA"] and fields["tier"] == "high"
    # High needs a held ticker with a direction; otherwise it is capped at medium.
    fields, _ = check({"claim": CLAIM, "based_on": ["f1", "f2"], "evidence": ["ev-11111111", "ev-22222222"],
                       "tickers": [{"ticker": "NVDA", "direction": "up"}], "priority": "critical"}, **GATE)
    assert fields["tier"] == "low"
    fields, _ = check({"claim": CLAIM, "based_on": ["f1", "f2"], "evidence": ["ev-11111111", "ev-22222222"],
                       "tickers": [{"ticker": "NVDA", "direction": "up"}], "priority": "high"}, **GATE)
    assert fields["tier"] == "medium"


def test_gate_rejects_unseen_citations_and_restatements():
    base = {"claim": CLAIM, "based_on": ["f1"], "priority": "medium"}
    assert check({**base, "evidence": ["ev-11111111", "ev-99999999"]}, **GATE) == (None, "fewer_than_two_seen_citations")
    assert check({**base, "evidence": ["ev-11111111", "ev-11111111"]}, **GATE) == (None, "fewer_than_two_seen_citations")
    assert check({**base, "based_on": ["nope"], "evidence": ["ev-11111111", "ev-33333333"]}, **GATE) == (
        None, "no_dossier_finding")
    assert check({**base, "claim": "short", "evidence": ["ev-11111111", "ev-33333333"]}, **GATE) == (None, "claim_too_short")
    # One finding plus new tool evidence is a synthesis; one finding re-cited alone is a restatement.
    gate = {**GATE, "pack_ev": {"f1": {"ev-11111111", "ev-22222222"}, "f2": set()}}
    assert check({**base, "evidence": ["ev-11111111", "ev-22222222"]}, **gate) == (None, "restates_one_finding")
    assert check({**base, "evidence": ["ev-11111111", "ev-33333333"]}, **gate)[1] == ""



def test_checklist_opens_set_aside_stories_and_checks_held_tickers_first():
    from services.insights.analyst import checklist

    d = {"entity": "lab:x", "window": {"from": "2026-08-22", "to": "2026-11-20"},
         "findings": [{"tickers": ["NVDA", "AMZN"]}],
         "set_aside_stories": [{"story_id": "st_r", "date": "2026-11-01", "title": "routine", "filter_label": "routine"},
                               {"story_id": "st_n", "date": "2026-11-02", "title": "notable", "filter_label": "notable"}]}
    steps = checklist(d, {"AMZN"})
    assert steps[0].startswith('kg_exposure_path(from_entity="lab:x")')
    assert steps[1].startswith('insight_story(story_id="st_n")') and steps[2].startswith('insight_story(story_id="st_r")')
    assert 'data_market_snapshot(tickers=["AMZN", "NVDA"])' in steps[3]
