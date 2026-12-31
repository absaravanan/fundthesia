import threading
from datetime import timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from db.workflow_models import ItemStage, WorkflowRun
from services.llm.types import Abstain
from services.workflow import engine, unit_ledger
from services.workflow.clock import Clock
from services.workflow.runs import reconcile
from services.workflow.step import StepContext, step
from tests.helpers import prompt_body, put, seed_profiles

CALLS: dict[str, int] = {}
CRASH = {"armed": False}


class SimulatedCrash(BaseException):
    """Like a SIGKILL mid-run: not an Exception, so nothing catches it."""


class Label(BaseModel):
    label: str


@step("toy.fetch", input="None", output="list[str]")
def toy_fetch(ctx: StepContext, inp):
    CALLS["fetch"] = CALLS.get("fetch", 0) + 1
    return ["alpha", "beta", "gamma"]


@step("toy.label", kind="llm", prompt="toy_label", profile="triage", unit_kind="item", retries=1)
async def toy_label(ctx: StepContext, word: str):
    CALLS["label"] = CALLS.get("label", 0) + 1
    if not ctx.claim([word]):
        return {"word": word, "skipped": True}
    r = await ctx.llm({"word": word}, schema=Label, unit=word)
    if isinstance(r, Abstain):
        ctx.finish(word, "abstained")
        return r
    ctx.finish(word, "done", cost_usd=r.cost_usd)
    return {"word": word, "label": r.parsed.label}


@step("toy.report", input="list[dict]", output="dict")
def toy_report(ctx: StepContext, rows):
    CALLS["report"] = CALLS.get("report", 0) + 1
    if CRASH["armed"]:
        CRASH["armed"] = False
        raise SimulatedCrash()
    return {"n": len(rows), "labels": sorted(r.get("label", "?") for r in rows)}


@step("toy.boom", critical=True)
def toy_boom(ctx, inp):
    raise RuntimeError("boom")


PRESET = {"name": "toy", "caps": {"max_fan_out": 10}, "steps": [
    {"id": "fetch", "block": "toy.fetch"},
    {"id": "label", "block": "toy.label", "input_from": "fetch", "fan_out": True},
    {"id": "report", "block": "toy.report", "input_from": "label"},
]}


def _seed(db):
    seed_profiles(db)
    put(db, "toy", "pack", "toy", {"name": "toy"})
    put(db, "toy", "prompt", "toy_label", prompt_body("toy_label", 1, "Label words.", "Word: {{word}}", role="triage"))
    put(db, "toy", "preset", "toy", PRESET)


async def test_preset_fan_out_runs_caches_and_reconciles(db, fake_llm):
    _seed(db)
    CALLS.clear()
    fake_llm.script = lambda req: {"label": req.messages[-1]["content"].split("Word: ")[1].split("\n")[0].upper()}
    cp = InMemorySaver()
    run = await engine.run_preset("toy", "toy", checkpointer=cp)
    assert run["status"] == "succeeded", run
    assert run["output"]["report"] == {"n": 3, "labels": ["ALPHA", "BETA", "GAMMA"]}
    assert run["cost_usd"] > 0
    rec = reconcile(db, run["id"])
    assert rec["ok"] and rec["llm_calls"] == 3 and rec["units"] == 3, rec
    # second run: units already done at this version → skipped; nothing spent
    run2 = await engine.run_preset("toy", "toy", checkpointer=InMemorySaver())
    assert run2["cost_usd"] == 0 and len(fake_llm.calls) == 3
    assert run2["fingerprint"] == run["fingerprint"]
    # prompt v2 → units re-run (version < current), LLM cache misses because prompt ref changed
    put(db, "toy", "prompt", "toy_label", prompt_body("toy_label", 2, "Label words!", "Word: {{word}}", role="triage"))
    run3 = await engine.run_preset("toy", "toy", checkpointer=InMemorySaver())
    assert len(fake_llm.calls) == 6 and run3["fingerprint"] != run["fingerprint"]
    db.expire_all()
    assert {r.version for r in db.query(ItemStage).all()} == {1002}


async def test_second_run_fully_cached_when_ledger_reset(db, fake_llm):
    """Done-when M1: LLM steps fully cached on the second run ($0)."""
    _seed(db)
    fake_llm.script = lambda req: {"label": "x"}
    await engine.run_preset("toy", "toy", checkpointer=InMemorySaver())
    db.query(ItemStage).delete()
    db.commit()
    import os
    os.environ["LLM_MODE"] = "cache_only"
    run = await engine.run_preset("toy", "toy", checkpointer=InMemorySaver())
    assert run["status"] == "succeeded" and run["cost_usd"] == 0
    assert run["output"]["report"]["n"] == 3
    assert reconcile(db, run["id"])["llm_calls"] == 3  # three cache hits, logged at $0


async def test_kill_and_resume_from_checkpoint(db, fake_llm):
    _seed(db)
    CALLS.clear()
    fake_llm.script = lambda req: {"label": "x"}
    cp = InMemorySaver()
    CRASH["armed"] = True
    with pytest.raises(SimulatedCrash):
        await engine.run_preset("toy", "toy", checkpointer=cp, run_id="run_killed")
    assert CALLS == {"fetch": 1, "label": 3, "report": 1}
    db.expire_all()
    assert db.get(WorkflowRun, "run_killed").status == "running"
    run = await engine.resume_run("run_killed", checkpointer=cp)
    assert run["status"] == "succeeded" and run["output"]["report"]["n"] == 3
    assert CALLS == {"fetch": 1, "label": 3, "report": 2}  # completed supersteps were not re-run


async def test_critical_step_aborts_and_llm_failure_abstains(db, fake_llm):
    _seed(db)
    put(db, "toy", "preset", "crit", {"name": "crit", "steps": [{"id": "a", "block": "toy.fetch"},
                                                                 {"id": "b", "block": "toy.boom", "depends_on": ["a"]}]})
    run = await engine.run_preset("toy", "crit", checkpointer=InMemorySaver())
    assert run["status"] == "failed" and "boom" in run["error"]
    fake_llm.script = lambda req: "never json"
    run = await engine.run_preset("toy", "toy", checkpointer=InMemorySaver())
    assert run["status"] == "succeeded" and run["output"]["report"]["n"] == 0
    db.expire_all()
    assert db.query(ItemStage).filter_by(status="abstained").count() == 3


async def test_empty_fan_out_still_reaches_downstream(db, fake_llm):
    _seed(db)

    @step("toy.none")
    def none(ctx, inp):
        return []

    put(db, "toy", "preset", "empty", {"name": "empty", "steps": [
        {"id": "fetch", "block": "toy.none"},
        {"id": "label", "block": "toy.label", "input_from": "fetch", "fan_out": True},
        {"id": "report", "block": "toy.report", "input_from": "label"}]})
    run = await engine.run_preset("toy", "empty", checkpointer=InMemorySaver())
    assert run["status"] == "succeeded" and run["output"]["report"] == {"n": 0, "labels": []}


def test_two_workers_never_claim_the_same_unit(db):
    from db.base import SessionLocal

    ids = [f"u{i}" for i in range(200)]
    got: list[list[str]] = []
    barrier = threading.Barrier(2)

    def work(name):
        s = SessionLocal()
        barrier.wait()
        claimed = unit_ledger.claim(s, unit_kind="item", step="s", unit_ids=ids, worker=name)
        got.append(claimed)
        import time
        time.sleep(0.2)
        s.commit()
        s.close()

    ts = [threading.Thread(target=work, args=(f"w{i}",)) for i in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not set(got[0]) & set(got[1])
    assert len(got[0]) + len(got[1]) == 200


def test_clock_clamps_and_hides_future():
    c = Clock.replay("2026-06-01T00:00:00+00:00")
    assert c.clamp("2030-01-01") == c.as_of
    assert c.clamp("2026-05-01").month == 5
    assert c.visible({"available_at": "2026-05-31T23:00:00Z"})
    assert not c.visible({"available_at": "2026-06-01T00:00:01Z"})
    assert not c.visible({"title": "undated"})  # undated items excluded from replays
    assert Clock.live().visible({"title": "undated"})
    start, end = c.window(7)
    assert end - start == timedelta(days=7)
