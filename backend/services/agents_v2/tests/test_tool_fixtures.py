"""Per-tool contract tests (TOOLS §6): every tool has an offline fixture call that either succeeds or fails with a
typed ToolError (network is blocked), and every as-of-aware data tool refuses a future start (``not_visible_as_of``).
"""

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from services.agents_v2.dispatcher import DATE_FIELDS
from services.agents_v2.policy import invoke
from services.agents_v2.tools.base import ToolContext, ToolError, load_all
from services.auth import Principal
from services.workflow.clock import Clock
from tests.helpers import seed_profiles

OPERATOR = Principal(user_id="op", role="operator")
AS_OF = datetime(2026, 6, 1, tzinfo=timezone.utc)

OVERRIDES: dict[str, dict[str, Any]] = {
    "bg_spawn": {"kind": "tool", "target": "no_such_tool"},
    "task": {"agent_id": "no_such_agent", "brief": "x"},
    "pack_create": {"name": "fixture_pack"},
    "calc": {"expression": "1 + 2"},
    "web_visit": {"url": "https://example.invalid/page"},
    "mcp_call": {"category": "code", "tool": "x"},
    "connector_test": {"source_config": {"connector_type": "rss", "config": {"feeds": ["https://example.invalid/f"]}}},
    "evidence": {"ev_id": "ev-00000000"},
    "workflow_run": {"preset": "frontier/frontier.events"},
}


def _synth(schema: dict[str, Any], defs: dict[str, Any], name: str = "") -> Any:
    if "$ref" in schema:
        return _synth(defs[schema["$ref"].split("/")[-1]], defs, name)
    if "anyOf" in schema:
        opts = [s for s in schema["anyOf"] if s.get("type") != "null"]
        return _synth(opts[0], defs, name) if opts else None
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    t = schema.get("type")
    if t == "string":
        return "2026-01-01" if name in DATE_FIELDS else "x"
    if t == "integer":
        return int(schema.get("minimum", schema.get("exclusiveMinimum", 0) + 1))
    if t == "number":
        return float(schema.get("minimum", schema.get("exclusiveMinimum", 0) + 0.5))
    if t == "boolean":
        return False
    if t == "array":
        return []
    if t == "object":
        props = schema.get("properties", {})
        return {k: _synth(props[k], defs, k) for k in schema.get("required", [])}
    return "x"


def fixture_args(spec) -> dict[str, Any]:
    schema = spec.request.model_json_schema()
    args = _synth(schema, schema.get("$defs", {}))
    return {**args, **OVERRIDES.get(spec.name, {})}


@pytest.fixture
def profiles(db, monkeypatch):
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    seed_profiles(db)
    yield db


@pytest.mark.parametrize("name", sorted(load_all()))
async def test_every_tool_has_an_offline_fixture_call(name, profiles, no_network):
    spec = load_all()[name]
    ctx = ToolContext(clock=Clock.replay(AS_OF), principal=OPERATOR, surface="route", tier="operator",
                      mcp_categories=frozenset({"code"}))
    try:
        out = await invoke(name, fixture_args(spec), ctx)
    except ToolError as exc:
        assert exc.code, f"{name}: ToolError without a code: {exc}"
        return
    assert isinstance(out, dict) and ("data" in out or "offloaded" in out) and "provenance" in out


AS_OF_TOOLS = sorted(n for n, s in load_all().items()
                     if s.as_of_aware and {"start", "since", "event_date", "date"} & set(s.request.model_fields))


def test_as_of_tool_list_is_not_empty():
    assert {"data_market_prices"} <= set(AS_OF_TOOLS)


@pytest.mark.parametrize("name", AS_OF_TOOLS)
async def test_data_tools_refuse_future_windows(name, profiles, no_network):
    spec = load_all()[name]
    args = fixture_args(spec)
    future = (AS_OF + timedelta(days=30)).date().isoformat()
    for f in ("start", "since", "event_date", "date"):
        if f in spec.request.model_fields:
            args[f] = future
    ctx = ToolContext(clock=Clock.replay(AS_OF), principal=OPERATOR, surface="route", tier="operator")
    with pytest.raises(ToolError) as e:
        await invoke(name, args, ctx)
    assert e.value.code == "not_visible_as_of"
