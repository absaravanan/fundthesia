"""M6–M10 done-when checks (offline)."""

import asyncio
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest
from langgraph.checkpoint.memory import InMemorySaver

import settings
from db.insight_models import Debate, DecisionLog, FollowUp, Insight, Product
from packs.frontier.tests import fixtures as fx
from packs.frontier.tests.test_pipeline import _replay
from services.agents_v2 import runner
from services.config.import_export import import_pack
from services.kg.seed import load_register
from services.llm.providers import ProviderResponse
from tests.helpers import seed_profiles

UTC = timezone.utc


@pytest.fixture
def world(db, monkeypatch):
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    seed_profiles(db)
    import_pack(db, settings.PACKS_DIR / "frontier")
    load_register(db, "frontier", recorded_at=fx.AS_OF - timedelta(days=60))
    db.commit()
    runner.set_checkpointer(InMemorySaver())
    yield db
    runner.set_checkpointer(None)


async def _with_insights(db, fake_llm):
    fx.seed_items(db)
    fake_llm.script = fx.script()
    run = await _replay()
    db.expire_all()
    return run


# ---- M6 products --------------------------------------------------------------------------------

async def test_note_nothing_material_then_published_and_idempotent(world, fake_llm):
    from services.insights.products.note import build

    empty = await build(audience="investment", as_of=fx.AS_OF - timedelta(days=30), days=1)
    assert empty["status"] == "nothing_material"
    await _with_insights(world, fake_llm)
    evs = sorted({e for i in world.query(Insight).all() for e in i.evidence_ids})

    def writer(req):
        return ProviderResponse(content=(
            f"# Top call\n- IREN terms are prepaid [{evs[0]}]\n# What changed at the labs\n- Anthropic S-1 [{evs[1]}]\n"
            f"# Coming up\n- Watch the next filing [{evs[0]}]\n# Ideas\n- Long IREN; falsifier: a contract delay [{evs[0]}]\n"
            f"# Coverage gaps\n- none known [{evs[1]}]\n# What we got wrong\n- nothing settled yet [{evs[1]}]\n"),
            finish_reason="stop")

    fake_llm.script = writer
    res = await build(audience="investment", as_of=fx.AS_OF, days=10)
    assert res["status"] == "published", res
    p = world.get(Product, res["product_id"])
    assert "[1]" in p.body and "{ev-" in p.body  # code-rendered footnotes
    again = await build(audience="investment", as_of=fx.AS_OF, days=10)
    assert again["skipped"] == "already built"


async def test_debate_runs_in_shadow_and_freezes_three_forecasts(world, fake_llm):
    from services.insights import debate

    await _with_insights(world, fake_llm)
    ins = next(i for i in world.query(Insight).all() if i.type == "financing")
    ins.forecast = {"ticker": "MSFT", "direction": "down", "horizon_days": 5, "p": 0.55}
    world.commit()
    ev = ins.evidence_ids[0]

    def debaters(req):
        sys_ = str(req.messages[0]["content"])
        if "AGAINST" in sys_:
            return ProviderResponse(content=f"Rounds are still funded [{ev}]. Margins will double.", finish_reason="stop")
        if "FOR the call" in sys_:
            return ProviderResponse(content=f"The round was cut [{ev}].", finish_reason="stop")
        if "judge a bull/bear" in sys_:
            return ProviderResponse(content='{"lean": "bear", "p": 0.4, "width": 0.3, "cruxes": ["next round size"], '
                                            '"falsifiers": ["round reaches $30bn"]}', finish_reason="stop")
        return ProviderResponse(content='{"downgrade_to": "critical"}', finish_reason="stop")

    fake_llm.script = debaters
    out = await debate.review(ins.id)
    world.expire_all()
    d = world.get(Debate, out["debate_id"])
    assert d.shadow and d.struck and "Margins will double." in d.struck  # uncited argument struck
    assert d.risk_veto["applied"] == world.get(Insight, ins.id).tier  # cannot raise
    assert world.query(FollowUp).filter_by(kind="crux").count() == 1
    srcs = {r.source for r in world.query(DecisionLog).filter_by(insight_id=ins.id).all()}
    assert {"bear", "judge"} <= srcs


def test_m6_signal_operators():
    from services.features import operators as op

    assert op.trend_z([1, 1, 2, 1, 1, 2, 1, 1, 2, 1, 1, 2, 9]) > 2
    fr = op.price_performance_frontier([{"id": "a", "score": 80, "usd_per_mtok": 10}, {"id": "b", "score": 85, "usd_per_mtok": 3},
                                        {"id": "c", "score": 70, "usd_per_mtok": 5}])
    assert {m["id"]: m["on_frontier"] for m in fr} == {"a": False, "b": True, "c": False}
    assert op.card_cohort_attrition({"card": ["p1", "p2", "p3"]}, {"p1"})["card"]["attrition"] == 0.667
    now = datetime(2026, 11, 1, tzinfo=UTC)
    assert op.silence({"x": now - timedelta(days=40)}, {"x": 7}, now)[0]["key"] == "x"
    assert op.hiring_intent(["Inference Engineer", "Data Center Lead", "Agentic tooling"])["inference"] == 1
    assert op.talent_flow([("lab:a", "lab:b"), ("lab:a", "lab:b")]) == {"lab:a": {"lab:b": 2}}


# ---- M7 cross-cutting -------------------------------------------------------------------------

def test_packs_mount_writes_drafts_never_live(world):
    from services.config import store
    from services.config.backend import ConfigBackend

    fs = ConfigBackend(packs=["frontier"], author="agent:pack_builder")
    assert any(e["path"].endswith("prompts/") for e in fs.ls("/packs/frontier")["entries"])
    cur = fs.read("/packs/frontier/rules/gates.json")["file_data"]["content"]
    res = fs.edit("/packs/frontier/rules/gates.json", '"no verified citation"', '"no citation at all"')
    assert res["error"] is None
    assert store.get_active(world, "frontier", "rules", "gates").body["table"]["rows"][0]["then"]["reason"] == \
        "no verified citation"  # live config unchanged
    bad = fs.write("/packs/frontier/presets/broken.yaml", "name: broken\nsteps: []\n")
    assert bad["error"].startswith("lint:")
    assert fs.read("/packs/frontier/rules/gates@1.json")["file_data"]["content"] == cur
    ro = ConfigBackend(packs=["frontier"], read_only=True)
    assert ro.write("/packs/frontier/rules/x.json", "{}")["error"].startswith("permission_denied")
    assert ConfigBackend(packs=["other"]).write("/packs/frontier/rules/gates.json", cur)["error"].startswith("permission")


async def test_data_mount_hides_future_and_untrusted_text(world, fake_llm):
    from services.files.data_backend import DataBackend

    await _with_insights(world, fake_llm)
    early = DataBackend(as_of=fx.AS_OF - timedelta(days=4))
    late = DataBackend(as_of=fx.AS_OF)
    n_early = len(early.glob("**/*.md", "/data/insights")["matches"])
    n_late = len(late.glob("**/*.md", "/data/insights")["matches"])
    assert n_early < n_late == 5
    item_path = late.glob("**/*.md", "/data/items")["matches"][0]["path"]
    analyst_view = late.read(item_path)["file_data"]["content"]
    assert "untrusted text withheld" in analyst_view
    reader_view = DataBackend(as_of=fx.AS_OF, reader=True).read(item_path)["file_data"]["content"]
    assert "withheld" not in reader_view
    assert late.write("/data/x.md", "x")["error"].startswith("permission_denied")


async def test_background_result_arrives_exactly_once(world):
    from db.base import SessionLocal
    from services.auth import Principal, create_user
    from services.background import notifier
    from services.background import runner as bg
    create_user(world, user_id="u", email="u@background.test", role="viewer", audiences=["investment"], read_only=True)
    world.commit()
    principal = Principal(user_id="u", role="viewer", audiences=("investment",), read_only=True)
    woke = []
    bg.WAKE_HANDLER["run"] = lambda thread, notes: asyncio.sleep(0, result=woke.append((thread, notes)))
    tid = await bg.spawn(kind="workflow", target="frontier/frontier.events", thread_id="thr-bg", spawned_by="user:u", principal=principal,
                         args={"params": {"skip_sync": True}}, inline=False)
    out = await bg.execute(tid)  # idle thread → wake-up path
    assert out["status"] in ("succeeded", "failed")
    assert len(woke) == 1 and "task-notification" in woke[0][1][0]
    with SessionLocal() as db:
        assert notifier.drain(db, "thr-bg") == []  # already delivered: never twice
        notifier.set_busy(db, "thr-busy", True)
        db.commit()
    tid2 = await bg.spawn(kind="workflow", target="frontier/frontier.events", thread_id="thr-busy", spawned_by="user:u", principal=principal,
                          args={"params": {"skip_sync": True}}, inline=False)
    await bg.execute(tid2)
    with SessionLocal() as db:
        first = notifier.drain(db, "thr-busy")
        second = notifier.drain(db, "thr-busy")
    assert len(first) == 1 and second == []  # mid-turn drain, exactly once


def test_planner_rejects_unsafe_plans():
    from services.workflow.planner import validate

    good = {"name": "p", "steps": [{"id": "a", "block": "insights.normalise"},
                                   {"id": "b", "block": "insights.cluster", "input_from": "a"}]}
    assert validate(good) == []
    assert any("unknown block" in p for p in validate({"name": "p", "steps": [{"id": "a", "block": "nope"}]}))
    assert validate({"name": "p", "steps": [{"id": "a", "block": "dd.analyst"}]},
                    untrusted_blocks={"dd.analyst"})[0].endswith("(hard limit)")
    bad_send = {"name": "p", "steps": [{"id": "a", "block": "insights.revise"},
                                       {"id": "s", "block": "insights.send", "input_from": "a"}]}
    assert validate(bad_send)[0].startswith("structure")


async def test_golden_replay_reproduces_fingerprint_at_zero_cost(world, fake_llm):
    import os

    from db.workflow_models import ItemStage, WorkflowRun
    from services.evals.replay import replay_run, run_card

    run = await _with_insights(world, fake_llm)
    world.query(ItemStage).delete()
    world.commit()
    os.environ["LLM_MODE"] = "cache_only"
    res = await replay_run(run["id"], checkpointer=InMemorySaver())
    assert res["same_fingerprint"] and res["cost_usd"] == 0 and res["status"] == "succeeded"
    card = run_card(world.get(WorkflowRun, run["id"]))
    assert card["fingerprint"] == run["fingerprint"] and "cutoff_overlap_flag" in card


# ---- M8 learning -------------------------------------------------------------------------------

def test_settlement_is_strictly_forward(db):
    from services.evals import settle
    from services.features.prices import upsert_bar

    rng = np.random.default_rng(1)
    d0 = date(2026, 6, 1)
    days = [d0 + timedelta(days=i) for i in range(-200, 30) if (d0 + timedelta(days=i)).weekday() < 5]
    px, bx = 100.0, 100.0
    for d in days:
        r = rng.normal(0, 0.01)
        bx *= 1 + r
        px *= 1 + r + (0.05 if d == d0 else 0)
        upsert_bar(db, {"ticker": "IREN", "date": d.isoformat(), "close": px}, source="t")
        upsert_bar(db, {"ticker": "QQQ", "date": d.isoformat(), "close": bx}, source="t")
    db.flush()
    t0 = datetime(2026, 6, 1, tzinfo=UTC)
    db.add(Insight(id="i1", story_id="s1", type="research", claim="Forecast source event", available_at=t0))
    dec = DecisionLog(seq=1, id="d1", insight_id="i1", ticker="IREN", direction="up", p=0.6, horizon_days=3, t0=t0,
                      prev_hash="", row_hash="x")
    db.add(dec)
    db.flush()
    assert settle.settle_one(db, dec, t0 + timedelta(days=1)) is None  # horizon not visible yet → no peeking
    out = settle.settle_one(db, dec, t0 + timedelta(days=10))
    assert out["hit"] is True and out["S_h"] > 1 and out["bucket"] == "strong_up"


def test_eval_gate_rejects_a_worse_change(db):
    from db.eval_models import EvalRun, Trial
    from services.evals.run import gate

    db.add(EvalRun(id="e0", suite="gate", level="L1-L4", fingerprint="f", metrics={"ndcg_at_10": 0.8}, passed=True))
    db.flush()
    assert gate(db, {"ndcg_at_10": 0.81})["passed"]
    res = gate(db, {"ndcg_at_10": 0.6})
    assert not res["passed"] and db.get(Trial, res["trial_id"]).decision == "rejected"


# ---- M9 ops / compliance --------------------------------------------------------------------------

def test_purge_tombstones_and_watchdog_finds_problems(db):
    from datetime import datetime as dt

    from db.kg_models import Identity, Node
    from db.platform_models import Schedule
    from services.kg import register
    from services.ops import compliance, watchdog

    register.upsert_node(db, id="person:z", kind="person", name="Zed Q", status="watch")
    register.link_identity(db, node="person:z", platform="x", handle="zedq")
    db.add(Schedule(schedule_id="s-bad", name="bad", slug="s-bad", cron="0 * * * *", target_kind="pipeline", target="x",
                    consecutive_failures=5, next_run_at=dt.now(UTC) - timedelta(hours=2)))
    db.commit()
    compliance.purge_person("person:z", actor="user:admin")
    db.expire_all()
    assert db.get(Node, "person:z").name == "[purged]" and db.query(Identity).count() == 0
    rules = {f["rule"] for f in watchdog.findings(db, dt.now(UTC))}
    assert {"consecutive_failures", "missed_fire"} <= rules


# ---- M10 peer-fund pack ---------------------------------------------------------------------------

XML = b"""<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">
<infoTable><nameOfIssuer>NVIDIA CORP</nameOfIssuer><cusip>67066G104</cusip><value>1000</value><shrsOrPrnAmt><sshPrnamt>10</sshPrnamt></shrsOrPrnAmt></infoTable>
<infoTable><nameOfIssuer>IREN LTD</nameOfIssuer><cusip>46271Q104</cusip><value>500</value><shrsOrPrnAmt><sshPrnamt>50</sshPrnamt></shrsOrPrnAmt></infoTable>
</informationTable>"""


async def test_peer_fund_pack_needs_no_harness_change(world):
    from packs.funds13f import holdings as h
    from services.workflow import engine
    from services.workflow.clock import Clock

    import_pack(world, settings.PACKS_DIR / "funds13f")
    world.commit()
    q1 = h.parse_infotable(XML)
    q2 = [dict(r, shares=r["shares"] * (2 if r["cusip"] == "46271Q104" else 1)) for r in q1]
    h.store(world, filer_cik="2053305", accession="A1", filed_at=datetime(2026, 5, 10, tzinfo=UTC), period="2026-03-31", rows=q1)
    h.store(world, filer_cik="2053305", accession="A2", filed_at=datetime(2026, 8, 12, tzinfo=UTC), period="2026-06-30", rows=q2)
    world.commit()
    assert h.holdings_as_of(world, "2053305", datetime(2026, 8, 1, tzinfo=UTC))[0]["period"] == "2026-03-31"  # late filing invisible
    run = await engine.run_preset("funds13f", "funds13f.quarterly_review", clock=Clock.replay("2026-10-01", 120),
                                  checkpointer=InMemorySaver())
    assert run["status"] == "succeeded", run["error"]
    rev = run["output"]["review"]["filers"]["2053305"]
    assert [d["kind"] for d in rev["deltas"]] == ["add"] and "IREN" in rev["overlap"]["shared"]
    assert h.position_change_proxy(rev["deltas"], {"IREN"})["recall"] == 1.0
