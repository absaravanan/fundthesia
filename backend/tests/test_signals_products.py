"""Plane-6 signal products (C9, C10, C10b, I2–I8, I10, I14, I15): offline, no LLM, as-of correct."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from db.data_models import Evidence, ExperimentCard, Feature, LabComputeContract, LabKpi, ModelBenchmark, Outbox
from db.insight_models import Extraction, Feedback, FollowUp, Insight, Watchlist
from db.kg_models import Node
from db.platform_models import Connection, SourceItem
from services.features import operators as op
from services.insights.products import cohort, contracts, frontier, hiring, kpis, signals, silence, talent, trends

UTC = timezone.utc
T = datetime(2026, 11, 2, 12, tzinfo=UTC)  # a Monday


# ---- helpers -------------------------------------------------------------------------------------------


def _ins(db, iid, type, at, entities, claim="x", tf=None, status="verified", **kw):
    if tf is not None:
        db.add(Extraction(id=f"ex_{iid}", story_id=f"st_{iid}", reader="test", status="ok",
                          output={"type_fields": tf}, created_at=at))
    # Persist real supporting records: a dangling evidence ID cannot authorize
    # a derived insight or a measurement. Keep the fixture's historical cutoff.
    support = kw.pop("evidence_ids", [f"ev-{iid}"])
    for eid in support:
        if db.get(Evidence, eid) is None:
            db.add(Evidence(id=eid, kind="tool_result", value={"claim": claim, "type_fields": tf or {}},
                            producer="test:signal_fixture", available_at=at, published_at=at, inputs=[]))
    db.flush()
    row = Insight(id=iid, story_id=f"st_{iid}", type=type, claim=claim, entities=entities, available_at=at,
                  status=status, tier=kw.pop("tier", "medium"), evidence_ids=support,
                  **kw)
    db.add(row)
    db.flush()
    return row


_n = {"i": 0}


def _item(db, kind, at, entities, title="t", text=None, **kw):
    if db.get(Connection, "c_sig") is None:
        db.add(Connection(connection_id="c_sig", connector_type="rss", category="source", name="sig", slug="sig",
                          status="healthy", last_success_at=T, consecutive_failures=0))
        db.flush()
    _n["i"] += 1
    it = SourceItem(item_id=f"it_{_n['i']}", connection_id="c_sig", connector_type=kw.pop("connector_type", "rss"),
                    stream="s", external_id=f"x{_n['i']}", kind=kind, title=title, text=text if text is not None else title, published_at=at, first_seen_at=at, fetched_at=at,
                    available_at=at, entities=entities, content_hash=f"h{_n['i']}", **kw)
    db.add(it)
    db.flush()
    return it


def _node(db, id, kind, name, at=T - timedelta(days=400)):
    from services.kg import register

    return register.upsert_node(db, id=id, kind=kind, name=name, recorded_at=at, valid_from=at)


# ---- pure operators ----------------------------------------------------------------------------------


def test_operators():
    assert op.window_trend_z([1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 3, 3, 3, 3]) > 2
    assert op.window_trend_z([1] * 16) < 1 and op.window_trend_z([1, 2]) is None
    ts = [T - timedelta(days=40 - 2 * i) for i in range(10)]  # every 2 days, last 22 days ago
    s = op.gap_silence(ts, T)
    assert s and s["median_gap_days"] == 2 and s["ratio"] > 10
    assert op.gap_silence(ts, ts[-1] + timedelta(days=3)) is None
    assert op.hiring_shift(6, 3)["rising"] and not op.hiring_shift(2, 0)["rising"]
    prev = {"capacity_mw": 500.0, "start_date": date(2027, 1, 1), "status": "new"}
    assert op.contract_change(None, {"capacity_mw": 500.0})[0] == "new"
    assert op.contract_change(prev, {"capacity_mw": 505.0})[0] == "unchanged"  # within 2 %
    assert op.contract_change(prev, {"capacity_mw": 750.0}) == ("changed", {"capacity_mw": {"before": 500.0,
                                                                                             "after": 750.0}})
    assert op.contract_change(prev, {"start_date": date(2027, 6, 1)})[0] == "delayed"
    assert op.contract_change(prev, {}, declared="cancelled")[0] == "cancelled"
    d = op.cohort_diff(["a", "b", "c", "d"], ["a", "d", "e"])
    assert d["absent"] == ["b", "c"] and d["attrition"] == 0.5
    deps = [{"person": "p1", "from": "lab:a", "to": "lab:b", "at": T}, {"person": "p2", "from": "lab:a", "to": "lab:b",
             "at": T + timedelta(days=10)}, {"person": "p3", "from": "lab:a", "to": "x", "at": T}]
    g = op.group_departures(deps, {"p1": {"p2"}, "p2": {"p1"}})
    assert len(g) == 1 and g[0]["people"] == ["p1", "p2"] and g[0]["to"] == {"lab:b": 2}
    q = op.talent_flow_quarterly([("lab:a", "lab:b", T), ("lab:b", "lab:c", datetime(2026, 1, 5, tzinfo=UTC))])
    assert q["2026Q4"]["net"] == {"lab:a": -1, "lab:b": 1} and "2026Q1" in q
    assert op.dominates({"score": 2, "usd_per_mtok": 1}, {"score": 1, "usd_per_mtok": 1})
    assert not op.dominates({"score": 2, "usd_per_mtok": 3}, {"score": 1, "usd_per_mtok": 1})
    assert op.blended_price(3, 15) == 6.0


def test_parse_card_contributors():
    text = ("Model Card: Foo-2\n\nEvaluation results...\n\nCore Contributors\nAlice Smith¹, Bob Jones*, Carol White\n"
            "Dan O'Brien and Eve Martin-Lopez\n\nAcknowledgements: We thank the 12 reviewers.\n\nAppendix A:\n"
            "Frank Ignored\n")
    assert cohort.parse_contributors(text) == ["Alice Smith", "Bob Jones", "Carol White", "Dan O'Brien",
                                               "Eve Martin-Lopez"]
    assert cohort.parse_contributors("Authors: J. Doe, Ann Lee; Benchmarks: 72.1") == ["J. Doe", "Ann Lee"]


def test_event_return_methods():
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(60)]
    stock = [(d, 100 + i) for i, d in enumerate(days)]
    bench = [(d, 100.0) for d in days]
    raw = op.event_return(stock, None, days[40], 5)
    assert raw["method"] == "raw" and raw["ar"] == pytest.approx(144 / 139 - 1, abs=1e-6)
    assert op.event_return(stock, bench, days[58], 5) == {"abstain": "window not visible"}
    assert op.event_return(stock, bench, days[40], 5)["method"] in ("market_model", "market_adjusted")


# ---- C9 trend radar -----------------------------------------------------------------------------------


def test_trend_radar_persists_trend_insight_as_of(db):
    n = 0
    for w in range(12, 0, -3):  # sparse baseline: one item every 3 weeks
        n += 1
        _ins(db, f"b{n}", "research", T - timedelta(weeks=4 + w, days=1), ["lab:a"], themes=["kv_cache"],
             features={"novelty": 0.2})
    for i, lab in enumerate(["lab:a", "lab:b", "lab:c", "lab:a", "lab:b", "lab:c"]):
        _ins(db, f"r{i}", "research", T - timedelta(days=2 + 4 * i), [lab], themes=["kv_cache"],
             features={"novelty": 0.9}, exposure_paths=[{"ticker": "MU", "direction": "supplier"}])
    _ins(db, "future", "research", T + timedelta(days=1), ["lab:d"], themes=["kv_cache"])
    db.commit()
    fired = signals.radar(db, T)
    kv = next(r for r in fired if r["theme"] == "kv_cache")
    assert kv["entities"] == ["lab:a", "lab:b", "lab:c"] and kv["z"] >= 2 and "lab:d" not in kv["entity_counts"]
    assert not any(r["theme"] == "kv_cache" for r in signals.radar(db, T - timedelta(days=21)))
    res = trends.run(db, T)
    trend = next(t for t in (db.get(Insight, i) for i in res["created"]) if t.themes == ["kv_cache"])
    assert trend.type == "trend" and trend.themes == ["kv_cache"] and trend.status == "verified"
    assert trend.available_at == T and trend.evidence_ids[0].startswith("ev-")
    assert trend.features["trend"]["entity_counts"] == {"lab:a": 2, "lab:b": 2, "lab:c": 2}
    assert any(p["ticker"] == "MU" for p in trend.exposure_paths)
    assert trends.run(db, T)["created"] == []  # idempotent per ISO week
    assert not any(r["theme"] == "trend" for r in signals.radar(db, T + timedelta(days=1)))  # no self-reference


# ---- C10 KPIs -----------------------------------------------------------------------------------------


def test_kpis_from_financing_and_daily_series(db):
    _node(db, "lab:a", "lab", "Lab A")
    fin = _ins(db, "fin1", "financing", T - timedelta(days=5), ["lab:a"], tf={
        "metric": "ARR", "value": "$5bn", "amount_usd": 2e9, "valuation_usd": "$60bn"},
        features={"source_tier": "filing"})
    assert signals.update_kpis(db, fin) == 3
    arr = db.execute(select(LabKpi).where(LabKpi.metric == "arr_usd_bn")).scalar_one()
    assert arr.value == 5.0 and arr.basis == "reported" and arr.source_ev.startswith("ev-")
    assert {f.name for f in db.execute(select(Feature).where(Feature.entity == "lab:a")).scalars()} >= \
        {"arr_usd_bn", "funding_usd_bn", "valuation_usd_bn"}
    g = _ins(db, "fin2", "financing", T - timedelta(days=4), ["lab:a"], tf={"metric": "QoQ growth",
                                                                          "value": "about 45%"})
    kpis.from_financing(db, g)
    assert kpis.series(db, "lab:a", T)["qoq_growth_pct"][0]["value"] == 45.0
    for i in range(4):
        _item(db, "job_posted", T - timedelta(days=10 + i), ["lab:a"], title="Engineer")
    _item(db, "job_removed", T - timedelta(days=3), ["lab:a"], title="Engineer")
    _ins(db, "rel1", "release", T - timedelta(days=20), ["lab:a"])
    _ins(db, "rel2", "open_model", T - timedelta(days=120), ["lab:a"])
    db.add(ModelBenchmark(id="mb1", model="a/big", lab="lab:a", benchmark="swe_bench_verified", score=80,
                          usd_per_mtok=6.0, source="t", available_at=T - timedelta(days=9)))
    db.add(ModelBenchmark(id="mb2", model="a/small", lab="lab:a", benchmark="swe_bench_verified", score=60,
                          usd_per_mtok=1.0, source="t", available_at=T - timedelta(days=9)))
    _ins(db, "cd1", "compute_deal", T - timedelta(days=2), ["lab:a"], tf={"counterparty": "IREN",
                                                                         "capacity_mw": 750})
    stats = kpis.run_daily(db, T)
    s = kpis.series(db, "lab:a", T)
    assert s["open_roles"][-1]["value"] == 3 and s["releases_90d"][-1]["value"] == 1
    assert s["usd_per_mtok"][-1]["value"] == 6.0 and s["contracted_compute_gw"][-1]["value"] == 0.75
    assert stats["points"] == 4 and kpis.run_daily(db, T + timedelta(days=1))["points"] == 0  # sparse
    assert kpis.series(db, "lab:a", T - timedelta(days=4, hours=12)).keys() == {"arr_usd_bn", "funding_usd_bn",
                                                                       "valuation_usd_bn"}


# ---- C10b contract ledger ---------------------------------------------------------------------------------


def test_contract_ledger_changes_alerts_and_as_of(db):
    _ins(db, "c1", "compute_deal", T - timedelta(days=30), ["lab:a"], tf={
        "counterparty": "IREN", "capacity_mw": 500, "value_usd": 11e9, "start_date": "2027-01-01", "status": "new"})
    _ins(db, "c2", "compute_deal", T - timedelta(days=5), ["lab:a"], tf={
        "counterparty": "IREN", "capacity_mw": 500, "start_date": "2027-06-01", "status": "delayed"})
    _ins(db, "c3", "compute_deal", T - timedelta(days=4), ["lab:b"], tf={"counterparty": "ORCL", "capacity_mw": "1.2 GW"})
    db.commit()
    live = contracts.ledger(db, as_of=T)  # before the job: derived in memory
    iren = next(c for c in live if c["counterparty"] == "IREN")
    assert iren["status"] == "delayed" and iren["start_date"] == "2027-06-01" and iren["usd_per_mw"] == 22e6
    assert iren["insight_id"] == "c2" and [h["status"] for h in iren["history"]] == ["new", "delayed"]
    assert next(c for c in live if c["counterparty"] == "ORCL")["capacity_mw"] == 1200
    res = contracts.sync(db, T)
    assert [a["status"] for a in res["alerts"]] == ["new", "delayed", "new"]
    assert db.execute(select(LabComputeContract)).scalars().all().__len__() == 3
    assert len(db.execute(select(Outbox).where(Outbox.topic == "signal_alert")).scalars().all()) == 3
    fu = db.execute(select(FollowUp).where(FollowUp.insight_id == "c2")).scalar_one()
    assert fu.kind == "catalyst" and fu.rule["keywords"] == ["IREN"]
    assert contracts.sync(db, T)["alerts"] == []  # idempotent
    assert contracts.ledger(db, as_of=T) == live
    past = contracts.ledger(db, as_of=T - timedelta(days=10), lab_id="lab:a")
    assert len(past) == 1 and past[0]["status"] == "new" and past[0]["start_date"] == "2027-01-01"
    assert {k for k in ("insight_id", "lab", "counterparty", "status", "capacity_mw")} <= set(past[0])
    assert contracts.ledger(db, as_of=T, counterparty="orcl")[0]["lab"] == "lab:b"


# ---- I2 card-cohort attrition -----------------------------------------------------------------------------


def test_card_cohort_attrition_emits_silent_departure(db):
    from services.kg import register

    _node(db, "lab:a", "lab", "Lab A")
    _node(db, "lab:b", "lab", "Lab B")
    for pid, name in (("person:alice", "Alice Smith"), ("person:bob", "Bob Jones")):
        _node(db, pid, "person", name)
        register.record_affiliation(db, person=pid, org="lab:a", valid_from=T - timedelta(days=400),
                                    recorded_at=T - timedelta(days=400))
    c1 = T - timedelta(days=200)
    _item(db, "release", c1, ["lab:a"], title="Foo-1 system card",
          text="Foo-1\n\nContributors\nAlice Smith, Bob Jones, Carol White, Dan Brown\n")
    _item(db, "release", T - timedelta(days=10), ["lab:a"], title="Foo-2 system card",
          text="Foo-2\n\nCore contributors: Alice Smith, Dan Brown, Erin Gray\n")
    register.record_affiliation(db, person="person:bob", org="lab:b", valid_from=T - timedelta(days=60),
                                recorded_at=T - timedelta(days=60))
    pairs = cohort.attrition(db, "lab:a", T)
    assert len(pairs) == 1 and pairs[0]["cohort"] == 4
    absent = {a["name"]: a["second_signal"] for a in pairs[0]["absent"]}
    assert absent == {"Bob Jones": "new affiliation: lab:b", "Carol White": None}
    assert db.get(Node, "person:alice").attrs["card_contributor_of"].__len__() == 2
    ids = cohort.run(db, "lab:a", T)
    ins = db.get(Insight, ids[0])
    assert ins.type == "talent_move" and ins.features["subtype"] == "silent_departure"
    assert ins.status == "caveated" and "person:bob" in ins.entities and ins.features["confirmed"] == 1
    assert cohort.run(db, "lab:a", T) == []
    # as of before the second card there is nothing to diff
    assert cohort.attrition(db, "lab:a", T - timedelta(days=30)) == []
    out = signals.cohort_attrition(db, "lab:a", T)
    assert out["pairs"][0]["attrition"] == 0.5 and out["cards"]


# ---- I3 silence ---------------------------------------------------------------------------------------


def test_silence_entity_baseline_and_events(db):
    for i in range(10):
        _item(db, "tweet", T - timedelta(days=60 - 3 * i), ["person:quiet"])
    for i in range(10):
        _item(db, "tweet", T - timedelta(days=1 + i), ["person:busy"])
    _item(db, "repo", T - timedelta(days=2), ["lab:a"], meta={"archived": True}, std={"full_name": "lab-a/x"},
          std_kind="Repo")
    _item(db, "post", T - timedelta(days=1), ["person:busy"], version=2)
    for i in range(3):
        _item(db, "job_removed", T - timedelta(days=i + 1), ["lab:a"])
    sig = silence.signals(db, T)
    quiet = [s for s in sig if s.get("kind") == "quiet"]
    assert [s["key"] for s in quiet] == ["person:quiet"] and quiet[0]["median_gap_days"] == 3
    kinds = {s["kind"] for s in sig}
    assert {"repo_archived", "post_edited", "roles_removed"} <= kinds
    assert silence.signals(db, T - timedelta(days=30)) == [] or all(s["key"] != "person:quiet" for s in
                                                                     silence.entity_silence(db, T - timedelta(days=30)))
    ids = silence.run(db, T)
    rows = [db.get(Insight, i) for i in ids]
    assert all(r.type == "silence" and r.status == "draft" and r.tier == "low" for r in rows) and len(rows) == 4
    assert silence.run(db, T) == []


# ---- I4 hiring intent --------------------------------------------------------------------------------


def test_hiring_intent_maps_themes_to_tickers(db):
    _item(db, "job_posted", T - timedelta(days=70), ["lab:a"], title="ASIC design engineer")
    for i in range(6):
        _item(db, "job_posted", T - timedelta(days=2 + i), ["lab:a"], title=f"Custom silicon / ASIC verification {i}")
    _item(db, "job_posted", T - timedelta(days=3), ["lab:a"], title="Account executive, enterprise")
    out = hiring.hiring_signals(db, "lab:a", T)
    assert out["postings"] == 7 and out["themes"]["chips"] == 6
    chips = next(r for r in out["intent"] if r["theme"] == "chips")
    assert chips["rising"] and chips["recent"] == 6
    assert {(t["ticker"], t["direction"]) for t in chips["tickers"]} >= {("AVGO", "long"), ("NVDA", "short")}
    assert not next(r for r in out["intent"] if r["theme"] == "enterprise")["rising"]
    ids = hiring.run(db, T, ["lab:a"])
    ins = db.get(Insight, ids[0])
    assert ins.type == "hiring_shift" and "AVGO" in ins.claim and ins.exposure_paths[0]["ticker"] == "AVGO"
    assert not any(r["rising"] for r in hiring.hiring_signals(db, "lab:a", T - timedelta(days=30))["intent"])


def test_hiring_cites_titles_missing_from_short_posting_bodies(db):
    """Job boards often return the title outside the body (e.g. body 'Engineering'): cite it as a field, not a quote."""
    _item(db, "job_posted", T - timedelta(days=70), ["lab:b"], title="ASIC design engineer", text="Hardware")
    for i in range(6):
        _item(db, "job_posted", T - timedelta(days=2 + i), ["lab:b"], title=f"Custom silicon / ASIC verification {i}",
              text="Engineering")
    ids = hiring.run(db, T, ["lab:b"])
    assert ids and db.get(Insight, ids[0]).type == "hiring_shift"


def test_hiring_claim_numbers_are_in_its_evidence(db):
    """The digest lint rejects any number missing from the pack, including the window length in the claim."""
    from services.verify import numbers

    _item(db, "job_posted", T - timedelta(days=70), ["lab:c"], title="ASIC design engineer")
    for i in range(6):
        _item(db, "job_posted", T - timedelta(days=2 + i), ["lab:c"], title=f"Custom silicon / ASIC verification {i}")
    ins = db.get(Insight, hiring.run(db, T, ["lab:c"])[0])
    values = [db.get(Evidence, e).value for e in ins.evidence_ids]
    assert not [r.number.text for r in numbers.check_text(ins.claim, values) if r.verdict == "redact"]


def test_book_review_weights_pass_the_number_check():
    """Weights are stored as fractions and printed as percentages; the lint must accept 0.09 as 9.0 %."""
    from services.insights.product_steps import book_code_body, weight_values
    from services.verify.lint import lint

    moves = {"themes": {"T1": {"before": 0.0, "now": 0.09, "delta": 0.09}}, "positions": {},
             "concentration_hhi": {"before": 0.0, "now": 0.5}}
    attr = {"contributions": {}, "book_return": 0.0, "active_return": None, "limitations": []}
    body = book_code_body(attr, moves, [], {"attr": "ev-a", "moves": "ev-m"})
    res = lint(body, required_sections=["Attribution", "Exposure moves", "What drove it"], pack_ids=["ev-a", "ev-m"],
               pack_values=[attr, moves, *weight_values(moves)])
    assert not [p for p in res.problems if p.startswith("numbers")], res.problems


# ---- I6/I7 frontier ---------------------------------------------------------------------------------------


def test_frontier_snapshot_and_alerts(db, monkeypatch):
    # Ranking requires a genuinely comparable, licensed evaluation cohort.
    comparison = {"benchmark_version": "v1", "evaluation_protocol": "fixture", "context_tokens": 32000,
                  "score_unit": "percent", "price_basis": "USD per million tokens"}
    monkeypatch.setattr(frontier, "stack_profile", lambda: {"primary_benchmark": "swe_bench_verified", "models": [{
        "id": "anthropic/claude-sonnet-5-5", "lab": "lab:anthropic", "usd_in": 3., "usd_out": 15.,
        "scores": {"swe_bench_verified": 77.}, "comparison": comparison, "licence": "proprietary"}]})
    _ins(db, "m1", "release", T - timedelta(days=3), ["lab:x"], tf={
        "model": "x/model-x", "benchmarks": {"SWE_bench_verified": 78.0}, "usd_in": 1.0, "usd_out": 4.0,
        "licence": "MIT", "comparison": comparison})
    _ins(db, "m2", "open_model", T - timedelta(days=2), ["lab:y"], tf={
        "model": "y/weak", "benchmarks": [{"name": "swe_bench_verified", "score": 50}], "usd_per_mtok": 2.0, "licence": "MIT", "comparison": comparison})
    _ins(db, "p1", "pricing", T - timedelta(days=1), ["lab:y"], tf={"product": "y/weak", "new": "$0.5 in / $1.5 out"})
    _item(db, "entity_changed", T - timedelta(days=1), [], title="OpenRouter models: DeepSeek X changed (pricing)",
          text="pricing: {'prompt': '0.000001'} -> {'prompt': '0.000002', 'completion': '0.000008'}",
          meta={"label": "OpenRouter models", "entity_id": "deepseek/x"})
    assert frontier.ingest(db, T) == 4
    or_row = db.execute(select(ModelBenchmark).where(ModelBenchmark.model == "deepseek/x")).scalar_one()
    assert (or_row.usd_in, or_row.usd_out, or_row.lab) == (2.0, 8.0, "lab:deepseek")
    snap = signals.frontier_snapshot(db, T)
    assert snap["benchmark"] == "swe_bench_verified"
    assert "x/model-x" in snap["frontier"] and "anthropic/claude-sonnet-5-5" not in snap["frontier"]
    beat = next(b for b in snap["beats_stack"] if b["model"] == "x/model-x")
    assert beat["dominates"] == ["anthropic/claude-sonnet-5-5"] and beat["within_budget"]
    assert "x/model-x" not in signals.frontier_snapshot(db, T - timedelta(days=5))["frontier"]  # as-of
    res = frontier.run(db, T)
    kinds = {(a["kind"], a["model"]) for a in res["alerts"]}
    assert ("frontier_entered", "x/model-x") in kinds and ("dominates_stack", "x/model-x") in kinds
    assert frontier.run(db, T + timedelta(days=1))["alerts"] == []


# ---- I14 talent flow ---------------------------------------------------------------------------------


def test_talent_flow_quarters_net_and_groups(db):
    from services.kg import register

    for lab in ("lab:a", "lab:b"):
        _node(db, lab, "lab", lab)
    start = T - timedelta(days=400)
    for p in ("person:p1", "person:p2", "person:p3"):
        _node(db, p, "person", p)
        register.record_affiliation(db, person=p, org="lab:a", valid_from=start, recorded_at=start)
    for p, d in (("person:p1", 40), ("person:p2", 30)):
        left = T - timedelta(days=d)
        register.record_affiliation(db, person=p, org="lab:a", valid_from=start, valid_to=left, recorded_at=left)
        register.record_affiliation(db, person=p, org="lab:b", valid_from=left + timedelta(days=5),
                                    recorded_at=left + timedelta(days=5))
    _item(db, "paper", T - timedelta(days=200), ["person:p1", "person:p2", "person:p3"])
    assert signals.talent_matrix(db, T - timedelta(days=90), T) == {"lab:a": {"lab:b": 2}}
    flow = talent.talent_flow(db, T - timedelta(days=90), T)
    assert flow["net"] == {"lab:a": -2, "lab:b": 2} and flow["groups"][0]["people"] == ["person:p1", "person:p2"]
    assert "2026Q3" in flow["quarters"] or "2026Q4" in flow["quarters"]
    assert signals.talent_matrix(db, T - timedelta(days=90), T - timedelta(days=35)) == {"lab:a": {"lab:b": 1}}


# ---- I8 experiment card ------------------------------------------------------------------------------


def test_experiment_card_and_outcome(db):
    ins = _ins(db, "tri", "release", T - timedelta(days=1), ["lab:x"],
               audience_takes={"ai_team": {"adopt": "trial", "how_to_try": "swap the writer profile"}},
               features={"type_fields": {"model": "x/model-x"}})
    db.add(ModelBenchmark(id="mbx", model="x/model-x", benchmark="_price", usd_per_mtok=1.75, source="t",
                          available_at=T - timedelta(days=2)))
    db.flush()
    card = signals.experiment_card(ins, db)
    assert card["eval_to_run"] == "frontier_ai_team_v1" and card["dataset"]
    assert card["success_threshold"] == {"benchmark": "swe_bench_verified", "min_score": 79.0,
                                         "max_usd_per_mtok": 6.0, "incumbent": "anthropic/claude-sonnet-5-5"}
    assert card["expected_cost_usd"] == pytest.approx(25 * 1.75)
    assert signals.experiment_card(_ins(db, "noadopt", "release", T, ["lab:x"])) is None
    row = signals.open_card(db, ins)
    assert signals.open_card(db, ins).id == row.id
    done = signals.log_outcome(db, row.id, score=80.5, usd_per_mtok=1.75, at=T + timedelta(days=3))
    assert done.status == "passed" and done.outcome["met_score"]
    assert db.execute(select(Feedback).where(Feedback.insight_id == "tri")).scalar_one().vote == 1
    assert db.execute(select(ExperimentCard)).scalar_one().decided_at == T + timedelta(days=3)


# ---- I10 catch-up + I15 watchlists ------------------------------------------------------------------


def test_catch_up_cursor_and_watchlist_tiebreak(db):
    _ins(db, "old", "release", T - timedelta(days=10), ["lab:a"], tier="high")
    _ins(db, "n1", "financing", T - timedelta(days=2), ["lab:a"], tier="high", claim="plain")
    _ins(db, "n2", "financing", T - timedelta(days=1), ["lab:b"], tier="high", claim="watched",
         exposure_paths=[{"ticker": "IREN", "direction": "supplier"}],
         thesis_impacts=[{"thesis": "thesis:T3", "impact": "supports"}])
    _ins(db, "n3", "release", T - timedelta(days=1), ["lab:c"], tier="critical", claim="top")
    wl = Watchlist(id="wl1", user_id="u1", name="mine", entities=["thesis:T3"], tickers=["iren"], muted_types=[])
    db.add(wl)
    db.flush()
    assert signals.watch_hits(wl, db.get(Insight, "n2")) == 2 and signals.watch_hits(wl, db.get(Insight, "n1")) == 0
    assert signals.watch_hits({"theses": ["T3"]}, db.get(Insight, "n2")) == 1
    assert signals.watch_hits(None, db.get(Insight, "n2")) == 0
    signals.mark_read(db, "u1", T - timedelta(days=5))
    assert signals.mark_read(db, "u1", T - timedelta(days=20)) == T - timedelta(days=5)  # never backwards
    cu = signals.catch_up(db, "u1", as_of=T)
    assert cu["cursor"] == (T - timedelta(days=5)).isoformat() and cu["since"] == cu["cursor"]
    assert [t["id"] for t in cu["top"]] == ["n3", "n2", "n1"] and "old" not in str(cu["top"])
    assert cu["summary"].startswith("In the 5 day(s)")
    assert signals.catch_up(db, "u1", since=T - timedelta(days=30), as_of=T)["counts"]["high"] == 3
    assert signals.catch_up(db, "nobody", as_of=T - timedelta(days=3))["top"] == []
    with pytest.raises(ValueError):
        signals.catch_up(db, "u1")


# ---- I5 analogues -------------------------------------------------------------------------------------


def test_analogues_with_abnormal_returns(db, monkeypatch):
    from services.features import prices

    monkeypatch.setenv("EMBED_BACKEND", "hash")
    d0 = date(2026, 6, 1)
    days = [d0 + timedelta(days=i) for i in range(140) if (d0 + timedelta(days=i)).weekday() < 5]
    for i, d in enumerate(days):
        bump = 1.10 if i >= 60 else 1.0
        prices.upsert_bar(db, {"ticker": "IREN", "date": d.isoformat(), "close": (10 + 0.01 * (i % 7)) * bump},
                          source="test")
        prices.upsert_bar(db, {"ticker": "SPY", "date": d.isoformat(), "close": 500 + 0.5 * (i % 5)}, source="test")
    ev_at = datetime.combine(days[59], datetime.min.time(), tzinfo=UTC) + timedelta(hours=22)
    _ins(db, "past", "compute_deal", ev_at, ["lab:a"], claim="Lab A signs compute deal with IREN",
         exposure_paths=[{"ticker": "IREN", "direction": "supplier"}, {"ticker": "NOPRICE", "direction": "long"}])
    _ins(db, "other", "financing", ev_at, ["lab:b"], claim="Lab B raises money")
    now_ins = _ins(db, "now", "compute_deal", datetime.combine(days[95], datetime.min.time(), tzinfo=UTC),
                   ["lab:a"], claim="Lab A signs another compute deal with IREN")
    out = signals.analogues(db, now_ins)
    assert [a["insight_id"] for a in out] == ["past", "other"]
    r = out[0]["returns"]
    assert r[0]["ticker"] == "IREN" and r[0]["ar_5d"] > 0.05 and r[0]["ar_20d"] is not None
    assert r[1]["abstain"] == "no stored prices" and out[0]["returns_available"]
    early = signals.analogues(db, now_ins, as_of=ev_at + timedelta(days=8))  # 20d window not yet visible
    assert early[0]["returns"][0]["ar_20d"] is None
