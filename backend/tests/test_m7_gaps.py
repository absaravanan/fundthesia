"""M7 done-when checks (IMPLEMENTATION_PLAN §12) and MCP out, offline with scripted models:

* pack_builder creates the "EV battery supply chain" pack end to end in shadow, through /packs/ drafts, with no
  code change;
* a background backfill reports back into a chat thread through a real agent run (idle wake-up);
* a broken crawl source is repaired through a draft (step failure → repair hook → scripted pack_builder);
* the planner is an operation and validates with the production untrusted-block set;
* the MCP server serves read-only operations with the envelope, cap_rows, deny-prefix, host guard and token auth.
"""

import json
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select

import settings
from db.config_models import ConfigObject
from services.agents_v2 import runner
from services.agents_v2.operations import call_as
from services.agents_v2.tools.base import ToolError
from services.auth import Principal, create_user, issue_token
from services.config import store
from services.config.import_export import import_pack
from services.llm.providers import ProviderResponse
from tests.helpers import put, seed_profiles

ANALYST = Principal(user_id="u1", role="analyst", audiences=("investment",))
OPERATOR = Principal(user_id="op", role="operator", audiences=("ops",))
EV_DIR = settings.PACKS_DIR / "ev_batteries"


@pytest.fixture
def world(db, monkeypatch):
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    seed_profiles(db)
    import_pack(db, settings.PACKS_DIR / "frontier")
    db.commit()
    runner.set_checkpointer(InMemorySaver())
    _clean_store()
    yield db
    runner.set_checkpointer(None)
    _clean_store()


def _clean_store():
    import psycopg

    from services.agents_v2 import memory
    from services.workflow.engine import _pg_url

    with memory.postgres_store():
        pass
    with psycopg.connect(_pg_url(), autocommit=True) as conn:
        conn.execute("delete from store")


def tc(name, args, i=0):
    return {"id": f"call_{name}_{i}", "name": name, "args": args}


def tool_msgs(req):
    return [m for m in req.messages if m["role"] == "tool"]


@pytest.fixture
def offline_checks(monkeypatch):
    """Connector check() without the network: feeds/index URLs on example hosts pass, the old link_pattern fails."""
    from infra.connectors import runtime
    from infra.connectors.base import CheckResult

    async def fake_check(ctype, config, secrets):
        if config.get("link_pattern") == "/broken/":
            return CheckResult(ok=False, message="index has no links matching link_pattern")
        return CheckResult(ok=True, message=f"{ctype}: 3 entries previewed")

    monkeypatch.setattr(runtime, "check_config", fake_check)


# ---------------------------------------------------------------------------
# pack_builder → EV battery pack in shadow
# ---------------------------------------------------------------------------


def _ev_files() -> dict[str, str]:
    out = {}
    for p in sorted(EV_DIR.rglob("*")):
        if p.is_file():
            rel = p.relative_to(EV_DIR).as_posix()
            out["/packs/ev_batteries/" + ("pack.yaml" if rel == "_pack.yaml" else rel)] = p.read_text()
    return out


async def test_pack_builder_creates_ev_battery_pack_in_shadow_without_code_change(world, fake_llm, offline_checks):
    assert not (EV_DIR / "pack.yaml").exists()  # an example, not a seed: boot never imports it
    files = _ev_files()
    frontier_before = {(r.kind, r.key, r.version) for r in store.list_objects(world, "frontier")}

    def builder(req):
        n = len(tool_msgs(req))
        if n == 0:
            return ProviderResponse(content="", finish_reason="tool_calls", tool_calls=[
                tc("pack_create", {"name": "ev_batteries", "title": "EV battery supply chain"})])
        if n == 1:
            return ProviderResponse(content="", finish_reason="tool_calls", tool_calls=[
                tc("write_file", {"file_path": path, "content": text}, i) for i, (path, text) in enumerate(files.items())])
        if n == 1 + len(files):
            srcs = [t for p, t in files.items() if "/sources/" in p]
            import yaml

            calls = [tc("connector_test", {"source_config": {k: v for k, v in yaml.safe_load(t).items()
                                                             if k in ("connector_type", "config")}}, i)
                     for i, t in enumerate(srcs)]
            return ProviderResponse(content="", finish_reason="tool_calls",
                                    tool_calls=[*calls, tc("config_test", {"pack": "ev_batteries", "sample": 5}, 9)])
        return ProviderResponse(content="Drafted the ev_batteries pack (entity types, entities, sources, insight types,"
                                        " exposure, alert rule); sources check out. Ready for your approval to "
                                        "publish to shadow.", finish_reason="stop")

    fake_llm.script = builder
    res = await runner.run_agent("pack_builder", "Track the EV battery supply chain", principal=ANALYST)
    assert "approval" in res["answer"] and res["tool_calls"] == 1 + len(files) + 3
    world.expire_all()
    drafts = world.execute(select(ConfigObject).where(ConfigObject.pack == "ev_batteries",
                                                      ConfigObject.status == "draft")).scalars().all()
    kinds = {d.kind for d in drafts}
    assert {"pack", "entity_type", "entity", "source", "insight_type", "exposure", "alert_rule"} <= kinds
    assert all(d.author == "agent:pack_builder@user:u1" for d in drafts)
    tested = [d for d in drafts if (d.eval_result or {}).get("dry_run")]
    assert tested and all(d.eval_result["dry_run"]["ok"] for d in tested if d.kind == "source")
    # the agent cannot publish; an operator approves and publishes to shadow
    latest = {}
    for d in drafts:
        if d.version >= latest.get((d.kind, d.key), (0, None))[0]:
            latest[(d.kind, d.key)] = (d.version, d.id)
    ids = [i for _, i in latest.values()]
    with pytest.raises(ToolError):
        await call_as("route", "config_publish", {"draft_ids": ids, "mode": "shadow"}, ANALYST, tier="analyst",
                      approved=True)
    out = (await call_as("route", "config_publish", {"draft_ids": ids, "mode": "shadow"}, OPERATOR, tier="operator",
                         approved=True))["data"]
    assert len(out["published"]) == len(ids) and not out["blocked"]
    world.expire_all()
    shadow = store.list_objects(world, "ev_batteries", status="shadow")
    assert {r.kind for r in shadow} == kinds and not store.list_objects(world, "ev_batteries", status="active")
    assert {(r.kind, r.key, r.version) for r in store.list_objects(world, "frontier")} == frontier_before


# ---------------------------------------------------------------------------
# background backfill → chat thread (real agent wake-up)
# ---------------------------------------------------------------------------


async def test_background_backfill_reports_back_into_the_chat_thread(world, fake_llm, monkeypatch):
    from db.background_models import TaskNotification
    from services.background import runner as bg

    create_user(world, user_id="op", email="op@x", role="operator", audiences=["ops"])
    world.commit()
    real_execute = bg.execute
    started = []

    async def hold(task_id):  # let the turn end first, so the result arrives on an idle thread
        started.append(task_id)
        return {}

    monkeypatch.setattr(bg, "execute", hold)
    monkeypatch.setitem(bg.WAKE_HANDLER, "run", runner._wake)  # the real agent wake-up (another test swaps it)
    seen = []

    def ops(req):
        last_user = next(m for m in reversed(req.messages) if m["role"] == "user")["content"]
        seen.append(last_user)
        if "<task-notification" in last_user:
            tid = last_user.split('task_id="')[1].split('"')[0]
            status = last_user.split('status="')[1].split('"')[0]
            return ProviderResponse(content=f"Backfill update: task {tid} {status}. {last_user.splitlines()[1][:120]}",
                                    finish_reason="stop")
        if not tool_msgs(req):
            return ProviderResponse(content="", finish_reason="tool_calls", tool_calls=[
                tc("bg_spawn", {"kind": "workflow", "target": "frontier/frontier.events",
                                "args": {"params": {"skip_sync": True}}, "label": "backfill"})])
        tid = json.loads(tool_msgs(req)[-1]["content"])["data"]["task_id"]
        return ProviderResponse(content=f"Started the backfill as {tid}; I will report when it finishes.",
                                finish_reason="stop")

    fake_llm.script = ops
    first = await runner.run_agent("ops_operator", "Backfill the frontier events for today", principal=OPERATOR,
                                   thread_id="thr-chat")
    assert started and "will report" in first["answer"] and not first.get("lint")
    from infra.workspace import workspace_scope
    with workspace_scope("frontier", "op"):
        out = await real_execute(started[0])  # the worker retains the initiating actor
    assert out["status"] in ("succeeded", "failed")
    world.expire_all()
    n = world.execute(select(TaskNotification).where(TaskNotification.thread_id == "thr-chat")).scalars().one()
    assert n.delivered_via == "wake_up" and n.delivered_at is not None
    assert any("<task-notification" in s for s in seen)
    state = await runner._CHECKPOINTER.aget_tuple({"configurable": {"thread_id": "thr-chat"}})
    msgs = state.checkpoint["channel_values"]["messages"]
    assert f"task {started[0]} {out['status']}" in str(msgs[-1].content)  # the report landed in the same thread
    assert "Started the backfill" in " ".join(str(m.content) for m in msgs)  # earlier turn restored


# ---------------------------------------------------------------------------
# repair: a broken crawl source is fixed through a draft
# ---------------------------------------------------------------------------


async def test_broken_crawl_source_is_repaired_through_a_draft(world, fake_llm, offline_checks):
    from services.agents_v2 import memory
    from services.workflow.clock import Clock
    from services.workflow.step import StepContext, StepSpec, run_step

    put(world, "frontier", "source", "anthropic_news", {
        "id": "anthropic_news", "connector_type": "crawl", "entity": "lab:anthropic",
        "config": {"index_urls": ["https://www.anthropic.com/news"], "link_pattern": "/broken/"}})
    active_before = store.get_active(world, "frontier", "source", "anthropic_news").version
    fixed = {"id": "anthropic_news", "connector_type": "crawl", "entity": "lab:anthropic",
             "config": {"index_urls": ["https://www.anthropic.com/news"], "link_pattern": "/news/[^/]+$",
                        "max_new_pages_per_run": 20}}
    prompts = []
    fake_llm.script = lambda req: (prompts.append(" ".join(m["content"] or "" for m in req.messages
                                                                     if m["role"] == "user")),
                                   ProviderResponse(content=json.dumps(fixed), finish_reason="stop"))[1]

    async def crawl(ctx, inp):
        raise RuntimeError("crawl: 0 links matched link_pattern '/broken/' on https://www.anthropic.com/news")

    view = store.ConfigView(db=world, pack="frontier")
    block = view.body("block", "sources.crawl_lab_news")
    ctx = StepContext(run_id="run_t", workflow="frontier/x", step_id="crawl", clock=Clock.live(), view=view,
                      spec=StepSpec(name="sources.crawl_lab_news", fn=crawl), block=block)
    out, attempts, err = await run_step(ctx.spec, ctx, None)
    assert err and "0 links matched" in err  # the step still abstains; repair never changes the outcome
    rep = ctx.notes["repair"][0]
    assert rep["repair"] == "frontier/source/anthropic_news" and rep["draft_id"]
    assert "0 links matched" in prompts[0]
    world.expire_all()
    d = world.get(ConfigObject, rep["draft_id"])
    assert d.status == "draft" and d.author == "agent:pack_builder" and d.body["config"]["link_pattern"] == "/news/[^/]+$"
    dr = d.eval_result["dry_run"]
    assert dr["before"]["ok"] is False and dr["after"]["ok"] is True and dr["fixed"] is True
    assert store.get_active(world, "frontier", "source", "anthropic_news").version == active_before  # live unchanged
    ctx2 = StepContext(run_id="run_t2", workflow="frontier/x", step_id="crawl", clock=Clock.live(), view=view,
                       spec=ctx.spec, block=block)
    await run_step(ctx2.spec, ctx2, None)
    assert ctx2.notes["repair"][0]["skipped"]  # one repair per object per day
    memory.kv_delete(("repairs",), "frontier/source/anthropic_news")


async def test_schema_drift_triggers_repair_of_the_block(world, fake_llm):
    from services.workflow.clock import Clock
    from services.workflow.step import StepContext, StepSpec, run_step

    put(world, "frontier", "block", "x.mapper", {"block": "x.mapper", "impl": {"kind": "deterministic", "mode": "repair"},
                                                 "output_schema": {"type": "object", "required": ["title"]}})
    fake_llm.script = lambda req: json.dumps({"block": "x.mapper", "impl": {"kind": "deterministic", "mode": "repair"},
                                              "output_schema": {"type": "object", "required": ["headline"]}})
    view = store.ConfigView(db=world, pack="frontier")

    async def mapper(ctx, inp):
        return {"headline": "the site renamed its field"}

    ctx = StepContext(run_id="r", workflow="w", step_id="map", clock=Clock.live(), view=view,
                      spec=StepSpec(name="x.mapper", fn=mapper), block=view.body("block", "x.mapper"))
    out, _, err = await run_step(ctx.spec, ctx, None)
    assert err.startswith("schema drift") and getattr(out, "reason", "") == "schema_drift"
    assert ctx.notes["repair"][0]["draft_id"]


# ---------------------------------------------------------------------------
# planner: operation + production validation
# ---------------------------------------------------------------------------


async def test_planner_operation_runs_a_valid_plan_and_rejects_untrusted_agent_blocks(world, fake_llm):
    from services.workflow import planner

    plan = {"name": "adhoc_plan", "steps": [{"id": "a", "block": "core.passthrough"}]}
    fake_llm.script = lambda req: json.dumps(plan)
    out = (await call_as("route", "workflow_plan_run", {"goal": "sanity", "save_as": "adhoc_saved"}, OPERATOR,
                         tier="operator", approved=True))["data"]
    assert out["status"] == "succeeded" and out["run_id"] and out["draft_id"]
    assert world.get(ConfigObject, out["draft_id"]).status == "draft"
    put(world, "frontier", "block", "dd.page_agent", {"block": "dd.page_agent", "reads_untrusted": True,
                                                      "impl": {"kind": "agent", "agent": "frontier_analyst"}})
    fake_llm.script = lambda req: json.dumps({"name": "bad", "steps": [{"id": "r", "block": "dd.page_agent"}]})
    with pytest.raises(ToolError, match="hard limit"):
        await call_as("route", "workflow_plan_run", {"goal": "read pages with tools"}, OPERATOR, tier="operator",
                      approved=True)
    view = store.ConfigView(db=world, pack="frontier")
    assert "dd.page_agent" in planner.untrusted_blocks(view) and "insights.extract" in planner.untrusted_blocks(view)
    assert "planner.plan_and_run" not in {c["block"] for c in planner.catalog()}
    assert planner.validate({"name": "n", "steps": [{"id": "p", "block": "planner.plan_and_run"}]})


# ---------------------------------------------------------------------------
# MCP out
# ---------------------------------------------------------------------------


async def test_mcp_call_path_envelope_deny_prefix_and_cap_rows(world):
    import mcp_server

    out = await mcp_server.call("kg_positions", {}, ANALYST)
    assert set(out) >= {"ok", "data", "coverage_gaps", "as_of", "evidence_ids"} and out["ok"]
    denied = await mcp_server.call("config_publish", {"draft_ids": []}, OPERATOR)
    assert denied["ok"] is False and denied["code"] == "denied"
    assert not any(s.name.startswith(mcp_server.DENY_PREFIXES) for s in mcp_server.exposed())
    assert all(s.read_only for s in mcp_server.exposed())
    env = mcp_server.envelope({"data": [{"ev": f"ev-{i:08x}"} for i in range(120)], "ev_id": "ev-ffffffff"},
                              as_of="2026-11-14T00:00:00+00:00", cap_rows=50)
    assert len(env["data"]) == 50 and "cap_rows" in env["coverage_gaps"][0]["reason"]
    assert env["evidence_ids"][0] == "ev-ffffffff" and len(env["evidence_ids"]) == 51
    from db.config_models import AuditLog

    assert world.execute(select(AuditLog).where(AuditLog.surface == "mcp")).scalars().all()  # one policy layer: MCP calls are audited


def test_mcp_http_guard_auth_and_tool_call(world, monkeypatch):
    from starlette.testclient import TestClient

    import mcp_server

    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "testserver,localhost")
    create_user(world, user_id="u1", email="u1@x", role="analyst", audiences=["investment"])
    issue_token(world, "u1", token="t-mcp")
    world.commit()
    app = mcp_server.build_app()
    hdr = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    with TestClient(app) as client:
        assert client.post("/mcp/", json=body, headers=hdr).status_code == 401
        assert client.post("/mcp/", json=body, headers={**hdr, "Authorization": "Bearer t-mcp",
                                                        "Host": "evil.example"}).status_code == 421
        assert client.post("/mcp/", json=body, headers={**hdr, "Authorization": "Bearer t-mcp",
                                                        "Origin": "https://evil.example"}).status_code == 403
        r = client.post("/mcp/", json=body, headers={**hdr, "Authorization": "Bearer t-mcp"})
        assert r.status_code == 200, r.text
        tools = {t["name"]: t for t in r.json()["result"]["tools"]}
        assert "kg_positions" in tools and "config_publish" not in tools and "bg_spawn" not in tools
        assert tools["kg_positions"]["annotations"]["readOnlyHint"] is True
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "kg_positions", "arguments": {}}}
        r = client.post("/mcp/", json=call, headers={**hdr, "Authorization": "Bearer t-mcp"})
        env = json.loads(r.json()["result"]["content"][0]["text"])
        assert env["ok"] is True and "as_of" in env and "evidence_ids" in env


def test_compose_has_mcp_service():
    compose = Path(__file__).resolve().parents[2] / "docker-compose.yaml"
    assert 'command: ["python", "mcp_server.py"]' in compose.read_text()


@pytest.mark.parametrize("cap", [0, -1, True, "many", 1.5])
async def test_mcp_invalid_row_cap_returns_error_envelope(cap):
    import mcp_server

    result = await mcp_server.call("kg_positions", {"cap_rows": cap}, ANALYST)
    assert result["ok"] is False and result["code"] == "invalid_args"


def test_mcp_caps_nested_lists():
    import mcp_server

    result = mcp_server.envelope({"data": {"outer": {"rows": [{"values": list(range(10))}] * 10}}},
                                 as_of="2026-01-01T00:00:00Z", cap_rows=2)
    rows = result["data"]["outer"]["rows"]
    assert len(rows) == 2 and all(len(row["values"]) == 2 for row in rows)
    assert result["coverage_gaps"]
