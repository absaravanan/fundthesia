"""M8 (plane 7 learning/eval), M9 (ops/compliance/packaging) gap tests — all offline (no network, no real LLM)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import settings
from db.insight_models import DecisionLog, Insight
from tests.helpers import seed_profiles

UTC = timezone.utc
NOW = datetime(2026, 11, 14, 12, tzinfo=UTC)


def _insight(db, iid, *, tier="high", type_="compute_deal", ticker="IREN", at=None, status="published", story=None):
    db.add(Insight(id=iid, story_id=story or f"sto_{iid}", type=type_, claim=f"claim {iid} IREN deal", tier=tier,
                   status=status, features={"type": type_, "source_tier": "official", "exposure": "holding",
                                            "novelty": 0.8, "corroboration": 1, "lab_tier": 1, "person_tier": 9},
                   exposure_paths=[{"ticker": ticker, "held": True}], entities=["lab:anthropic"],
                   forecast={"ticker": ticker, "direction": "up", "horizon_days": 5, "p": 0.6},
                   available_at=at or NOW - timedelta(days=10)))


_seq = {"n": 0}


def _decision(db, iid, *, hit, p=0.6, source="single", direction="up", bucket=None, settled=NOW, type_="compute_deal"):
    _seq["n"] += 1
    b = bucket or ("up" if hit else "down")
    db.add(DecisionLog(seq=_seq["n"], id=f"d{_seq['n']}", insight_id=iid, source=source, insight_type=type_,
                       ticker="IREN", direction=direction, p=p, horizon_days=5, t0=settled - timedelta(days=7),
                       row_hash=f"h{_seq['n']}", settled_at=settled,
                       outcome={"S_h": 0.8 if b == "up" else -0.8 if b == "down" else 0.1, "bucket": b, "hit": hit,
                                "horizon": 5}))


# ---- M8: PM cost, reweight trials, decay watch, settlement job ------------------------------------------------------

def test_pm_cost_charges_misses_and_false_alarms():
    from services.evals.scorecard import PM_COST, pm_cost, pm_cost_kind

    assert pm_cost_kind("up", {"hit": True, "bucket": "up"}) is None
    assert pm_cost_kind("up", {"hit": False, "bucket": "flat"}) == "false_alarm"
    assert pm_cost_kind("up", {"hit": False, "bucket": "strong_down"}) == "miss"
    assert pm_cost_kind("flat", {"hit": False, "bucket": "up"}) == "miss"
    c = pm_cost([("up", {"hit": False, "bucket": "down"}), ("down", {"hit": False, "bucket": "flat"})])
    assert c == {"total": PM_COST["miss"] + PM_COST["false_alarm"], "false_alarm": 1, "miss": 1}


def test_reweight_is_proposed_as_an_open_trial_once(db):
    from db.eval_models import Scorecard, Trial
    from services.evals import scorecard

    _insight(db, "i1")
    for k in range(24):
        _decision(db, "i1", hit=k % 4 != 0, p=0.7)
    db.flush()
    out = scorecard.build(db, period="2026-11")
    typ = next(s for s in out if s["dimension"] == "type")
    assert typ["proposed_weight"] != 1.0 and typ["trial_id"]
    t = db.get(Trial, typ["trial_id"])
    assert t.decision == "open" and t.config["kind"] == "reweight" and t.author == "scorecard"
    assert db.query(Scorecard).filter_by(dimension="type").one().weight == 1.0  # never applied silently
    n = db.query(Trial).count()
    scorecard.build(db, period="2026-11")
    assert db.query(Trial).count() == n  # idempotent


def test_decay_watch_alerts_ops_and_proposes_a_trial(db):
    from db.eval_models import Trial
    from db.platform_models import Notification
    from services.evals import decay

    _insight(db, "i1")
    for k in range(10):
        _decision(db, "i1", hit=True, settled=NOW - timedelta(days=60 + k))
        _decision(db, "i1", hit=k < 2, settled=NOW - timedelta(days=1 + k))
    db.flush()
    found = decay.check(db, NOW)
    assert found and found[0]["insight_type"] == "compute_deal" and "hit rate" in found[0]["reasons"][0]
    assert db.get(Trial, found[0]["trial_id"]).author == "decay_watch"
    assert db.query(Notification).filter(Notification.audience == "ops").count() == 1


def test_daily_settlement_job_runs_and_is_registered(db):
    from infra.jobs.app import app
    from services.evals import settle
    from services.ops import jobs  # noqa: F401

    out = settle.daily(NOW)
    assert out["settlement"] == {"settled": 0, "pending": 0} and out["decay"] == []
    names = set(app.tasks)
    assert {"evals.settlement", "ops.retention", "ops.canary_check"} <= names


def test_decide_non_inferior_mode(db):
    from services.evals import trials

    t = trials.open_trial(db, hypothesis="h", config={"x": 1}, author="t")
    assert trials.decide(db, t, metric="m", champion=[1.0] * 5, challenger=[1.0] * 5, mode="non_inferior",
                         margin=0.02).decision == "promoted"
    assert trials.decide(db, t, metric="m", champion=[1.0] * 5, challenger=[0.0] * 5, mode="non_inferior",
                         margin=0.02).decision == "rejected"
    assert trials.decide(db, t, metric="m", champion=[0.5] * 5, challenger=[0.5] * 5).decision == "inconclusive"


# ---- M8: CI promotion gate ---------------------------------------------------------------------------------------

WORSE_PROMPT = """---
id: news_reader
version: 99
role: extract
schema: ReaderOutput
---
# system
You summarise news for busy readers. Paraphrase freely and keep it short.
# user
{{documents}}
"""


@pytest.fixture
def gate_dir(tmp_path, monkeypatch):
    """The gate's frozen store in a temp dir, champion recorded from the CURRENT working tree (other branches may
    edit prompts; the repo copy is refreshed with `make eval-record`)."""
    import asyncio
    import shutil

    from services.evals import gate

    d = tmp_path / "gate"
    d.mkdir()
    shutil.copy(gate.GATE_DIR / "cases.json", d / "cases.json")
    monkeypatch.setattr(gate, "GATE_DIR", d)
    asyncio.run(gate.record())
    return d


def test_shipped_champion_fixtures_are_complete():
    from services.evals import gate

    champ = gate.load_champion()
    store = gate.load_responses()
    assert champ["components"]["model:extract"] and champ["source"] == "reference"
    for c in gate.load_cases():
        comp = f"prompt:{gate.reader_for(c)}"
        assert gate.response_key(champ["components"][comp], champ["components"]["model:extract"], c["id"]) in store


async def test_gate_passes_the_unchanged_champion_offline(db, gate_dir):
    from services.evals import gate

    res = await gate.run_gate(db, cache_only=True)
    assert res["passed"], res["reasons"]
    assert not res["changed"]


async def test_gate_rejects_a_deliberately_worse_prompt(db, fake_llm, tmp_path, gate_dir):
    """Done-when (plan M8): a deliberately worse prompt is rejected by the gate."""
    from db.eval_models import Trial
    from services.evals import gate

    seed_profiles(db)
    p = tmp_path / "news_reader.md"
    p.write_text(WORSE_PROMPT)

    def model(req):  # a model that paraphrases unless told to quote verbatim
        system = req.messages[0]["content"]
        system = system if isinstance(system, str) else system[0]["text"]
        if "character for character" in system:
            raise AssertionError("champion responses must come from the frozen store")
        return {"relevant": True, "type": "financing", "claim": "Something happened at a lab, roughly 3x bigger.",
                "facts": [{"claim": "paraphrase", "quote": "the company did a thing that was notable", "entity": ""}]}

    fake_llm.script = model
    res = await gate.run_gate(db, overrides={"prompt:news_reader": str(p)}, cache_only=False)
    assert not res["passed"]
    assert "prompt:news_reader" in res["changed"] and len(res["affected_cases"]) >= 4
    assert any(r.startswith("quote_rate") for r in res["reasons"])
    t = db.get(Trial, res["trial_id"])
    assert t.decision == "rejected" and t.decided_by == "code"


async def test_gate_cache_only_rejects_an_unrecorded_change(db, tmp_path, gate_dir):
    from services.evals import gate

    p = tmp_path / "news_reader.md"
    p.write_text(WORSE_PROMPT)
    res = await gate.run_gate(db, overrides={"prompt:news_reader": str(p)}, cache_only=True)
    assert not res["passed"] and "not evaluable offline" in " ".join(res["reasons"])


async def test_gate_rejects_rules_that_lower_ndcg(db, gate_dir):
    from services.evals import gate

    mat = json.loads((settings.PACKS_DIR / "frontier" / "rules" / "materiality.json").read_text())
    bad = json.loads(json.dumps(mat))
    bad["table"]["rows"].insert(0, {"id": "m0", "when": {"type": '"other"'},
                                    "then": {"tier": "critical", "rationale": "everything else is critical"}})
    res = await gate.run_gate(db, overrides={"rules:materiality": bad}, cache_only=True)
    assert not res["passed"] and any("ndcg" in r for r in res["reasons"])


def test_cli_eval_gate_exits_non_zero_on_reject(db, tmp_path, monkeypatch, gate_dir):
    from services import cli

    p = tmp_path / "news_reader.md"
    p.write_text(WORSE_PROMPT)
    cand = tmp_path / "cand.json"
    cand.write_text(json.dumps({"prompt:news_reader": str(p)}))
    monkeypatch.setattr(settings, "ROOT", tmp_path)
    with pytest.raises(SystemExit) as e:
        cli.main(["--workspace", "frontier", "--service", "eval", "--gate", "--cache-only", "--candidate", str(cand)])
    assert "REJECTED" in str(e.value)
    numbers = json.loads((tmp_path / "docs" / "eval_numbers.json").read_text())
    assert numbers["fingerprint"] and numbers["gate"]["passed"] is False


# ---- M8: L3, L4, L5 ------------------------------------------------------------------------------------------

def test_rubric_groundedness_and_pairwise_both_orders():
    import asyncio

    from services.evals import quality

    assert quality.rubric_score("growth accelerated after the S-1", ["S-1"], ["accelerat"])["score"] == 0.0
    assert quality.rubric_score("the S-1 says growth slowed", ["S-1", "slow"])["score"] == 1.0
    src = ["IREN said its contract is worth about $22m per MW over five years."]
    assert quality.claim_groundedness("$22m per MW", ["worth about $22m per MW over five years"], src) == 1.0
    assert quality.claim_groundedness("$99m per MW", ["worth about $22m per MW over five years"], src) == 0.5
    assert quality.claim_groundedness("x", ["not in the source at all here"], src) == 0.0

    async def biased(a, b):  # always prefers the first position
        return "A"

    async def fair(a, b):
        return "A" if len(a) > len(b) else "B"

    assert asyncio.run(quality.pairwise(biased, "x", "yy"))["winner"] == "tie"
    assert asyncio.run(quality.pairwise(fair, "long answer", "s"))["winner"] == "a"


async def test_l3_trajectories_run_three_times_and_check_tools(db, monkeypatch):
    from langgraph.checkpoint.memory import InMemorySaver

    from services.agents_v2 import runner
    from services.config.import_export import import_pack
    from services.evals import trajectories
    from services.kg.seed import load_register

    monkeypatch.setenv("EMBED_BACKEND", "hash")
    seed_profiles(db)
    import_pack(db, settings.PACKS_DIR / "frontier")
    load_register(db, "frontier")
    db.commit()
    runner.set_checkpointer(InMemorySaver())
    try:
        good = {"id": "pos", "agent": "orchestrator", "message": "Our positions?", "required": ["kg_positions"],
                "forbidden": [], "ordered": False,
                "script": [[{"name": "load_tool", "args": {"tools": ["kg_positions"]}}], [{"name": "kg_positions", "args": {}}]]}
        bad = dict(good, id="pos_bad", required=["kg_positions", "insight_get"])
        res = await trajectories.run_scenarios(scenarios=[good, bad], scripted=True, runs=2)
    finally:
        runner.set_checkpointer(None)
    s = res["scenarios"]
    assert s["pos"]["runs"] == 3 and s["pos"]["score"] == 1.0  # ≥ 3 runs enforced
    assert s["pos"]["results"][0]["tools"] == ["load_tool", "kg_positions"]  # read from the audit log
    assert s["pos_bad"]["score"] == 0.0 and s["pos_bad"]["results"][0]["missing"] == ["insight_get"]


def test_l5_forward_test_from_frozen_alerts(db):
    from db.insight_models import FrozenAlert
    from services.evals import forward

    for k in range(4):
        _insight(db, f"i{k}")
        db.add(FrozenAlert(alert_id=f"a{k}", insight_id=f"i{k}", audience="investment", body="b",
                           forecast={"ticker": "IREN"}, row_hash="x"))
        if k < 3:
            _decision(db, f"i{k}", hit=k != 0)
    _insight(db, "i9")
    db.add(FrozenAlert(alert_id="a9", insight_id="i9", audience="ai_team", body="b", forecast=None, row_hash="y"))
    db.flush()
    out = forward.forward_test(db)
    assert out["frozen_alerts"] == 5 and out["with_forecast"] == 4 and out["settled"] == 3 and out["pending"] == 1
    assert out["hit_rate"] == round(2 / 3, 4) and out["pm_cost"]["miss"] == 1 and out["brier_no_skill"] == 0.25


async def test_golden_replay_on_a_fresh_db_says_what_is_missing(db):
    from services.evals.replay import golden_replay

    out = await golden_replay("2026-10-26")
    assert out["status"] == "not_runnable"
    text = " ".join(out["missing"])
    assert "no active frontier config" in text and "no items available on 2026-10-26" in text
    assert "LLM cache is empty" in text and "no recorded frontier.events run" in text


def test_cli_golden_replay_exits_non_zero_when_not_runnable(db):
    from services import cli

    with pytest.raises(SystemExit) as e:
        cli.main(["--workspace", "frontier", "--service", "golden-replay", "--date", "2026-10-26"])
    assert "not_runnable" in str(e.value)


# ---- M8: gold tooling, baselines, probes -----------------------------------------------------------------------

def test_gold_import_export_and_kappa(db, tmp_path):
    from services.evals import gold

    assert gold.cohen_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1.0
    assert gold.cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0.0
    # Fleiss (1971) style check: perfect agreement → 1
    assert gold.fleiss_kappa([["x", "x", "x"], ["y", "y", "y"]]) == 1.0
    csv_in = tmp_path / "labels.csv"
    csv_in.write_text("story_id,audience,label,rater\ns1,investment,high,user:me\ns2,investment,low,user:me\n"
                      "s3,investment,critical,user:me\ns4,investment,bogus,user:me\n")
    assert gold.import_labels(db, csv_in) == {"imported": 3, "updated": 0, "skipped": 1}
    jl = tmp_path / "jury.jsonl"
    jl.write_text("".join(json.dumps({"story_id": s, "audience": "investment", "label": lab, "rater": "jury:judge_a"})
                          + "\n" for s, lab in (("s1", "high"), ("s2", "low"), ("s3", "high"))))
    gold.import_labels(db, jl)
    out = tmp_path / "out.jsonl"
    assert gold.export_labels(db, out) == 6 and len(out.read_text().splitlines()) == 6
    rep = gold.agreement(db)
    pair = rep["pairs"]["jury:judge_a~user:me"]
    assert pair["n"] == 3 and pair["cohen_kappa"] < 1.0 and "not a second human" in rep["note"]
    assert gold.agreement(db, binary=True)["pairs"]["jury:judge_a~user:me"]["cohen_kappa"] == 1.0


async def test_jury_labels_through_the_gateway(db, fake_llm):
    from db.eval_models import GoldLabel
    from db.insight_models import Story
    from services.evals import gold

    seed_profiles(db, {"judge_a": {"model": "fake-judge/a"}, "judge_b": {"model": "fake-judge/b"}})
    db.add(Story(id="s1", title="IREN signs Anthropic deal", entities=[]))
    db.commit()
    fake_llm.script = lambda req: {"label": "critical" if "judge" in req.model else "low", "reason": "r"}
    out = await gold.jury_label(db, ["s1"])
    assert out == {"labelled": 2, "misses": 0, "invalid": 0}
    assert {g.rater for g in db.query(GoldLabel)} == {"jury:judge_a", "jury:judge_b"}


def test_gate_recall_sample_and_estimate(db, tmp_path):
    from db.eval_models import GoldLabel
    from db.insight_models import SuppressionLog
    from services.evals import gold

    for k in range(10):
        db.add(SuppressionLog(id=f"sup{k}", unit_kind="story", unit_id=f"st{k}", step="triage", rule="triage:noise",
                              reason="noise", rescued_by="user:me" if k == 0 else None))
    db.add(GoldLabel(id="g0", story_id="kept1", audience="investment", label="high", rater="user:me"))
    db.add(GoldLabel(id="g1", story_id="kept2", audience="investment", label="critical", rater="user:me"))
    db.flush()
    assert gold.gate_recall(db)["recall"] == round(2 / 3, 4)  # rescues only: 1 known miss
    s = gold.gate_recall_sample(db, 4, out=tmp_path / "sample.csv")
    assert s["population"] == 10 and s["sampled"] == 4 and (tmp_path / "sample.csv").exists()
    for k, r in enumerate(s["rows"]):
        db.add(GoldLabel(id=f"gr{k}", story_id=r["story_id"], audience="investment", split="gate_recall",
                         label="high" if k < 2 else "irrelevant", rater="user:me"))
    db.flush()
    est = gold.gate_recall(db)
    assert est["material_share_in_sample"] == 0.5 and est["est_dropped_material"] == 5.0
    assert est["recall"] == round(2 / 7, 4)


def test_baselines_er_time_to_bit_and_debate_lift(db):
    from db.config_models import ConfigObject
    from db.eval_models import Trial
    from db.insight_models import Alert
    from services.config.import_export import import_pack
    from services.evals import baselines

    er = baselines.er_f1()
    assert er["fixture"] is True and "not a gold set" in er["source"] and 0 <= er["f1"] <= 1
    assert baselines.time_to_bit(db, [])["median_lead_days"] is None
    _insight(db, "i1", at=NOW - timedelta(days=9))
    db.add(Alert(id="al1", insight_id="i1", story_id="sto_i1", audience="investment", rule="r", title="t", body="b",
                 status="sent", created_at=NOW - timedelta(days=8)))
    db.flush()
    ttb = baselines.time_to_bit(db, [{"event_id": "e1", "entity": "lab:anthropic", "keywords": "iren",
                                      "event_date": (NOW - timedelta(days=10)).date().isoformat(),
                                      "bit_reaction_date": (NOW - timedelta(days=2)).date().isoformat()},
                                     {"event_id": "e2", "entity": "lab:openai", "keywords": "round",
                                      "event_date": "2026-11-01", "bit_reaction_date": "2026-11-06"}])
    assert ttb["caught"] == 1 and ttb["events"][1]["caught"] is False
    assert ttb["median_lead_days"] == 5.5
    # debate lift: 24 paired settled forecasts where the judge is better calibrated
    import_pack(db, settings.PACKS_DIR / "frontier")
    db.commit()
    for k in range(24):
        iid = f"d{k}"
        _insight(db, iid)
        _decision(db, iid, hit=True, p=0.55, source="single")
        _decision(db, iid, hit=True, p=0.9, source="judge")
    db.flush()
    out = baselines.debate_lift(db)
    assert out["decision"] == "promoted" and out["debate_enabled"] is True
    assert db.get(Trial, out["trial_id"]).config["kind"] == "debate_lift"
    draft = db.query(ConfigObject).filter_by(kind="preset", key="frontier.events", status="draft").one()
    post = next(s for s in draft.body["steps"] if s["block"] == "insights.post")
    assert post["params"]["debate_inline"] is True and out["draft"].endswith(f"@{draft.version}")


def test_engagement_and_seed_similarity_baselines(db, monkeypatch):
    from db.insight_models import StoryItem
    from db.platform_models import Connection, SourceItem
    from services.evals import baselines

    monkeypatch.setenv("EMBED_BACKEND", "hash")
    db.add(Connection(connection_id="c1", connector_type="github", category="source", name="c1", slug="c1",
                      config={}, secrets={}))
    db.flush()
    for k, stars in enumerate((10, 500)):
        db.add(SourceItem(item_id=f"it{k}", connection_id="c1", connector_type="github", stream="s", external_id=f"e{k}",
                          kind="repo", title="open-weight model release", text="benchmarks close to closed models",
                          content_hash=f"h{k}", meta={"stars": stars}))
        db.add(StoryItem(story_id=f"st{k}", item_id=f"it{k}"))
    db.flush()
    items = [{"id": "st0", "features": {}}, {"id": "st1", "features": {}}]
    res = baselines.ranking_baselines(db, items, {"st0": 0, "st1": 2}, {"st1"})
    assert res["engagement_coverage"]["covered"] == 2 and res["engagement"]["ndcg_at_10"] == 1.0
    assert res["seed_similarity"]["ndcg_at_10"] is not None


def test_probes_blind_rules_and_source_dropout(db):
    from db.insight_models import StoryItem
    from db.platform_models import Connection, SourceItem
    from services.evals import gate, probes

    mat = json.loads((settings.PACKS_DIR / "frontier" / "rules" / "materiality.json").read_text())
    fx = probes.blind_rules(mat, [{"id": c["id"], "features": c["features"]} for c in gate.load_cases()])
    assert fx["n"] == 8 and 0 <= fx["score"] <= 1
    for k, ct in enumerate(("edgar", "rss")):
        db.add(Connection(connection_id=f"c{k}", connector_type=ct, category="source", name=ct, slug=f"c{k}",
                          config={}, secrets={}))
        db.flush()
        db.add(SourceItem(item_id=f"it{k}", connection_id=f"c{k}", connector_type=ct, stream="s", external_id="e",
                          kind="article", content_hash="h"))
        _insight(db, f"i{k}", tier="critical", story=f"st{k}")
        db.add(StoryItem(story_id=f"st{k}", item_id=f"it{k}"))
    db.flush()
    sd = probes.source_dropout(db, mat)
    assert set(sd["sources"]) == {"edgar", "rss"} and sd["sources"]["edgar"]["insights_left"] == 1
    assert sd["score"] is not None and sd["score"] < 1.0


def test_make_eval_writes_every_section_with_a_fingerprint(db, monkeypatch, tmp_path, gate_dir):
    from services.evals.run import run_all

    monkeypatch.setattr(settings, "ROOT", tmp_path)
    out = run_all(cache_only=True)
    m = json.loads((tmp_path / "docs" / "eval_numbers.json").read_text())
    assert m["fingerprint"] == out["fingerprint"] and len(m["fingerprint"]) == 16
    for k in ("fixtures_L1_L2_L4", "trajectories_L3", "forward_test_L5", "er", "event_study", "gold_agreement",
              "gate_recall", "time_to_bit", "debate_lift", "probes", "blind_model_probe", "event_sets", "scorecards",
              "trial_count", "baselines", "sensitivity"):
        assert k in m["metrics"], k
    fx = m["metrics"]["fixtures_L1_L2_L4"]
    assert fx["L2_quote_rate"] == 1.0 and fx["L1_schema_ok"] == 1.0 and fx["pairwise_code"]["ties"] == 8
    assert m["metrics"]["time_to_bit"]["median_lead_days"] is None and m["metrics"]["time_to_bit"]["reason"]


# ---- M9: watchdog, dead-man, canary, SLO, DoD 6 ------------------------------------------------------------------

def test_watchdog_timeout_rule_fires_from_schedule_meta(db):
    from db.platform_models import Schedule, ScheduleRun
    from services.ops import watchdog

    db.add(Schedule(schedule_id="s1", name="slow", slug="s1", cron="0 * * * *", target_kind="pipeline", target="x",
                    meta={"timeout_s": 60}, next_run_at=NOW + timedelta(hours=1)))
    db.add(Schedule(schedule_id="s2", name="ok", slug="s2", cron="0 * * * *", target_kind="pipeline", target="x",
                    next_run_at=NOW + timedelta(hours=1)))
    db.flush()
    db.add(ScheduleRun(run_id="r1", schedule_id="s1", scheduled_for=NOW, status="running",
                       started_at=NOW - timedelta(minutes=10)))
    db.add(ScheduleRun(run_id="r2", schedule_id="s2", scheduled_for=NOW, status="running",
                       started_at=NOW - timedelta(minutes=10)))  # default timeout_s=900 → not yet
    db.flush()
    f = [x for x in watchdog.findings(db, NOW) if x["rule"] == "timeout"]
    assert [x["target"] for x in f] == ["s1"]
    assert watchdog.timeout_for(db.get(type(db.get(Schedule, "s2")), "s2")) == 900


def test_dod6_dead_worker_silent_source_and_budget_each_alert_ops(db):
    from db.llm_models import BudgetEvent
    from db.platform_models import Connection, Notification
    from services.ops import heartbeat, watchdog

    heartbeat.beat(db, "worker", now=NOW - timedelta(hours=1))  # worker killed an hour ago
    db.add(Connection(connection_id="c-x", connector_type="rss", category="source", name="lab blog", slug="c-x",
                      config={}, secrets={}, is_enabled=True, quiet_after_hours=24,
                      last_item_at=NOW - timedelta(days=3)))
    db.add(BudgetEvent(id="b1", ts=NOW - timedelta(minutes=5), budget_id="g", scope="global", scope_key="month",
                       action="hard_stop", spent_usd=100.0, cap_usd=100.0))
    db.commit()
    assert heartbeat.check_dead_man(NOW)["findings"][0]["rule"] == "dead_man"
    watchdog.run(NOW)
    db.expire_all()
    titles = {n.title for n in db.query(Notification).filter(Notification.audience == "ops")}
    assert any("dead_man: worker" in t for t in titles)
    assert any("silent_source: c-x" in t for t in titles)
    assert any("budget_trip: global:month" in t for t in titles)
    heartbeat.beat(db, "worker", now=NOW)
    db.commit()
    assert heartbeat.findings(db, NOW) == []
    assert heartbeat.ping() is False  # no HEARTBEAT_URL configured → no network call


def test_canary_must_travel_every_step_or_ops_is_alerted(db):
    from db.insight_models import StoryItem
    from db.platform_models import Notification
    from db.workflow_models import ItemStage
    from services.ops import canary

    iid = canary.inject(NOW)
    res = canary.check(iid)
    assert not res["ok"] and res["stopped_at"] == "normalise"
    db.expire_all()
    assert db.query(Notification).filter(Notification.title.like("%canary stopped at normalise%")).count() == 1
    db.add(ItemStage(unit_kind="item", unit_id=iid, step="normalise", status="done"))
    db.add(StoryItem(story_id="sto_c", item_id=iid))
    for st in ("prefilter", "triage"):
        db.add(ItemStage(unit_kind="story", unit_id="sto_c", step=st, status="done"))
    db.add(ItemStage(unit_kind="story", unit_id="sto_c", step="extract", status="abstained", drop_reason="cache_miss"))
    db.commit()
    res = canary.check(iid, alert=False)
    assert res["stopped_at"] == "extract" and res["path"]["extract"].startswith("abstained")
    db.query(ItemStage).filter_by(step="extract").update({"status": "done"})
    _insight(db, "ic", story="sto_c")
    db.commit()
    res = canary.check_latest()
    assert res["ok"] and all(v == "done" for v in res["path"].values())


def test_slo_report_shape(db):
    from db.platform_models import Connection
    from services.ops import slo

    db.add(Connection(connection_id="c1", connector_type="rss", category="source", name="stale", slug="c1", config={},
                      secrets={}, is_enabled=True, last_success_at=NOW - timedelta(days=3)))
    db.flush()
    out = slo.slos(db, NOW)
    assert out["freshness"] == {"stale_sources": ["stale"], "ok": False}
    assert out["pipeline_lag_min"]["ok"] is False and out["verify_pass_rate"]["ok"] is True


# ---- M9: compliance, reviewer mode, showcase ---------------------------------------------------------------------

def test_purge_writes_hashed_tombstone_and_retention(db):
    from db.eval_models import Tombstone
    from db.platform_models import Connection, RawItem
    from services.kg import register
    from services.ops import compliance

    register.upsert_node(db, id="person:z", kind="person", name="Zed Q", status="watch")
    register.link_identity(db, node="person:z", platform="x", handle="zedq")
    db.add(Connection(connection_id="c1", connector_type="rss", category="source", name="c", slug="c1", config={},
                      secrets={}))
    db.flush()
    db.add(RawItem(raw_id="r-old", connection_id="c1", stream="s", external_id="e1", content_hash="h", payload={},
                   fetched_at=NOW - timedelta(days=400)))
    db.add(RawItem(raw_id="r-new", connection_id="c1", stream="s", external_id="e2", content_hash="h", payload={},
                   fetched_at=datetime.now(UTC)))
    db.commit()
    out = compliance.purge_person("person:z", actor="user:admin")
    assert out["tombstones"] == 3
    db.expire_all()
    assert all("zed" not in t.hash.lower() and len(t.hash) == 64 for t in db.query(Tombstone))
    assert compliance.is_tombstoned(db, name="  zed q ")
    assert compliance.is_tombstoned(db, handles=[("x", "zedq")])
    assert compliance.is_tombstoned(db, node_id="person:z")
    assert not compliance.is_tombstoned(db, name="Someone Else")
    assert compliance.apply_retention()["raw_items"] == 1
    db.expire_all()
    assert [r.raw_id for r in db.query(RawItem)] == ["r-new"]


def test_reviewer_mode_separate_daily_caps(db, monkeypatch):
    from db.llm_models import LLMCall
    from services.ops import reviewer

    monkeypatch.setenv("REVIEWER_CHAT_DAILY_USD", "0.5")
    monkeypatch.setenv("REVIEWER_DEEP_DIVE_DAILY_USD", "2")
    db.add(LLMCall(id="c1", ts=NOW, role="orchestrator", model="m", prompt_ref="p@1", outcome="ok", cost_usd=0.6,
                   workflow="agent:orchestrator", run_id="agr_1"))
    db.add(LLMCall(id="c2", ts=NOW, role="writer", model="m", prompt_ref="p@1", outcome="ok", cost_usd=1.0,
                   workflow="frontier.deep_dive", run_id="wf_deep_dive_1"))
    db.add(LLMCall(id="c3", ts=NOW - timedelta(days=1), role="w", model="m", prompt_ref="p@1", outcome="ok",
                   cost_usd=50, workflow="agent:orchestrator"))
    db.flush()
    chat = reviewer.check_spend("chat", db=db, now=NOW)
    dd = reviewer.check_spend("deep_dive", db=db, now=NOW)
    assert chat["allowed"] is False and chat["spent_usd"] == 0.6 and "resets" in chat["message"]
    assert dd["allowed"] is True and dd["spent_usd"] == 1.0
    monkeypatch.setenv("REVIEWER_DEEP_DIVE_DAILY_USD", "0")
    assert reviewer.check_spend("deep_dive", db=db, now=NOW)["allowed"] is False
    with pytest.raises(ValueError):
        reviewer.check_spend("pipeline", db=db)


def test_showcase_selects_by_code_and_shows_what_happened_next(db, tmp_path):
    from services.evals import showcase

    empty = showcase.write(db, tmp_path / "s0.md")
    assert empty["insights"] == [] and "No verified insights" in (tmp_path / "s0.md").read_text()
    _insight(db, "i1", tier="critical")
    _insight(db, "i2", tier="critical")
    _insight(db, "i3", tier="low")
    _decision(db, "i2", hit=False)
    db.flush()
    out = showcase.write(db, tmp_path / "s.md")
    assert out["insights"][0] == "i2"  # same tier, but an outcome is recorded
    text = (tmp_path / "s.md").read_text()
    assert "**miss**" in text and "nothing recorded yet" in text


def test_hydrate_fails_loudly_when_restore_fails(monkeypatch, tmp_path, capsys):
    from data import hydrate

    (tmp_path / "demo.dump").write_bytes(b"not a dump")
    monkeypatch.setattr(hydrate, "DUMPS", [tmp_path / "demo.dump", tmp_path / "llm_cache.dump"])
    monkeypatch.setattr("worker.migrate", lambda: None)
    assert hydrate.main() == 2 and "both dumps are needed" in capsys.readouterr().err
    (tmp_path / "llm_cache.dump").write_bytes(b"x")

    def boom(dump):
        raise hydrate.RestoreError("pg_restore demo.dump failed (exit 1)")

    monkeypatch.setattr(hydrate, "restore", boom)
    assert hydrate.main() == 1 and "FAILED" in capsys.readouterr().err


def test_every_connector_profile_records_terms():
    import yaml

    profiles = sorted((settings.BACKEND / "infra" / "connectors" / "profiles").glob("*.yaml"))
    assert len(profiles) == 20
    for p in profiles:
        assert (yaml.safe_load(p.read_text()) or {}).get("terms"), p.name


async def test_backfill_runs_batches_ingest_jobs_then_the_pipeline(db, monkeypatch):
    from services import cli
    from services.ingest import discovery_jobs, form_d, fundamentals_sync
    from services.workflow import engine

    calls = []

    def fake(name):
        async def f(*a, **k):
            calls.append(name)
            return {"ok": name}
        return f

    monkeypatch.setattr(form_d, "ingest_form_d", fake("form_d"))
    monkeypatch.setattr(fundamentals_sync, "sync_fundamentals", fake("fundamentals"))
    monkeypatch.setattr(discovery_jobs, "run_discovery", fake("discovery"))

    async def run_preset(pack, key, **kw):
        calls.append(f"pipeline:{key}:{kw['params']}")
        return {"id": "wf1", "status": "succeeded", "cost_usd": 0.0}

    monkeypatch.setattr(engine, "run_preset", run_preset)
    out = await cli._backfill(30, None, None)
    assert calls == ["form_d", "fundamentals", "discovery", "pipeline:frontier.events:{'skip_sync': True}"]
    assert out["triage_batches"]["status"] == "skipped" and out["pipeline"]["status"] == "succeeded"
