"""``core`` (11): control tools, always visible, no evidence."""

from __future__ import annotations

import ast
import math
import operator
from typing import Any, Literal

from pydantic import Field

from db.base import SessionLocal
from services.agents_v2.tools.base import TOOLS, Req, ToolContext, ToolError, ToolResult, load_all, tool
from services.evidence import store as evidence

C = dict(family="core", tier="core")


class PlanItem(Req):
    id: str | None = Field(default=None, max_length=64, description="Stable short id, e.g. 'size_gap'. Needed to patch with merge=true.")
    step: str | None = Field(default=None, max_length=160, description="Short outcome, 5-10 words.")
    status: Literal["pending", "in_progress", "completed", "skipped", "blocked", "done"] | None = None
    note: str | None = Field(default=None, max_length=300, description="Required for skipped or blocked: why.")


class PlanReq(Req):
    explanation: str | None = Field(default=None, max_length=500, description="Optional: why the plan changed.")
    plan: list[PlanItem] | None = Field(default=None, max_length=12, description="The steps, in order. Exactly one "
                                        "in_progress while work remains.")
    merge: bool = Field(default=False, description="true: patch steps by id and keep the rest; false: replace the plan.")
    steps: list[dict[str, Any]] | None = Field(default=None, description="Deprecated alias of plan.")


@tool("update_plan", request=PlanReq, description="Record or update the step plan for this task: steps with status "
      "pending | in_progress | completed | skipped | blocked (skipped/blocked need a note). Use before gathering on "
      "multi-step work and after each step; keep one step in_progress. Not for storing findings (cite evidence).", **C)
def update_plan(ctx: ToolContext, req: PlanReq):
    from services.agents_v2 import planning

    items = req.plan if req.plan is not None else (req.steps or [])
    try:
        plan = planning.apply_update(ctx.plan, items, merge=req.merge)
    except planning.PlanError as exc:
        raise ToolError(str(exc), code="invalid_plan", retry="change_request")
    ctx.plan = plan
    return ToolResult(data={"steps": planning.legacy_steps(plan), "plan": plan, "status": planning.status(plan),
                            "summary": planning.summary(plan), **({"explanation": req.explanation} if req.explanation else {})},
                      provenance=ctx.prov("harness"))


class GoalCriterion(Req):
    text: str = Field(max_length=300)
    met: bool = False
    ev_ids: list[str] = Field(default_factory=list, max_length=12, description="Retained evidence ids showing it is met.")


class GoalReq(Req):
    status: Literal["complete", "blocked", "active"] = Field(description="complete: every criterion met with evidence; "
        "blocked: an unresolvable blocker; active: propose done-when criteria for a goal that has none.")
    summary: str = Field(default="", max_length=2000)
    criteria: list[GoalCriterion] = Field(default_factory=list, max_length=8)
    blocker: str | None = Field(default=None, max_length=500, description="For blocked: what blocks it and what would unblock it.")


class GetGoalReq(Req):
    pass


@tool("get_goal", request=GetGoalReq, description="Read this conversation's goal: objective, done-when criteria, "
      "status and turn/cost budget used.", mcp=False, **C)
def get_goal(ctx: ToolContext, req: GetGoalReq):
    from services.agents_v2 import goals

    return ToolResult(data={"goal": goals.get(ctx.thread_id)}, provenance=ctx.prov("harness"))


@tool("update_goal", request=GoalReq, description="Close or refine the active goal. complete only when every "
      "done-when criterion is met and cites retained ev- ids; blocked only for a blocker your tools cannot resolve; "
      "active to propose criteria when the goal has none. You cannot create, pause or clear a goal.", mcp=False, **C)
def update_goal(ctx: ToolContext, req: GoalReq):
    from services.agents_v2 import goals

    try:
        out = goals.update_from_agent(ctx.thread_id, status=req.status, summary=req.summary,
                                      criteria=[c.model_dump() for c in req.criteria], evidence_seen=ctx.evidence_seen,
                                      blocker=req.blocker, agent_id=ctx.agent_id)
    except goals.GoalError as exc:
        raise ToolError(str(exc), code="invalid_goal_update", retry="change_request")
    return ToolResult(data={"goal": {k: v for k, v in out.items() if k != "result"}, "result": out["result"]},
                      provenance=ctx.prov("harness"))


class LoadToolReq(Req):
    tools: list[str] = Field(max_length=12)


@tool("load_tool", request=LoadToolReq, description="Load deferred tools by wire name so they become callable this "
      "run. Use list_tools first to find names; do not load tools you will not call.", **C)
def load_tool(ctx: ToolContext, req: LoadToolReq):
    from services.agents_v2 import tiers

    load_all()
    ok, denied = [], []
    for name in req.tools:
        spec = TOOLS.get(name)
        if spec is None or not tiers.allowed(ctx.tier, spec, drafts=ctx.drafts):
            denied.append(name)
        else:
            ctx.loaded.add(name)
            ok.append(name)
    return ToolResult(data={"loaded": ok, "denied": denied}, provenance=ctx.prov("harness"))


class ListToolsReq(Req):
    family: str | None = None
    query: str | None = None


@tool("list_tools", request=ListToolsReq, description="List tool names and one-line descriptions, optionally by family "
      "or keyword. Use before load_tool; it does not run anything.", **C)
def list_tools(ctx: ToolContext, req: ListToolsReq):
    from services.agents_v2 import tiers

    load_all()
    rows = [s for s in TOOLS.values() if tiers.allowed(ctx.tier, s, drafts=ctx.drafts)
            and (not req.family or s.family == req.family or s.name.startswith(req.family.replace(".", "_")))
            and (not req.query or req.query.lower() in (s.name + s.description).lower())]
    return ToolResult(data=[{"name": s.name, "family": s.family, "about": s.description[:120]} for s in rows],
                      provenance=ctx.prov("harness"))


class SkillReq(Req):
    skill_id: str


@tool("load_skill", request=SkillReq, description="Load a skill (markdown procedure) and preload the tools it requires. "
      "Use when a task matches a skill name; not a substitute for reading evidence.", **C)
def load_skill(ctx: ToolContext, req: SkillReq):
    from services.config.store import ConfigNotFound, ConfigView

    with SessionLocal() as db:
        try:
            body = ConfigView(db=db, pack=ctx.pack).body("skill", req.skill_id)
        except ConfigNotFound:
            raise ToolError(f"unknown skill {req.skill_id}", code="no_data", retry="change_request")
    req_tools = body["front"].get("requires_tools", [])
    load_tool(ctx, LoadToolReq(tools=req_tools))
    return ToolResult(data={"skill": req.skill_id, "instructions": body["text"], "tools": req_tools},
                      provenance=ctx.prov("skill registry"))


class EvidenceReq(Req):
    ev_id: str = Field(pattern=r"^ev-(?:[0-9a-f]{64}|[0-9a-f]{8})$")
    path: str | None = Field(default=None, description='Path inside the retained value. Tool-result data is under output.*, not data.* or value.*.')


@tool("evidence", request=EvidenceReq, description="Read one evidence row (quote, number, tool result) by ev- id, "
      "optionally a field path. Use to check a value before citing it; not for searching.", **C)
def evidence_tool(ctx: ToolContext, req: EvidenceReq):
    with SessionLocal() as db:
        ev = evidence.get(db, req.ev_id)
        if ev is None or not evidence.visible(ev, ctx.as_of):
            raise ToolError(f"{req.ev_id} not visible as of {ctx.as_of.date()}", code="not_visible_as_of", retry="never")
        data = evidence.resolve_ref(db, f"prev:{req.ev_id}.{req.path}") if req.path else evidence.serialise(ev)
    return ToolResult(data=data, provenance=ctx.prov("evidence store", available_at=ev.available_at))


class CiteReq(Req):
    ev_ids: list[str] = Field(max_length=40)


@tool("compose_citations", request=CiteReq, description="Render numbered, dated footnotes for ev- ids (code renders; "
      "unknown ids are dropped). Writers use this; never type URLs or dates yourself.", **C)
def compose_citations(ctx: ToolContext, req: CiteReq):
    from services.evidence.render import render_footnotes

    with SessionLocal() as db:
        out = render_footnotes(db, "\n".join(f"[{e}]" for e in req.ev_ids))
    return ToolResult(data={"footnotes": out["footnotes"], "dropped": out["stripped"]}, provenance=ctx.prov("renderer"))


class TaskReq(Req):
    structured: bool = False
    mode: Literal['investigate', 'verify'] = Field(default='investigate', description='Investigate can retrieve sources; verify independently audits supplied evidence only, with no discovery or filesystem tools. Supply complete bounded evidence payloads for verify.')
    agent_id: str
    brief: str = Field(max_length=4000)
    evidence_pack: list[str] = Field(default_factory=list, max_length=60)


@tool("task", request=TaskReq, description="Delegate a bounded sub-task to a sub-agent with a brief and an evidence "
      "pack; structured=true validates findings, contradictions, missing inputs and proposed actions. Never approves or executes proposed actions.", evidence=True, private_evidence_output=True, **C)
async def task(ctx: ToolContext, req: TaskReq):
    from services.agents_v2 import spec as spec_mod
    from services.agents_v2 import tiers
    from services.agents_v2.runner import run_agent

    try:
        target = spec_mod.load(req.agent_id, ctx.pack)
    except KeyError:
        raise ToolError(f"unknown agent {req.agent_id}", code="invalid_args", retry="change_request")
    if not tiers.at_most(target.trust_tier, ctx.tier):
        raise ToolError(f"agent {req.agent_id} ({target.trust_tier}) outranks the caller ({ctx.tier})",
                        code="denied", retry="never")
    if ctx.depth >= 2:
        raise ToolError('Specialist delegation depth exhausted', code='denied', retry='never')
    if ctx.agent_id:
        parent = spec_mod.load(ctx.agent_id, ctx.pack)
        if req.agent_id not in parent.subagents:
            raise ToolError('This specialist is not configured for the supervising agent', code='denied', retry='change_request')
    for identifier in req.evidence_pack:
        from services.agents_v2.scope import evidence as check_evidence
        check_evidence(ctx, identifier)
    from services.agents_v2 import delegation
    brief = req.brief + ('\n\n'+delegation.instruction() if req.structured or req.mode == 'verify' else '')
    if req.evidence_pack:
        brief += delegation.evidence_handoff(ctx, req.evidence_pack)
    res = await run_agent(req.agent_id, brief, principal=ctx.principal, clock=ctx.clock,
                          parent_run=ctx.run_id, evidence_pack=req.evidence_pack, depth=ctx.depth + 1,
                          structured_output=req.structured or req.mode == 'verify', verification_only=req.mode == 'verify', pack=ctx.pack)
    if req.structured or req.mode == 'verify':
        parsed, identifiers = delegation.validate(ctx, res['answer'])
        return ToolResult(data={'agent': req.agent_id, 'run_id': res['run_id'], 'mode': req.mode,
            'structured': parsed.model_dump(mode='json'), 'abstained': res.get('abstained'),
            'stopped': res.get('stopped')}, inputs=list(dict.fromkeys([*req.evidence_pack, *identifiers])),
            summary={'agent': req.agent_id, 'run_id': res['run_id'], 'status': parsed.status,
                'finding_count': len(parsed.findings), 'missing_input_count': len(parsed.missing_inputs),
                'summary': parsed.summary[:1000]}, provenance=ctx.prov(f'agent:{req.agent_id}'))
    return ToolResult(data={"agent": req.agent_id, "answer": res["answer"], "ev_ids": res["ev_ids"],
                            "abstained": res.get("abstained")}, provenance=ctx.prov(f"agent:{req.agent_id}"))


class AskReq(Req):
    question: str = Field(max_length=500)
    options: list[str] = Field(default_factory=list, max_length=6)


@tool("ask_user", request=AskReq, description="Ask the user a clarifying question and pause (interrupt). Use only when "
      "the request is ambiguous in a way that changes the answer.", hitl=False, **C)
def ask_user(ctx: ToolContext, req: AskReq):
    from langgraph.types import interrupt

    answer = interrupt({"type": "ask_user", "question": req.question, "options": req.options})
    return ToolResult(data={"answer": answer}, provenance=ctx.prov("user"))


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FN = {"abs": abs, "min": min, "max": max, "round": round, "sqrt": math.sqrt, "log": math.log, "exp": math.exp}


def safe_eval(expr: str, values: dict[str, float]) -> float:
    def ev(n: ast.AST) -> float:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name) and n.id in values:
            return float(values[n.id])
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FN:
            return _FN[n.func.id](*[ev(a) for a in n.args])
        raise ToolError(f"unsupported expression element {ast.dump(n)[:60]}", code="invalid_args",
                        retry="change_request")

    return ev(ast.parse(expr, mode="eval"))


class CalcReq(Req):
    expression: str = Field(max_length=300)
    values: dict[str, Any] = Field(default_factory=dict)


@tool("calc", request=CalcReq, description="Exact arithmetic over named values (which may be prev:ev-… references). "
      "Use instead of mental math for any number you will cite; no I/O.", evidence=True, **C)
def calc(ctx: ToolContext, req: CalcReq):
    vals = {k: float(v) for k, v in req.values.items()}
    return ToolResult(data={"value": safe_eval(req.expression, vals), "expression": req.expression},
                      provenance=ctx.prov("calc", method="python ast"))
