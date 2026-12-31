
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

import settings
from db.config_models import AuditLog
from db.insight_models import Insight
from db.kg_models import RegisterChangelog
from services.agents_v2 import runner
from services.agents_v2.operations import call_as
from services.agents_v2.policy import Denied, invoke
from services.agents_v2.tools.base import ToolContext, load_all
from services.auth import Principal
from services.config.import_export import import_pack
from services.kg.seed import load_register
from services.llm.providers import ProviderResponse
from services.workflow.clock import Clock
from tests.helpers import seed_profiles

ANALYST = Principal(user_id="u1", role="analyst", audiences=("investment",))
OPERATOR = Principal(user_id="op", role="operator")


@pytest.fixture
def pack(db, monkeypatch):
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    seed_profiles(db)
    import_pack(db, settings.PACKS_DIR / "frontier")
    load_register(db, "frontier")
    db.commit()
    runner.set_checkpointer(InMemorySaver())
    yield db
    runner.set_checkpointer(None)


def test_catalog_has_105_specs_with_contracts():
    tools = load_all()
    assert len(tools) == 105  # 99 + schedule_resume, workflow_plan_run, block_compile, block_repair, mcp_search, mcp_call
    for s in tools.values():
        assert len(s.description) >= 30 and s.request.model_json_schema()["type"] == "object"
        if not s.read_only and s.family not in ("bg", "config", "action"):
            assert s.trust_tiers == {"operator"}, s.name
    assert sum(1 for s in tools.values() if s.tier == "core") >= 9


def tc(name, args, i=0):
    return {"id": f"call_{name}_{i}", "name": name, "args": args}


def _tool_msgs(req):
    return [m for m in req.messages if m["role"] == "tool"]


async def test_orchestrator_explains_why_flagged_citing_only_evidence(pack, fake_llm):
    from packs.frontier.tests import fixtures as fx
    from packs.frontier.tests.test_pipeline import _replay

    load_register(pack, "frontier", recorded_at=fx.AS_OF.replace(month=9))
    fx.seed_items(pack, stories=[fx.STORIES[2]])
    fake_llm.script = fx.script(stories=[fx.STORIES[2]])
    await _replay()
    pack.expire_all()
    ins = pack.query(Insight).one()

    def orchestrator(req):
        tools = _tool_msgs(req)
        if not tools:
            return ProviderResponse(content="", finish_reason="tool_calls", tool_calls=[
                tc("insight_get", {"insight_id": ins.id}), tc("rules_explain", {"insight_id": ins.id})])
        evs = sorted({e for m in tools for e in __import__("re").findall(r"ev-(?:[0-9a-f]{64}|[0-9a-f]{8})(?![0-9a-f])", m["content"])})
        return ProviderResponse(content=f"It was flagged {ins.tier} by rule {{row}} because of a held exposure (IREN) "
                                        f"[{evs[0]}] [{evs[-1]}]. Unknown [ev-deadbeef].", finish_reason="stop")

    fake_llm.script = orchestrator
    res = await runner.run_agent("orchestrator", f"Why was insight {ins.id} flagged and what does it touch in the book?",
                                 principal=ANALYST, clock=Clock.replay(fx.AS_OF))
    assert res["tool_calls"] == 2 and res["ev_ids"]
    assert "ev-deadbeef" not in res["answer"].split("[stripped")[0]
    assert all(e in res["ev_ids"] for e in __import__("re").findall(r"ev-(?:[0-9a-f]{64}|[0-9a-f]{8})(?![0-9a-f])", res["answer"].split("[stripped")[0]))


async def test_one_operation_three_surfaces_one_audit_row_each(pack):
    ctx = ToolContext(clock=Clock.live(), principal=ANALYST, surface="tool", tier="analyst")
    ctx.loaded.add("kg_positions")
    out_tool = await invoke("kg_positions", {}, ctx)
    out_mcp = await call_as("mcp", "kg_positions", {}, ANALYST)
    import main

    client = TestClient(main.app)
    from services.auth import issue_token

    issue_token(pack, ANALYST.user_id, token="t-analyst") if False else None
    from services.auth import create_user

    create_user(pack, user_id="u1", email="u1@x", role="analyst")
    issue_token(pack, "u1", token="t-analyst")
    pack.commit()
    r = client.post("/api/ops/kg_positions", json={}, headers={"Authorization": "Bearer t-analyst"})
    assert r.status_code == 200, r.text
    assert out_tool["data"] == out_mcp["data"] == r.json()["data"]
    rows = pack.query(AuditLog).filter(AuditLog.action == "op:kg_positions").all()
    assert sorted(a.surface for a in rows) == ["mcp", "route", "tool"]
    # a write is refused over MCP and for read-only users
    with pytest.raises(Denied):
        await call_as("mcp", "schedule_pause", {"schedule_id": "x"}, OPERATOR, tier="operator")
    with pytest.raises(Denied):
        await call_as("route", "action_mute", {"scope": "lab", "value": "lab:x", "audience": "investment"},
                      Principal(user_id="rev", role="analyst", read_only=True))


async def test_tier_cannot_call_outside_its_set(pack):
    ctx = ToolContext(clock=Clock.live(), principal=ANALYST, surface="tool", tier="writer")
    with pytest.raises(Denied):
        await invoke("kg_positions", {}, ctx)
    ctx = ToolContext(clock=Clock.live(), principal=OPERATOR, surface="tool", tier="analyst")
    with pytest.raises(Denied):
        await invoke("schedule_pause", {"schedule_id": "s"}, ctx)


async def test_budget_stop_returns_partial_answer(pack, fake_llm):
    from tests.helpers import put

    put(pack, "frontier", "agent", "spender", {"front": {"id": "spender", "trust_tier": "analyst", "budget_usd": 0.0000001,
                                                         "max_tool_rounds": 5, "model_role": "orchestrator"},
                                               "text": "spend"})
    from services.llm.types import Usage

    fake_llm.script = lambda req: ProviderResponse(content="thinking", finish_reason="tool_calls", usage=Usage(500, 50),
                                                   tool_calls=[tc("list_tools", {}, len(req.messages))])
    res = await runner.run_agent("spender", "go", principal=ANALYST)
    assert res["stopped"] and res["stopped"].startswith("budget") and "[partial answer" in res["answer"]


async def test_hitl_interrupt_then_resume_from_checkpoint(pack, fake_llm):
    from datetime import datetime, timezone

    from db.platform_models import Schedule

    pack.add(Schedule(schedule_id="s1", name="s1", slug="s1", cron="0 * * * *", target_kind="pipeline", target="x",
                      next_run_at=datetime.now(timezone.utc)))
    pack.commit()

    def op(req):
        if not _tool_msgs(req):
            return ProviderResponse(content="", finish_reason="tool_calls",
                                    tool_calls=[tc("schedule_pause", {"schedule_id": "s1"})])
        return ProviderResponse(content="Paused s1.", finish_reason="stop")

    fake_llm.script = op
    res = await runner.run_agent("ops_operator", "pause s1", principal=OPERATOR, thread_id="thr-hitl")
    assert res["interrupt"] and res["interrupt"][0]["tool"] == "schedule_pause"
    pack.expire_all()
    assert pack.get(Schedule, "s1").is_active is True  # nothing happened before approval
    res2 = await runner.resume_agent("ops_operator", "thr-hitl", {"approved": True, "approval_token": res["interrupt"][0]["approval_token"]}, principal=OPERATOR)
    pack.expire_all()
    assert pack.get(Schedule, "s1").is_active is False and "Paused" in res2["answer"]


async def test_register_agent_cycle_checks_every_write(pack, fake_llm):
    import uuid

    from db.platform_models import Connection, SourceItem

    pack.add(Connection(connection_id="c-reg", connector_type="crawl", category="source", name="r", slug="c-reg",
                        config={}, secrets={}))
    pack.flush()
    pack.add(SourceItem(item_id=str(uuid.uuid4()), connection_id="c-reg", connector_type="crawl", stream="s",
                        external_id="x", kind="article", url="https://lab.example/team", content_hash="h",
                        text="Our new lab Nova Research is led by Ada Example, formerly of DeepMind."))
    pack.commit()
    good = {"op": "add_entity", "args": {"id": "lab:nova_research", "kind": "lab", "name": "Nova Research"},
            "evidence": [{"url": "https://lab.example/team", "quote": "Our new lab Nova Research is led by Ada Example"}],
            "rationale": "new lab led by DeepMind alumna"}
    bad = {"op": "add_entity", "args": {"id": "lab:fake", "kind": "lab", "name": "Fake Lab"},
           "evidence": [{"url": "https://lab.example/team", "quote": "Fake Lab raised $1bn"}], "rationale": "x"}

    def reg(req):
        n = len(_tool_msgs(req))
        if n == 0:
            return ProviderResponse(content="", finish_reason="tool_calls",
                                    tool_calls=[tc("action_register_write", good, 0), tc("action_register_write", bad, 1)])
        return ProviderResponse(content="Added Nova Research; rejected Fake Lab (quote not found).", finish_reason="stop")

    fake_llm.script = reg
    res = await runner.run_agent("register_agent", "daily cycle", principal=OPERATOR)
    pack.expire_all()
    outcomes = {(c.args.get("id"), c.outcome) for c in pack.query(RegisterChangelog).filter(
        RegisterChangelog.actor.like("agent:register_agent%")).all()}
    assert ("lab:nova_research", "applied") in outcomes and ("lab:fake", "rejected") in outcomes
    assert res["tool_calls"] == 2
