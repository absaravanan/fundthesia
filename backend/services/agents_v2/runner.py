"""Build and run agents: ``create_agent`` + the gateway chat model + tools from the operation registry (filtered by
trust tier) + the middleware stack + the file mounts + the Postgres checkpointer (HITL interrupts resume from it).

    res = await run_agent("orchestrator", "Why was insight X flagged?", principal=p)
    res = await resume_agent(thread_id, {"approved": True}, principal=p)

Per spec: ``config_drafts`` opens draft-only config writes and a writable ``/packs/`` mount (pack_builder); ``mcp``
binds MCP server categories; ``memory`` adds as-of lessons (writers by default) and the user's preferences to the
turn. A paused agent (circuit breaker) does not run. Every answer goes through the never-fabricate lint.

Also wires the agent runtime into the workflow engine (agent blocks), background tasks (tool/agent kinds, run as the
spawning principal) and the idle wake-up handler.
"""

from __future__ import annotations

import contextlib
import json
import re
import uuid
from dataclasses import replace
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from infra.workspace import principal_scoped
from services.agents_v2 import spec as spec_mod
from services.agents_v2.configuration import pinned_configuration
from services.agents_v2.middleware import EV, AgentRun, ProgressiveToolsMiddleware, stack
from services.agents_v2.operations import tools_for
from services.agents_v2.tools.base import ToolContext
from services.auth import SYSTEM, Principal
from services.background.notifier import serialized_turn
from services.llm.gateway import resolve_for
from services.llm.lc import GatewayChatModel
from services.workflow.clock import Clock

_CHECKPOINTER: Any = None
_RUNS: dict[str, AgentRun] = {}


class AgentPaused(RuntimeError):
    pass


def set_checkpointer(cp: Any) -> None:
    global _CHECKPOINTER
    _CHECKPOINTER = cp


@contextlib.asynccontextmanager
async def _checkpointer():
    if _CHECKPOINTER is not None:
        yield _CHECKPOINTER
        return
    from services.workflow.engine import postgres_checkpointer

    async with postgres_checkpointer() as cp:
        yield cp


def build(spec: spec_mod.AgentSpec, *, principal: Principal, clock: Clock, run_id: str, thread_id: str,
          checkpointer: Any, structured_output: bool = False, depth: int = 0, evidence_pack: list[str] | None = None, pack: str | None = None,
          verification_only: bool = False):
    from services.workspaces.runtime import default_pack
    pack = pack or (spec.pack if spec.pack != "_global" else default_pack())
    tier = spec.trust_tier
    acting = principal.as_agent(spec.id)
    ctx = ToolContext(clock=clock, principal=acting, run_id=run_id, thread_id=thread_id, agent_id=spec.id, tier=tier,
                      pack=pack, surface="tool", depth=depth, drafts=spec.config_drafts, mcp_categories=frozenset(spec.mcp))
    from db.base import SessionLocal
    from services.config.store import ConfigView
    with SessionLocal() as db:
        settings = resolve_for(spec.model_role, view=ConfigView(db, pack), block_llm=spec.llm, tier=tier)
    model = GatewayChatModel(profile=settings.profile, prompt_ref=spec.prompt_ref, resolved=settings, tier=tier,
                             ref={"run_id": run_id, "agent": spec.id, "workflow": f"agent:{spec.id}"})
    tools = [] if tier == "reader" or verification_only else tools_for(ctx, always=set(spec.tools))
    run = AgentRun(run_id=run_id, agent_id=spec.id, thread_id=thread_id, budget_usd=spec.budget_usd,
                   max_rounds=min([r for r in (settings.max_tool_rounds, spec.max_tool_rounds) if r] or [0]),
                   clock=clock, tier=tier,
                   rubric=spec.rubric)
    from services.agents_v2 import planning
    overrides = planning.workspace_overrides()
    run.planning = "off" if verification_only else spec.planning_mode
    if run.planning == "required" and overrides.get("required_planning") is False:
        run.planning = "optional"
    if run.planning == "off":
        run.hooks = []
    elif spec.hooks is not None:
        run.hooks = list(spec.hooks)
    else:
        from services.agents_v2 import hooks as hooks_mod
        run.hooks = hooks_mod.defaults(run.planning, has_goal_tools=tier in ("analyst", "operator"))
    run.nudge_limit = spec.plan_nudge_limit if overrides.get("plan_nudge_limit") is None else int(overrides["plan_nudge_limit"])
    ctx.evidence_seen = run.ev_ids  # update_goal checks cited ids against what this run retained
    _RUNS[thread_id] = run
    for sk in ([] if verification_only else spec.skills):
        with contextlib.suppress(Exception):
            from db.base import SessionLocal
            from services.agents_v2.tools.core import LoadToolReq, load_tool
            from services.config.store import ConfigView

            with SessionLocal() as db:
                body = ConfigView(db=db, pack=pack).body("skill", sk)
            load_tool(ctx, LoadToolReq(tools=body["front"].get("requires_tools", [])))
    extra = [] if verification_only else [ProgressiveToolsMiddleware(ctx, spec.tools, run)]
    if tier != "reader" and not verification_only:
        from services.files.mounts import middleware_for

        fs = middleware_for(tier=tier, as_of=clock.as_of, author=acting.actor, packs=None if spec.config_drafts
                            else [pack, "_global"], writable_packs=spec.config_drafts)
        if fs is not None:
            extra.append(fs)
    from services.agents_v2.portfolio_guidance import instructions
    system = (spec.system or f"You are {spec.id}.") + instructions(spec, ctx)
    system += planning.instructions(run.planning, goals=tier in ("analyst", "operator") and not verification_only)
    if verification_only:
        system += ('\nAssignment mode: evidence-only independent verification. This overrides ordinary discovery workflows. '
            'You have no retrieval, filesystem or action tools. Audit only the supplied retained evidence and proposed claims. '
            'Do not require a recorded PM thesis when reviewing a proposed research hypothesis. '
            'Identify numerical, scope, timing and interpretation errors; cite supplied evidence IDs. '
            'An omitted clause is a missing input, not permission to invent it. Return the SpecialistResult now, '
            'with at most five findings, five contradictions and five missing inputs. Completion means this bounded audit is complete, '
            'not that issuer coverage or investment conviction is complete.')
    if spec.subagents:
        roster = []
        for identifier in spec.subagents:
            target = spec_mod.load(identifier, pack)
            roster.append({'agent_id': target.id, 'role': target.system[:350], 'trust_tier': target.trust_tier})
        system += '\nConfigured specialist roster (use these exact task.agent_id values):\n' + json.dumps(roster)
    response_format = None
    if structured_output:
        from langchain.agents.structured_output import ToolStrategy

        from services.agents_v2.delegation import SpecialistResult
        response_format = ToolStrategy(SpecialistResult)
    agent = create_agent(model=model, tools=tools, system_prompt=system, response_format=response_format,
                         middleware=stack(run, interrupt_on=spec.interrupt_on or None, preload_ev=evidence_pack,
                                          extra=extra, ctx=ctx),
                         checkpointer=checkpointer, name=spec.id)
    return agent, run, ctx


def memory_context(spec: spec_mod.AgentSpec, *, principal: Principal, clock: Clock) -> str:
    """Lessons (episodic, as-of) for writers / ``memory: [lessons]``; preferences for ``memory: [preferences]``."""
    from services.agents_v2 import memory

    parts = []
    if "lessons" in spec.memory or spec.trust_tier == "writer":
        with contextlib.suppress(Exception):
            parts.append(memory.lessons_block(as_of=clock.as_of))
    if "preferences" in spec.memory:
        with contextlib.suppress(Exception):
            parts.append(memory.prefs_block(principal.user_id))
    return "\n\n".join(p for p in parts if p)


def lint_answer(res: dict[str, Any], *, actor: str) -> dict[str, Any]:
    """Never-fabricate lint: an answer may not claim a result of a background task that has not finished."""
    from db.base import SessionLocal
    from services import audit
    from services.background import notifier

    with SessionLocal() as db:
        problems = notifier.fabrication_lint(db, res.get("answer") or "")
        if problems:
            audit.record(db, actor=actor, action="lint:never_fabricate", target=res.get("thread_id"),
                         detail={"problems": problems, "run_id": res.get("run_id")}, outcome="denied")
            db.commit()
    if problems:
        res = {**res, "lint": problems,
               "answer": f"{res['answer']}\n\n[never-fabricate lint: {'; '.join(problems)}. Wait for the "
                         f"task-notification before reporting a result.]"}
    return res


def _result(state: dict, run: AgentRun, thread_id: str, run_id: str) -> dict[str, Any]:
    msgs = state.get("messages", [])
    interrupts = state.get("__interrupt__")
    last = next((m for m in reversed(msgs) if isinstance(m, AIMessage)), None)
    structured = state.get("structured_response")
    answer = structured.model_dump_json() if structured is not None else (str(last.content) if last else "")
    # Resolve numeric references only from the actual checked renderer output,
    # never from model-invented footnotes. Chat can then open the exact evidence.
    for message in reversed(msgs):
        if isinstance(message, ToolMessage) and message.name == 'compose_citations':
            try:
                payload = json.loads(str(message.content))
                footnotes = (payload.get('data') or {}).get('footnotes') or []
                mapping = {str(index): EV.findall(note)[0] for index, note in enumerate(footnotes, 1)
                    if len(EV.findall(note)) == 1 and EV.findall(note)[0] in run.ev_ids}
                answer = re.sub(r'\[(\d+)\]', lambda match, mapping=mapping: '['+mapping[match[1]]+']' if match[1] in mapping else match[0], answer)
            except (TypeError, ValueError):
                pass
            break
    cited = [e for e in dict.fromkeys(EV.findall(answer)) if e in run.ev_ids]
    return {"thread_id": thread_id, "run_id": run_id, "answer": answer, "ev_ids": cited,
            "research_validation": run.research_validation,
            "source_evidence_ids": sorted(run.ev_ids),
            "answer_model": last.response_metadata.get("model") if last else None,
            "answer_call_id": last.response_metadata.get("call_id") if last else None,
            "abstained": bool(last and last.response_metadata.get("abstain")), "stopped": run.stopped,
            "interrupt": [i.value for i in interrupts] if interrupts else None,
            "tool_calls": sum(len(m.tool_calls) for m in msgs if isinstance(m, AIMessage)),
            **plan_fields(state.get("plan") if state.get("plan") is not None else run.plan, run)}


def plan_fields(plan: list | None, run: AgentRun) -> dict[str, Any]:
    from services.agents_v2 import planning

    plan = list(plan or [])
    return {"plan": plan or None, "plan_status": planning.status(plan), "plan_nudges": run.nudges,
            "plan_hooks": run.nudge_log or None, "goal_turn": run.goal_id_at_start}


async def validate_checkpoint_sources(agent, thread_id, ctx):
    """Do not send withdrawn retained tool contents back to a model on resume."""
    from langchain_core.messages import ToolMessage

    from db.base import SessionLocal
    from services.agents_v2.scope import evidence as check_evidence
    state = await agent.aget_state({'configurable': {'thread_id': thread_id}})
    identifiers = {identifier for message in state.values.get('messages', []) if isinstance(message, ToolMessage)
        for identifier in EV.findall(str(message.content))}
    if len(identifiers) > 2000:
        raise PermissionError('Retained conversation evidence exceeds its current access bound')
    with SessionLocal() as db:
        for identifier in identifiers:
            check_evidence(ctx, identifier, db=db)
    return identifiers


def _paused_result(agent_id: str, thread_id: str, run_id: str) -> dict[str, Any]:
    from services.agents_v2 import memory

    st = memory.agent_state(agent_id)
    return {"thread_id": thread_id, "run_id": run_id, "answer": "", "ev_ids": [], "abstained": True,
            "stopped": f"paused: {st.get('reason', 'circuit breaker')}", "interrupt": None, "tool_calls": 0}


@principal_scoped
@serialized_turn
@pinned_configuration()
async def run_agent(agent_id: str, message: str, *, principal: Principal = SYSTEM, clock: Clock | None = None,
                    thread_id: str | None = None, pack: str | None = None, evidence_pack: list[str] | None = None,
                    parent_run: str | None = None, depth: int = 0, budget_usd: float | None = None,
                    automatic: bool = False, structured_output: bool = False, callbacks: list | None = None,
                    verification_only: bool = False, goal: dict[str, Any] | None = None,
                    goal_loop: bool = True) -> dict[str, Any]:
    """``goal``: set a caller goal on the thread ({objective, done_when?, checks?, max_turns?, budget_usd?}).
    ``goal_loop``: keep taking turns while the thread goal stays active (chat passes False and runs each continuation
    as its own visible chat turn)."""
    from db.base import SessionLocal
    from services.agents_v2 import memory
    from services.background import notifier

    if depth > 2:
        raise RuntimeError("sub-agent nesting too deep")
    from services.workspaces.runtime import default_pack
    pack = pack or default_pack()
    spec = spec_mod.load(agent_id, pack)
    if budget_usd is not None:
        spec = replace(spec, budget_usd=min(spec.budget_usd, max(0.0, budget_usd)))
    clock = clock or Clock.live()
    thread_id = thread_id or f"thr_{uuid.uuid4().hex[:12]}"
    run_id = f"{parent_run}:{agent_id}:{uuid.uuid4().hex[:8]}" if parent_run else f"agr_{uuid.uuid4().hex[:12]}"
    from services.auth.threads import authorize_thread
    with SessionLocal() as db:
        from services.workspaces import ensure_frontier
        # Preserve standalone/internal legacy entrypoints which predate bootstrap.
        if principal.workspace_id == "frontier":
            ensure_frontier(db)
        authorize_thread(db, thread_id, principal, create=True)
        db.commit()
    if memory.is_paused(agent_id):
        return _paused_result(agent_id, thread_id, run_id)
    if not automatic:
        notifier.reset_wakeups(thread_id)
    with SessionLocal() as db:
        notifier.set_busy(db, thread_id, True, agent_id=agent_id, user_id=principal.user_id)
        db.commit()
    from services.agents_v2 import goals
    if goal is not None:
        goals.set_goal(thread_id, goal.get("objective", ""), done_when=goal.get("done_when"), checks=goal.get("checks"),
                       max_turns=min(int(goal.get("max_turns") or spec.goal_turn_limit), spec.goal_turn_limit),
                       budget_usd=goal.get("budget_usd"), set_by="caller", user_id=principal.user_id, agent_id=agent_id)
    try:
        async with _checkpointer() as cp:
            content = message if not evidence_pack else f"{message}\n\nEvidence pack: {', '.join(evidence_pack)}"
            mem = memory_context(spec, principal=principal, clock=clock)
            if mem:
                content = f"{mem}\n\n{content}"
            kw = dict(principal=principal, clock=clock, thread_id=thread_id, checkpointer=cp, evidence_pack=evidence_pack,
                      pack=pack, depth=depth, structured_output=structured_output or verification_only,
                      verification_only=verification_only, callbacks=callbacks)
            res = await _turn(spec, content, run_id=run_id, **kw)
            turns = [res]
            while goal_loop and not verification_only:
                step = goals.after_turn(thread_id, res)
                if not step:
                    break
                res = {**res, "goal": step["goal"]}
                turns[-1] = res
                if not step["continue"]:
                    break
                res = await _turn(spec, step["message"], run_id=f"{run_id}:g{len(turns)}", **kw)
                turns.append(res)
            final = _merge_turns(turns) if len(turns) > 1 else turns[0]
            if "goal" not in final:
                final["goal"] = goals.get(thread_id)
            return final
    finally:
        with SessionLocal() as db:
            notifier.set_busy(db, thread_id, False)
            db.commit()


async def _turn(spec, content: str, *, principal, clock, thread_id, run_id, checkpointer, evidence_pack, pack, depth,
                structured_output, verification_only, callbacks) -> dict[str, Any]:
    agent, run, ctx = build(spec, principal=principal, clock=clock, run_id=run_id, thread_id=thread_id,
                            checkpointer=checkpointer, evidence_pack=evidence_pack, pack=pack, depth=depth,
                            structured_output=structured_output, verification_only=verification_only)
    run.ev_ids.update(await validate_checkpoint_sources(agent, thread_id, ctx))
    state = await agent.ainvoke({"messages": [HumanMessage(content=content)]},
                                config={"configurable": {"thread_id": thread_id}, "recursion_limit": max(80, (run.max_rounds + 2) * 24),
                                        "callbacks": callbacks or []})
    return lint_answer(_result(state, run, thread_id, run_id), actor=principal.as_agent(spec.id).actor)


def _merge_turns(turns: list[dict[str, Any]]) -> dict[str, Any]:
    """One result for a multi-turn goal run: the last answer, every turn's evidence and tool calls."""
    last = dict(turns[-1])
    last["ev_ids"] = list(dict.fromkeys(e for t in turns for e in t.get("ev_ids") or []))
    last["source_evidence_ids"] = sorted({e for t in turns for e in t.get("source_evidence_ids") or []})
    last["tool_calls"] = sum(int(t.get("tool_calls") or 0) for t in turns)
    last["plan_nudges"] = sum(int(t.get("plan_nudges") or 0) for t in turns)
    last["goal_turns"] = [{"run_id": t["run_id"], "answer": (t.get("answer") or "")[:600], "stopped": t.get("stopped"),
                           "plan_status": t.get("plan_status")} for t in turns]
    last["run_id"] = turns[0]["run_id"]
    return last


@principal_scoped
@serialized_turn
@pinned_configuration(resume=True)
async def resume_agent(agent_id: str, thread_id: str, resume: Any, *, principal: Principal = SYSTEM,
                       clock: Clock | None = None, pack: str | None = None, run_id: str | None = None,
                       callbacks: list | None = None) -> dict[str, Any]:
    from services.agents_v2 import memory

    # A paused agent returns no checkpoint state and does not inspect _RUNS.
    # HTTP entrypoints still authorize the thread before reaching this branch.
    if memory.is_paused(agent_id):
        return _paused_result(agent_id, thread_id, run_id or f"agr_{uuid.uuid4().hex[:12]}")
    from services.workspaces.runtime import default_pack
    pack = pack or default_pack()
    spec = spec_mod.load(agent_id, pack)
    from db.base import SessionLocal
    from services.auth.threads import authorize_thread
    with SessionLocal() as db:
        authorize_thread(db, thread_id, principal)
        db.commit()
    prev = _RUNS.get(thread_id)
    run_id = run_id or (prev.run_id if prev else f"agr_{uuid.uuid4().hex[:12]}")
    async with _checkpointer() as cp:
        agent, run, ctx = build(spec, principal=principal, clock=clock or (prev.clock if prev else Clock.live()),
                              run_id=run_id, thread_id=thread_id, checkpointer=cp, pack=pack)
        if prev:
            run.ev_ids |= prev.ev_ids
        run.ev_ids.update(await validate_checkpoint_sources(agent, thread_id, ctx))
        state = await agent.ainvoke(Command(resume=resume), config={"configurable": {"thread_id": thread_id},
                                                                     "recursion_limit": max(80, (run.max_rounds + 2) * 24), "callbacks": callbacks or []})
        from services.agents_v2 import goals
        return {**lint_answer(_result(state, run, thread_id, run_id), actor=principal.as_agent(agent_id).actor),
                "goal": goals.get(thread_id)}


# ---------------------------------------------------------------------------
# Wiring into the workflow engine and background tasks
# ---------------------------------------------------------------------------


async def _agent_block(ctx, inp):
    """An ``agent`` block: the step's LangGraph node runs an agent; output must be JSON (validated by the step)."""
    import json

    agent_id = ctx.impl.get("agent")
    res = await run_agent(agent_id, f"Input:\n{json.dumps(inp, default=str)[:20000]}", clock=ctx.clock,
                          parent_run=ctx.run_id, pack=ctx.view.pack)
    try:
        return json.loads(res["answer"])
    except json.JSONDecodeError:
        return {"answer": res["answer"], "ev_ids": res["ev_ids"]}


async def _bg_tool(task) -> dict[str, Any]:
    """A ``tool`` task runs through the policy layer as the stored principal at the stored tier (surface ``bg``):
    tier and role are re-checked, and a tool that needs approval fails instead of running unapproved."""
    from services.agents_v2.policy import invoke
    from services.background.runner import principal_of, user_args
    from services.workspaces.runtime import default_pack

    p, tier = principal_of(task)
    ctx = ToolContext(clock=Clock.from_dict(task.args.get("__clock__") or {}), principal=p, surface="bg", tier=tier, thread_id=task.thread_id,
                      run_id=f"bg:{task.id}", pack=task.args.get("__pack__") or default_pack())
    from services.llm.budget import step_budget

    cap = task.args.get("__budget_usd__")
    with step_budget(2.0 if cap is None else cap, label=f"background {task.id}"):
        out = await invoke(task.target, user_args(task), ctx)
    return {"summary": f"{task.target} done" + (f" → {out.get('ev_id')}" if out.get("ev_id") else ""), "result": out}


async def _bg_agent(task) -> dict[str, Any]:
    """An ``agent`` task runs as the spawning principal (``as_agent``), never as SYSTEM."""
    from services.agents_v2 import tiers
    from services.background.runner import BackgroundError, principal_of, user_args
    from services.workspaces.runtime import default_pack

    p, tier = principal_of(task)
    pack = task.args.get("__pack__") or default_pack()
    target = spec_mod.load(task.target, pack)
    if not tiers.at_most(target.trust_tier, tier):
        raise BackgroundError(f"agent {task.target} ({target.trust_tier}) outranks the spawning tier {tier}")
    res = await run_agent(task.target, user_args(task).get("brief", ""), principal=p, thread_id=None, pack=pack,
                          budget_usd=task.args.get("__budget_usd__"), clock=Clock.from_dict(task.args.get("__clock__") or {}))
    return {"summary": (res["answer"] or res.get("stopped") or "")[:600], "result": res,
            "failed": str(res.get("stopped") or "").startswith("paused")}


async def _wake(thread_id: str, notes: list[str]) -> Any:
    """Idle wake-up: one agent turn on the thread with the notifications; the answer goes through the lint."""
    from db.background_models import ThreadActivity
    from db.base import SessionLocal

    with SessionLocal() as db:
        ta = db.get(ThreadActivity, thread_id)
    if ta is None or not ta.agent_id:
        return None
    from services.auth.service import execution_principal
    from services.auth.threads import ThreadAccessDenied, authorize_thread

    p = execution_principal()
    if p.user_id != ta.user_id:
        raise ThreadAccessDenied("thread wake-up belongs to another user")
    with SessionLocal() as db:
        binding = authorize_thread(db, thread_id, p)
        pack = (binding.execution or {}).get("pack")
    return await run_agent(ta.agent_id, "\n".join(notes), principal=p, thread_id=thread_id, automatic=True, pack=pack,
                           goal_loop=False)


def install() -> None:
    from services.background.runner import EXECUTORS, WAKE_HANDLER
    from services.workflow import blocks
    from services.workflow.preset import AGENT_BLOCK_RUNNER

    AGENT_BLOCK_RUNNER["run"] = _agent_block
    EXECUTORS["tool"] = _bg_tool
    EXECUTORS["agent"] = _bg_agent
    WAKE_HANDLER["run"] = _wake
    blocks.install()
    from services.agents_v2 import register_ops  # noqa: F401 - registers the register agent's jobs + outbox handlers


install()
