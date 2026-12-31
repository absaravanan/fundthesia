"""LLM adjudicator for the ER review queue: scripted models only (no network, no cost)."""

from __future__ import annotations

import json

from services.kg import adjudicate as ad
from services.kg import register, resolve
from services.kg.adjudicate import ERAdjudication


def _verdict(verdict: str, confidence: float) -> dict:
    return {"verdict": verdict, "confidence": confidence, "reasons": ["scripted"], "decisive_evidence": []}


def _pair_ids(req) -> tuple[str, str]:
    text = req.messages[-1]["content"]
    body = text.split("Pair to adjudicate:", 1)[1].split("Reply with JSON only", 1)[0]
    pair = json.loads(body)
    return pair["a"]["id"], pair["b"]["id"]


# ---------------------------------------------------------------------------
# Pure logic: guardrails and the fixture measurement
# ---------------------------------------------------------------------------


def _script(table: dict[tuple[str, str], tuple[str, float]], second: dict | None = None, calls: list | None = None):
    async def classify(pair, profile):
        key = (pair["a"]["id"], pair["b"]["id"])
        if calls is not None:
            calls.append((key, profile))
        src = table if profile == ad.PROFILE else (second or {})
        v, c = src.get(key, ("unsure", 0.3))
        return ERAdjudication(**_verdict(v, c)), ("fake/cheap" if profile == ad.PROFILE else "fake-judge/a"), None

    return classify


def _ev(id_, name, **identities):
    return {"id": id_, "name": name, "identities": [{"platform": p, "handle": h} for p, h in identities.items()],
            "affiliations": [], "coauthors": [], "co_mentioned": []}


async def test_conflicting_strong_anchor_never_reaches_the_model():
    calls: list = []
    d = await ad.adjudicate_pair(_ev("a", "Ann Lee", orcid="0000-1"), _ev("b", "Ann Lee", orcid="0000-2"),
                                 classify=_script({("a", "b"): ("same", 0.99)}, calls=calls))
    assert d.verdict == "skipped" and d.applied is None and "orcid" in d.note and calls == []
    # same ORCID is no conflict
    d = await ad.adjudicate_pair(_ev("a", "Ann Example", orcid="0000-1"), _ev("b", "Ann Example", orcid="0000-1"),
                                 classify=_script({("a", "b"): ("same", 0.99)}))
    assert d.applied == "same"


async def test_thresholds_and_ambiguous_surname_needs_cross_family_second_opinion():
    a, b = _ev("a", "Jane Example"), _ev("b", "Jane Example")
    low = await ad.adjudicate_pair(a, b, classify=_script({("a", "b"): ("same", 0.6)}))
    assert low.applied is None and "threshold" in low.note
    diff = await ad.adjudicate_pair(a, b, classify=_script({("a", "b"): ("different", 0.9)}))
    assert diff.applied == "not_same"
    wa, wb = _ev("a", "Wei Zhang"), _ev("b", "Wei Zhang")
    one = {("a", "b"): ("same", 0.95)}
    no_judge = await ad.adjudicate_pair(wa, wb, classify=_script(one), second_profiles=lambda m: [])
    assert no_judge.applied is None and "second-opinion" in no_judge.note
    disagree = await ad.adjudicate_pair(wa, wb, classify=_script(one, {("a", "b"): ("different", 0.9)}),
                                        second_profiles=lambda m: ["judge_a"])
    assert disagree.applied is None and disagree.second_opinion["verdict"] == "different"
    agree = await ad.adjudicate_pair(wa, wb, classify=_script(one, one), second_profiles=lambda m: ["judge_a"])
    assert agree.applied == "same" and agree.second_opinion["model"] == "fake-judge/a"


async def test_fixture_f1_before_after_with_scripted_adjudicator():
    # An adjudicator that is right on every queued fixture pair keeps precision and recall at 1.0.
    right = _script({("p5", "p6"): ("different", 0.9), ("p5", "p7"): ("different", 0.9),
                     ("p6", "p7"): ("different", 0.9), ("p10", "p9"): ("different", 0.95)})
    out = await ad.evaluate_fixture(classify=right, second_profiles=lambda m: ["judge_a"])
    assert out["before"]["f1"] == 1.0 and out["after"] == out["before"] and out["queued"] == 4
    # A gullible model that says "same" to every common-name pair is stopped by the second opinion ...
    gullible = {k: ("same", 0.97) for k in [("p5", "p6"), ("p5", "p7"), ("p6", "p7"), ("p10", "p9")]}
    out = await ad.evaluate_fixture(classify=_script(gullible, {}), second_profiles=lambda m: ["judge_a"])
    assert out["after"]["precision"] == 1.0
    # ... and when both models are fooled the measurement shows the precision loss.
    out = await ad.evaluate_fixture(classify=_script(gullible, gullible), second_profiles=lambda m: ["judge_a"])
    assert out["after"]["fp"] == 4 and out["after"]["precision"] < out["before"]["precision"]


# ---------------------------------------------------------------------------
# Queue, through the LLM gateway with the fake provider
# ---------------------------------------------------------------------------


def _queue(db, a: str, b: str, p: float = 0.7) -> None:
    resolve.queue_pair(db, resolve.Proposal(a=a, b=b, weight=1.0, probability=p,
                                            evidence=[{"comparison": "last_name", "level": "last_exact"}]))


def _setup(db):
    from db.kg_models import ResolutionQueueItem

    register.upsert_node(db, id="org:acme", kind="org", name="Acme Research", status="watch")
    people = {"p:1": "Jane Example", "p:2": "Jane Example", "p:3": "Wei Wang", "p:4": "Wei Wang",
              "p:5": "Ann Sample", "p:6": "Ann Sample", "p:7": "Bo Tester", "p:8": "Bo Tester",
              "p:9": "Cy Person", "p:10": "Cy Person"}
    for pid, name in people.items():
        register.upsert_node(db, id=pid, kind="person", name=name, status="watch")
    register.record_affiliation(db, person="p:1", org="org:acme", role="Research scientist")
    register.link_identity(db, node="p:1", platform="x", handle="janex")
    register.link_identity(db, node="p:5", platform="orcid", handle="0000-0001")
    register.link_identity(db, node="p:6", platform="orcid", handle="0000-0002")
    for a, b in [("p:1", "p:2"), ("p:3", "p:4"), ("p:5", "p:6"), ("p:7", "p:8"), ("p:10", "p:9")]:
        _queue(db, a, b)
    db.commit()
    return {(q.a, q.b): q.id for q in db.query(ResolutionQueueItem).all()}


async def test_adjudicate_queue_applies_confident_verdicts_and_notes_the_rest(db, fake_llm):
    from db.kg_models import Node, ResolutionJudgement, ResolutionQueueItem
    from tests.helpers import seed_profiles

    seed_profiles(db)
    ids = _setup(db)
    replies = {("p:1", "p:2"): _verdict("same", 0.93), ("p:3", "p:4"): _verdict("same", 0.95),
               ("p:7", "p:8"): _verdict("different", 0.9), ("p:10", "p:9"): _verdict("unsure", 0.5)}
    second = {("p:3", "p:4"): _verdict("different", 0.8)}
    seen: list = []

    def script(req):
        key = _pair_ids(req)
        seen.append((key, req.model))
        return (second if req.model.startswith("fake-judge") else replies)[key]

    fake_llm.script = script
    stats = await ad.adjudicate_queue(db, limit=10)
    db.commit()
    assert stats["considered"] == 5 and stats["same"] == 1 and stats["not_same"] == 1 and stats["merged"] == 1
    assert stats["conflict"] == 1 and stats["left_open"] == 3
    # evidence reached the model: affiliation, identity
    first = next(r for r in fake_llm.calls if '"id": "p:1"' in r.messages[-1]["content"])
    assert "Acme Research" in first.messages[-1]["content"] and "janex" in first.messages[-1]["content"]
    assert first.model == "fake/cheap"  # triage-class profile
    # ORCID conflict never sent; ambiguous Wei Wang went to the cross-family judge, which disagreed
    assert all(k != ("p:5", "p:6") for k, _ in seen)
    assert (("p:3", "p:4"), "fake-judge/a") in seen
    assert db.get(Node, "p:2").redirect_to == "p:1" or db.get(Node, "p:1").redirect_to == "p:2"
    j = db.query(ResolutionJudgement).filter_by(a="p:7", b="p:8").one()
    assert j.verdict == "not_same" and j.by == ad.ACTOR
    q = {k: db.get(ResolutionQueueItem, v) for k, v in ids.items()}
    assert q[("p:1", "p:2")].status == "judged" and q[("p:7", "p:8")].status == "judged"
    for k in [("p:3", "p:4"), ("p:5", "p:6"), ("p:10", "p:9")]:
        assert q[k].status == "open"
        note = [e[ad.NOTE_KEY] for e in q[k].evidence if ad.NOTE_KEY in e]
        assert len(note) == 1 and note[0]["by"] == ad.ACTOR
    assert "strong_anchor_conflict" in [e for e in q[("p:5", "p:6")].evidence if ad.NOTE_KEY in e][0][
        ad.NOTE_KEY]["note"]
    # a pair is adjudicated once
    n = len(fake_llm.calls)
    again = await ad.adjudicate_queue(db, limit=10)
    assert again["considered"] == 0 and len(fake_llm.calls) == n


async def test_adjudicate_queue_caps_pairs_and_is_noop_without_live_llm(db, fake_llm, monkeypatch):
    from tests.helpers import seed_profiles

    seed_profiles(db)
    _setup(db)
    fake_llm.script = lambda req: _verdict("unsure", 0.4)
    stats = await ad.adjudicate_queue(db, limit=2)
    assert stats["considered"] == 2
    monkeypatch.setenv("LLM_MODE", "cache_only")
    n = len(fake_llm.calls)
    assert (await ad.adjudicate_queue(db, limit=10))["skipped"] == "llm_mode=cache_only"
    assert len(fake_llm.calls) == n


def test_prompt_file_parses_and_is_date_free(db):
    p = ad.load_prompt()
    assert p.id == "er_adjudicate" and p.role == "triage" and p.variables() == {"pair"}
