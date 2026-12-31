"""YAML presets compiled to LangGraph graphs (HARNESS §3.2, v3 Blocks).

    name: toy
    clock: {mode: live, window_days: 1}
    caps: {max_fan_out: 50, budget_usd: 1.0}
    steps:
      - {id: fetch, block: toy.fetch}
      - {id: score, block: toy.score, input_from: fetch, fan_out: true}
      - {id: report, block: toy.report, input_from: score}

* ``depends_on`` / ``input_from`` define edges; a step with several predecessors waits for all.
* ``fan_out: true`` maps the step over its (list) input with ``Send``; ``caps.max_fan_out`` truncates.
* Every run is checkpointed (thread_id = run_id): a killed run resumes from its last superstep.
* Block resolution enforces the v3 hard limits: untrusted-text blocks always run as tool-less readers;
  infrastructure blocks are deterministic only.
"""

from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from services.llm.types import Abstain
from services.workflow.step import StepSpec, get_step

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------


@dataclass
class PresetStep:
    id: str
    block: str
    depends_on: list[str] = field(default_factory=list)
    input_from: list[str] = field(default_factory=list)
    fan_out: bool = False
    params: dict[str, Any] = field(default_factory=dict)
    critical: bool | None = None

    @property
    def preds(self) -> list[str]:
        return list(dict.fromkeys(self.depends_on + self.input_from))


@dataclass
class Preset:
    name: str
    pack: str
    version: int
    steps: list[PresetStep]
    caps: dict[str, Any] = field(default_factory=dict)
    clock: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    schedule: str | None = None

    @property
    def ref(self) -> str:
        return f"{self.pack}/{self.name}@{self.version}"

    def step(self, sid: str) -> PresetStep:
        return next(s for s in self.steps if s.id == sid)


def _as_list(v: Any) -> list[str]:
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v)


def from_body(body: dict[str, Any], *, pack: str, version: int = 0) -> Preset:
    steps = [PresetStep(id=s["id"], block=s.get("block") or s["id"], depends_on=_as_list(s.get("depends_on")),
                        input_from=_as_list(s.get("input_from")), fan_out=bool(s.get("fan_out")),
                        params=s.get("params") or {}, critical=s.get("critical")) for s in body["steps"]]
    p = Preset(name=body["name"], pack=pack, version=version, steps=steps, caps=body.get("caps") or {},
               clock=body.get("clock") or {}, description=body.get("description", ""), schedule=body.get("schedule"))
    validate(p)
    return p


def load(view: Any, key: str) -> Preset:
    row = view.get("preset", key)
    return from_body(row.body, pack=row.pack, version=row.version)


class PresetError(ValueError):
    pass


def validate(p: Preset) -> None:
    ids = {s.id for s in p.steps}
    for s in p.steps:
        for d in s.preds:
            if d not in ids:
                raise PresetError(f"step {s.id}: unknown predecessor {d}")
    # cycle check (Kahn)
    indeg = {s.id: len(s.preds) for s in p.steps}
    succ: dict[str, list[str]] = {s.id: [] for s in p.steps}
    for s in p.steps:
        for d in s.preds:
            succ[d].append(s.id)
    queue = [k for k, v in indeg.items() if v == 0]
    seen = 0
    while queue:
        n = queue.pop()
        seen += 1
        for m in succ[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                queue.append(m)
    if seen != len(p.steps):
        raise PresetError("preset has a cycle")
    check_guardrails(p)


# Guardrail (v3 hard limit): config can add an agent to verification, never remove the code checks.
SENSITIVE_BLOCKS = {"insights.alert", "insights.send"}
REQUIRED_UPSTREAM = ("insights.verify", "insights.publish_gate")


def ancestors(p: Preset, sid: str) -> set[str]:
    seen: set[str] = set()
    stack = list(p.step(sid).preds)
    while stack:
        n = stack.pop()
        if n not in seen:
            seen.add(n)
            stack.extend(p.step(n).preds)
    return seen


def check_guardrails(p: Preset) -> None:
    for s in p.steps:
        if s.block in SENSITIVE_BLOCKS:
            upstream_blocks = {p.step(a).block for a in ancestors(p, s.id)}
            missing = [b for b in REQUIRED_UPSTREAM if b not in upstream_blocks]
            if missing:
                raise PresetError(f"step {s.id} ({s.block}) needs {', '.join(missing)} upstream: verification "
                                  "cannot be removed by config")


def topo_order(p: Preset) -> list[str]:
    done: list[str] = []
    remaining = list(p.steps)
    while remaining:
        for s in list(remaining):
            if all(d in done for d in s.preds):
                done.append(s.id)
                remaining.remove(s)
    return done


# ---------------------------------------------------------------------------
# Block resolution (v3 hard limits live here, not in pack config)
# ---------------------------------------------------------------------------


@dataclass
class ResolvedBlock:
    block: str
    kind: str
    spec: StepSpec | None
    body: dict[str, Any] | None
    fallback: str | None = None
    mode: str | None = None
    forced: str | None = None  # why the policy layer overrode impl.kind


AGENT_BLOCK_RUNNER: dict[str, Callable] = {}  # filled by agents_v2 (M5): {"run": async fn(ctx, inp) -> Any}
COMPILED_BLOCK_RUNNER: dict[str, Callable] = {}  # filled by blocks (M7): compile-mode executor


def resolve_block(view: Any, ps: PresetStep) -> ResolvedBlock:
    body = view.body("block", ps.block) if view is not None and view.has("block", ps.block) else None
    try:
        registered = get_step(ps.block)
    except KeyError:
        registered = None
    if registered and registered.deterministic_only and body is not None:
        impl = body["impl"]
        if impl.get("kind") != "deterministic" or impl.get("fn", ps.block) != ps.block or impl.get("fallback") or impl.get("mode"):
            raise PresetError(f"block {ps.block}: registered financial checks cannot be replaced or bypassed")
    if body is None:
        spec = get_step(ps.block)
        return ResolvedBlock(block=ps.block, kind=spec.kind, spec=spec, body=None)
    impl = body["impl"]
    if impl.get("fallback"):
        prefix, _, name = impl['fallback'].partition(':')
        fallback_spec = get_step(name or prefix)
        if fallback_spec.deterministic_only:
            raise PresetError(f"block {ps.block}: financial checks must be explicit steps, not cached fallback outputs")
    kind = impl["kind"]
    forced = None
    if body.get("infrastructure") and kind != "deterministic":
        raise PresetError(f"block {ps.block}: infrastructure blocks cannot be {kind}")
    if body.get("reads_untrusted") and kind == "agent":
        kind, forced = "llm", "reads_untrusted: forced to a tool-less reader"
    fn_name = impl.get("fn") or (ps.block if kind != "agent" else None)
    spec = get_step(fn_name) if fn_name else None
    if spec and spec.deterministic_only and (kind != "deterministic" or impl.get("fallback") or impl.get("mode")):
        raise PresetError(f"block {ps.block}: financial implementation requires deterministic execution without fallback")
    if kind == "agent" and spec is None:
        spec = StepSpec(name=ps.block, fn=_agent_block, kind="agent", input=body.get("input"),
                        output=body.get("output"))
    return ResolvedBlock(block=ps.block, kind=kind, spec=spec, body=body, fallback=impl.get("fallback"),
                         mode=impl.get("mode"), forced=forced)


async def _agent_block(ctx: Any, inp: Any) -> Any:
    runner = AGENT_BLOCK_RUNNER.get("run")
    if runner is None:
        raise RuntimeError("agent blocks need the agent runtime (services.agents_v2) to be loaded")
    return await runner(ctx, inp)


# ---------------------------------------------------------------------------
# State and reducers
# ---------------------------------------------------------------------------


def encode(value: Any) -> Any:
    """State must be serialisable by the checkpointer: Abstain → dict, pydantic → dict."""
    if isinstance(value, Abstain):
        return {"__abstain__": value.reason, "detail": value.detail, "degraded": value.degraded}
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [encode(v) for v in value]
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    return value


def decode(value: Any) -> Any:
    if isinstance(value, dict) and "__abstain__" in value:
        return Abstain(value["__abstain__"], value.get("detail", ""), value.get("degraded", False))
    return value


def is_abstained(value: Any) -> bool:
    return isinstance(value, dict) and "__abstain__" in value


def merge_outputs(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(left or {})
    for k, v in (right or {}).items():
        if isinstance(v, dict) and "__fan__" in v:
            cur = out.get(k)
            lst = list(cur) if isinstance(cur, list) else []
            lst.append(v)
            out[k] = lst
        elif isinstance(v, dict) and v.get("__fan_empty__"):
            out[k] = []
        else:
            out[k] = v
    return out


class RunState(TypedDict, total=False):
    outputs: Annotated[dict[str, Any], merge_outputs]
    log: Annotated[list[dict[str, Any]], operator.add]
    fan_item: Any
    fan_index: int
    fan_empty: bool


def step_output(state_outputs: dict[str, Any], sid: str, *, fan: bool) -> Any:
    v = state_outputs.get(sid)
    if fan:
        parts = sorted(v or [], key=lambda p: p["__fan__"])
        return [p["v"] for p in parts if not is_abstained(p["v"])]
    return None if is_abstained(v) else v


# ---------------------------------------------------------------------------
# Compilation
# ---------------------------------------------------------------------------

NodeFactory = Callable[[PresetStep, Preset], Callable]


def compile_graph(p: Preset, make_node: NodeFactory, checkpointer: Any = None):
    """Build the LangGraph graph. ``make_node(step, preset)`` returns the async node function."""
    g = StateGraph(RunState)
    succ: dict[str, list[str]] = {s.id: [] for s in p.steps}
    for s in p.steps:
        for d in s.preds:
            succ[d].append(s.id)
    max_fan = int(p.caps.get("max_fan_out", 200))

    for s in p.steps:
        g.add_node(s.id, make_node(s, p))
        target = s.id
        if s.fan_out:
            dispatch = f"{s.id}__dispatch"
            g.add_node(dispatch, _noop)
            g.add_conditional_edges(dispatch, _fan_router(s, p, max_fan), [s.id])
            target = dispatch
        preds = s.preds
        if not preds:
            g.add_edge(START, target)
        elif len(preds) == 1:
            g.add_edge(preds[0], target)
        else:
            g.add_edge(preds, target)
    for s in p.steps:
        if not succ[s.id]:
            g.add_edge(s.id, END)
    return g.compile(checkpointer=checkpointer)


async def _noop(state: RunState) -> dict:
    return {}


def gather_input(state_outputs: dict[str, Any], ps: PresetStep, p: Preset) -> Any:
    if not ps.input_from:
        return None
    vals = {src: step_output(state_outputs, src, fan=p.step(src).fan_out) for src in ps.input_from}
    return vals[ps.input_from[0]] if len(vals) == 1 else vals


def _fan_router(ps: PresetStep, p: Preset, max_fan: int):
    def route(state: RunState):
        inp = gather_input(state.get("outputs") or {}, ps, p)
        items = list(inp or []) if not isinstance(inp, dict) else list(inp.items())
        if len(items) > max_fan:
            items = items[:max_fan]
        if not items:
            return [Send(ps.id, {"fan_empty": True})]
        return [Send(ps.id, {"fan_item": encode(x), "fan_index": i}) for i, x in enumerate(items)]

    return route


def fan_input_count(state_outputs: dict[str, Any], ps: PresetStep, p: Preset) -> tuple[int, int]:
    inp = gather_input(state_outputs, ps, p)
    n = len(inp or [])
    return n, min(n, int(p.caps.get("max_fan_out", 200)))


def mermaid(p: Preset, status: dict[str, str] | None = None) -> str:
    """Graph for the run viewer, coloured by step status."""
    lines = ["flowchart LR"]
    for s in p.steps:
        label = s.id + (" ⇉" if s.fan_out else "")
        lines.append(f'  {s.id}["{label}"]')
        for d in s.preds:
            lines.append(f"  {d} --> {s.id}")
    colours = {"succeeded": "#2e7d32", "running": "#1565c0", "failed": "#c62828", "abstained": "#ef6c00",
               "skipped": "#757575"}
    for sid, st in (status or {}).items():
        if st in colours:
            lines.append(f"  style {sid} fill:{colours[st]},color:#fff")
    return "\n".join(lines)
