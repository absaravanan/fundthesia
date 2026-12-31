"""The agent middleware stack, in v3 order (order matters for cache hits):

1 Clock → 2 Budget → 3 LoopGuard → 4 BackgroundTask → 5 Evidence → 6 Offload → 7 Compaction → 8 CacheControl →
9 Rubric → 9b Planning → 10 HumanInTheLoop → 11 HandleToolErrors.

``after_agent`` hooks run in reverse list order, so Planning's stop hooks run before the Rubric grader (no grading of a
half-done answer) and Evidence's final-answer checks run last.

Most hard rules are also enforced below the agent (dispatcher, policy layer, gateway), so a misconfigured stack
cannot weaken them; the middleware makes them visible to the loop and stops it early.
"""

from __future__ import annotations

import json
import re
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain.agents.middleware.types import OmitFromInput
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from sqlalchemy import func, or_, select

from db.base import SessionLocal
from db.llm_models import LLMCall

EV = re.compile(r"ev-(?:[0-9a-f]{64}|[0-9a-f]{8})(?![0-9a-f])")


class AgentRun:
    """Per-run state shared by the layers (rebuilt on resume; durable facts live in the DB)."""

    def __init__(self, *, run_id: str, agent_id: str, thread_id: str | None, budget_usd: float, max_rounds: int,
                 clock, tier: str, rubric: str | None = None):
        self.run_id, self.agent_id, self.thread_id = run_id, agent_id, thread_id
        self.budget_usd, self.max_rounds, self.clock, self.tier = budget_usd, max_rounds, clock, tier
        self.rounds = 0
        self.ev_ids: set[str] = set()
        self.stopped: str | None = None
        self.rubric = rubric
        self.revisions = 0
        self.research_validation = None
        self.research_required = False
        self.delegation_required = False
        # planning / goals (PlanningMiddleware)
        self.planning = "optional"  # off | optional | required
        self.hooks: list[str] = []
        self.nudge_limit = 2
        self.stale_rounds = 4
        self.plan: list[dict] = []
        self.goal: dict | None = None
        self.goal_id_at_start: str | None = None  # the goal this turn worked on (for turn/cost accounting)
        self.nudges = 0
        self.nudge_log: list[dict] = []
        self.goal_nudged = False
        self.research_gate_nudged = False
        self.last_plan_round = 0
        self.last_stale_reminder = 0


class ProgressiveToolsMiddleware(AgentMiddleware):
    """Keep deferred schemas out of the model until the existing loader enables them."""
    def __init__(self, ctx, always, run=None):
        self.ctx, self.always, self.run = ctx, set(always), run

    async def awrap_model_call(self, request, handler):
        from services.agents_v2.tiers import visible
        from services.agents_v2.tools.base import TOOLS

        selected = []
        # Delegation checkpoint: declared by the thread goal (``checks: [delegation]``), never inferred from the
        # wording of the user message (AGENTS.md).
        deep_goal = bool(self.run and self.run.delegation_required and self.ctx.depth == 0)
        reads = sum(len(self.ctx.calls.get(name, [])) for name in ('data_filings_text', 'data_filings_search'))
        delegate_now = deep_goal and reads >= 4 and not self.ctx.calls.get('task')
        for item in request.tools:
            name = item.get('function', {}).get('name') if isinstance(item, dict) else getattr(item, 'name', None)
            if delegate_now and isinstance(name, str) and (name.startswith('data_') or name in ('evidence', 'read_file', 'grep', 'ls')):
                continue
            spec = TOOLS.get(name)
            if spec is None or visible(self.ctx.tier, spec, self.ctx.loaded, self.always, drafts=self.ctx.drafts):
                selected.append(item)
        messages = request.messages
        if delegate_now:
            messages = [*messages, SystemMessage(content='Research delegation checkpoint: source context is established. '
                'Delegate the bounded checks the goal requires to the configured specialist roster now, '
                'using retained evidence packs. Specialists can investigate missing source clauses. '
                'Do not complete all source reading yourself before delegating. Further broad reads resume after delegation.')]
        return await handler(request.override(tools=selected, messages=messages))


def _partial(messages: list) -> str:
    last_ai = next((m for m in reversed(messages) if isinstance(m, AIMessage) and m.content), None)
    found = sorted({e for m in messages if isinstance(m, ToolMessage) for e in EV.findall(str(m.content))})
    return (str(last_ai.content)[:1500] if last_ai else "") + (
        f" Evidence gathered: {', '.join(found[:20])}" if found else "")


def _run_cost(run_id: str) -> float:
    with SessionLocal() as db:
        return float(db.execute(select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0))
                                .where(or_(LLMCall.run_id == run_id, LLMCall.run_id.startswith(run_id + ':', autoescape=True)))).scalar_one())


class ClockMiddleware(AgentMiddleware):
    """1. State the clock once; dates in tool arguments are clamped by the dispatcher."""

    def __init__(self, run: AgentRun):
        self.run = run

    def before_model(self, state, runtime):
        if any(isinstance(m, SystemMessage) and "Clock:" in str(m.content) for m in state["messages"]):
            return None
        mode = "replay" if self.run.clock.is_replay else "live"
        return {"messages": [SystemMessage(content=f"Clock: as_of {self.run.clock.as_of.date().isoformat()} ({mode}). "
                                                   "Nothing published after this date is visible.")]}


class BudgetMiddleware(AgentMiddleware):
    """2. Per-run $ cap from the AgentSpec; hard stop with a partial answer."""

    def __init__(self, run: AgentRun):
        self.run = run

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime):
        spent = _run_cost(self.run.run_id)
        if spent >= self.run.budget_usd:
            self.run.stopped = f"budget: spent ${spent:.4f} of ${self.run.budget_usd:.2f}"
            return {"jump_to": "end",
                    "messages": [AIMessage(content=f"[partial answer: {self.run.stopped}] {_partial(state['messages'])}")]}
        return None


class LoopGuardMiddleware(AgentMiddleware):
    """3. Cap model rounds at max_tool_rounds (per-tool caps live in the dispatcher)."""

    def __init__(self, run: AgentRun):
        self.run = run

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime):
        self.run.rounds += 1
        if self.run.rounds > self.run.max_rounds + 1:
            self.run.stopped = f"loop guard: {self.run.max_rounds} tool rounds"
            return {"jump_to": "end",
                    "messages": [AIMessage(content=f"[partial answer: {self.run.stopped}] {_partial(state['messages'])}")]}
        remaining = self.run.max_rounds + 1 - self.run.rounds
        from services.agents_v2 import planning
        open_steps = planning.open_steps(self.run.plan)
        open_note = (' Open plan steps: ' + ', '.join(s['id'] for s in open_steps[:6]) +
                     ' — close them (completed, or skipped/blocked with a note) before answering.') if open_steps else ''
        if self.run.agent_id != 'orchestrator' and remaining in (3, 1):
            # Every agent gets told its budget, not only the orchestrator: without it a specialist spent all its
            # rounds on tool calls and the loop guard ended the turn with no answer (issuer_risk_analyst, 18 Nov).
            content = (f'{remaining} model call(s) remain in this turn. Stop gathering; ' +
                       ('this is your last call: do not call tools, return your final answer now in the required format, '
                        'marking anything unverified as missing.' if remaining == 1 else
                        'make at most one more batch of tool calls, then answer in the required format.')) + open_note
            return {'messages': [SystemMessage(id=f'execution_budget_{remaining}', content=content)]}
        if self.run.agent_id == 'orchestrator' and remaining in (5, 3):
            return {'messages': [SystemMessage(id='research_execution_budget', content=
                f'Execution planning: {remaining} model calls remain in this turn. Close broad source discovery; '
                'batch remaining independent reads/calculations, delegate the configured specialist checks, '
                'resolve the material objections and run required completion checks before the final brief. '
                'An incomplete result must remain explicitly incomplete; do not invent a conclusion to satisfy the limit.' + open_note)]}
        return None


class BackgroundTaskMiddleware(AgentMiddleware):
    """4. Before each model call, append notifications of background tasks that finished on this thread (exactly once)."""

    def __init__(self, run: AgentRun):
        self.run = run

    def before_model(self, state, runtime):
        if not self.run.thread_id:
            return None
        from services.background import notifier

        with SessionLocal() as db:
            notifier.drain(db, self.run.thread_id, via="mid_turn")
            rows = notifier.messages(db, self.run.thread_id)
            db.commit()
        if not rows:
            return None
        return {"messages": [HumanMessage(id=r.id, content=r.body) for r in rows]}


class EvidenceMiddleware(AgentMiddleware):
    """5. Collect ev- ids returned by tools; the final answer may cite only those (unknown ids are stripped)."""

    def __init__(self, run: AgentRun, preload: list[str] | None = None):
        self.run = run
        self.run.ev_ids.update(preload or [])

    async def awrap_tool_call(self, request, handler):
        res = await handler(request)
        if isinstance(res, ToolMessage):
            self.run.ev_ids.update(EV.findall(str(res.content)))
            if res.name == 'research_review_gate':
                try:
                    payload = json.loads(str(res.content))
                    checked = payload.get('data') or {}
                    if checked.get('status') in ('complete', 'incomplete'):
                        self.run.research_validation = checked
                except (ValueError, TypeError):
                    pass
        return res

    def after_agent(self, state, runtime):
        msgs = state["messages"]
        last = msgs[-1] if msgs else None
        if isinstance(last, AIMessage) and isinstance(last.content, str) and not last.tool_calls:
            from services.verify.citations import strip_unknown

            text, removed = strip_unknown(last.content, self.run.ev_ids)
            if self.run.research_required and self.run.research_validation is None:
                self.run.research_validation = {'status': 'incomplete', 'reason': 'The required research completion check was not run.'}
            if self.run.research_validation is not None:
                brackets = re.findall(r'\[ev-[^\]\n]*\]', last.content)
                malformed = [value for value in brackets if not EV.fullmatch(value[1:-1])]
                self.run.research_validation = {**self.run.research_validation,
                    'delivery_acceptance': 'requires_final_answer_review',
                    'final_answer_checks': {'citation_contract': 'failed' if removed or malformed else 'passed',
                        'removed_citation_count': len(removed), 'malformed_citation_count': len(malformed),
                        'numeric_semantic_review': 'not_checked'}}
            if self.run.research_validation and self.run.research_validation['status'] != 'complete':
                text += '\n\nResearch completion checks remain incomplete; review the stated evidence and specialist gaps.'
                return {'messages': [last.model_copy(update={'content': text})]}
            if removed:
                return {"messages": [last.model_copy(update={'content': f"{text}\n\n[stripped unknown citations: {', '.join(removed)}]"})]}
        return None


class OffloadMiddleware(AgentMiddleware):
    """6. The dispatcher offloads large results to the run's file store; this caps anything that slips through."""

    LIMIT = 16_000

    async def awrap_tool_call(self, request, handler):
        res = await handler(request)
        if isinstance(res, ToolMessage) and isinstance(res.content, str) and len(res.content) > self.LIMIT:
            res.content = res.content[: self.LIMIT] + "\n…[truncated: narrow the request or read the offloaded file]"
        return res


class CompactionMiddleware(AgentMiddleware):
    """7. Past a size threshold, replace old turns with a 9-section summary that keeps every number and ev- id."""

    def __init__(self, run: AgentRun, max_chars: int = 60_000):
        self.run, self.max_chars = run, max_chars
        self.inputs_recovered = False

    async def abefore_model(self, state, runtime):
        msgs = state["messages"]
        if not self.inputs_recovered and self.run.thread_id:
            from db.chat_models import ChatMessage, Conversation
            from infra.workspace import current_scope
            self.inputs_recovered = True
            with SessionLocal() as db:
                chat = db.get(Conversation, self.run.thread_id)
                originals = list(db.scalars(select(ChatMessage).where(
                    ChatMessage.conversation_id == chat.id, ChatMessage.role == 'user')
                    .order_by(ChatMessage.created_at, ChatMessage.id))) if chat and chat.user_id == current_scope().user_id else []
            prior_text = [str(m.content) for m in msgs if isinstance(m, HumanMessage)]
            missing = [m for m in originals if m.content.strip().lower().rstrip('.!') not in ('approve', 'yes approve', 'reject', 'no reject')
                and not any(m.content in value for value in prior_text)]
            if missing:
                from langchain_core.messages import RemoveMessage
                from langgraph.graph.message import REMOVE_ALL_MESSAGES
                if sum(len(m.content) for m in missing) > 300_000:
                    raise ValueError('Earlier user inputs exceed this conversation recovery bound; start a fresh review')
                latest = max((i for i, m in enumerate(msgs) if isinstance(m, HumanMessage)), default=0)
                recovered = [HumanMessage(id='restored_user_' + m.id,
                    content='[Exact earlier user input restored from this owned conversation]\n' + m.content) for m in missing]
                return {'messages': [RemoveMessage(id=REMOVE_ALL_MESSAGES), *msgs[:latest], *recovered, *msgs[latest:]]}
        if sum(len(str(m.content)) for m in msgs) < self.max_chars or len(msgs) < 8:
            return None
        from langchain_core.messages import RemoveMessage
        from langgraph.graph.message import REMOVE_ALL_MESSAGES

        from services.llm import gateway
        from services.llm.prompts import inline

        # Never summarize away the current user instruction or split its tool
        # exchange. Keeping only the last four messages lost follow-up requests
        # after a tool-heavy turn and caused the supervisor to repeat old work.
        latest_user = max((i for i, m in enumerate(msgs) if isinstance(m, HumanMessage)), default=0)
        old = [m for m in msgs[:latest_user] if not isinstance(m, HumanMessage)
               and (not isinstance(m, SystemMessage) or str(m.content).startswith('[compacted history]'))]
        if not old:
            return None
        text = "\n".join(f"{m.type}: {str(m.content)[:2000]}" for m in old)
        p = inline("compaction", "Summarise prior agent/tool history in 9 sections: goal, constraints, findings, numbers, "
                   "evidence ids, open questions, decisions, tool results, next step. Keep every number and every ev- "
                   "id verbatim. User instructions remain separately available verbatim; do not invent missing user inputs.", "{{text}}")
        res = await gateway.call("cheap", p, {"text": text[:40_000]},
                                 ref={"run_id": self.run.run_id, "agent": self.run.agent_id})
        summary = getattr(res, "content", "") or "(summary unavailable)"
        missing = sorted(set(EV.findall(text)) - set(EV.findall(summary)))
        if missing:
            summary += "\nEvidence ids (kept): " + ", ".join(missing)
        from services.agents_v2 import planning
        if self.run.plan:
            summary += "\nCurrent plan (verbatim):\n" + planning.render(self.run.plan)
        if self.run.goal:
            from services.agents_v2 import goals
            summary += "\n" + goals.state_message(self.run.goal)
        retained_inputs = [m for m in msgs[:latest_user] if m not in old]
        return {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *retained_inputs,
                SystemMessage(content=f"[compacted history]\nHistorical context only; the following user message is the current instruction. "
                    f"Earlier user inputs are retained verbatim. Source access and ancestry have already been revalidated by the harness; "
                    f"do not inventory or reread every retained evidence ID. Recover only specific missing facts, preserve the latest goal/plan, "
                    f"and use the configured specialist roster. Do not search files for original user inputs.\n{summary}"),
                *msgs[latest_user:]]}


class CacheControlMiddleware(AgentMiddleware):
    """8. Anthropic prompt caching: the gateway marks the system prompt ephemeral (``apply_cache_control``); this layer
    keeps volatile content (clock, notifications) out of the system prompt so the cached prefix stays stable."""

    async def awrap_model_call(self, request, handler):
        return await handler(request)


class RubricMiddleware(AgentMiddleware):
    """9. Cross-family grader loop on the final answer; ≤ 2 revisions."""

    def __init__(self, run: AgentRun, max_revisions: int = 2):
        self.run, self.max_revisions = run, max_revisions

    @hook_config(can_jump_to=["model"])
    async def aafter_agent(self, state, runtime):
        if not self.run.rubric or self.run.revisions >= self.max_revisions or self.run.stopped:
            return None
        last = state["messages"][-1]
        if not isinstance(last, AIMessage) or last.tool_calls:
            return None
        from services.agents_v2.grader import grade

        verdict = await grade(str(last.content), self.run.rubric, ev_ids=self.run.ev_ids,
                              ref={"run_id": self.run.run_id, "agent": f"{self.run.agent_id}:grader"})
        if verdict.get("pass", True):
            return None
        self.run.revisions += 1
        return {"jump_to": "model", "messages": [HumanMessage(
            content=f"Grader feedback (revision {self.run.revisions}/{self.max_revisions}): {verdict.get('feedback')}")]}


class PlanState(AgentState):
    """Graph state added by PlanningMiddleware; the checkpointer saves it with the thread."""

    plan: Annotated[NotRequired[list[dict]], OmitFromInput]


class PlanningMiddleware(AgentMiddleware):
    """9b. Step plan + thread goal + hooks (``services/agents_v2/hooks.py``).

    * keeps the ``update_plan`` result in graph state (survives HITL resume, follow-up turns and compaction);
    * rejects more than one ``update_plan`` call in a single model response;
    * states the active goal once per turn and hides goal tools when there is no goal;
    * ``on_round`` hooks add reminders (plan required, plan stale);
    * ``on_stop`` hooks send the agent back when it answers with open steps or an open goal — at most
      ``nudge_limit`` times per turn, never after a budget/loop-guard stop or with fewer than two model calls left.
    """

    state_schema = PlanState
    GOAL_TOOLS = ("get_goal", "update_goal")

    def __init__(self, run: AgentRun, ctx):
        self.run, self.ctx = run, ctx

    def _remaining(self) -> int:
        return self.run.max_rounds + 1 - self.run.rounds

    async def abefore_agent(self, state, runtime):
        from services.agents_v2 import goals

        plan = list(state.get("plan") or [])
        self.ctx.plan = plan
        self.run.plan = plan
        self.run.goal = goals.active(self.run.thread_id)
        self.run.goal_id_at_start = self.run.goal["id"] if self.run.goal else None
        if self.run.goal:
            checks = set(self.run.goal.get("checks") or [])
            self.run.delegation_required = "delegation" in checks
            self.run.research_required = self.run.research_required or "research_review_gate" in checks
            mid = f"goal_state_{self.run.goal['id']}_{self.run.goal['turns_used']}"
            if not any(getattr(m, "id", None) == mid for m in state["messages"]):
                return {"messages": [SystemMessage(id=mid, content=goals.state_message(self.run.goal))]}
        return None

    async def awrap_model_call(self, request, handler):
        hide = set()
        if not self.run.goal:
            hide.update(self.GOAL_TOOLS)
        if self.run.planning == "off":
            hide.add("update_plan")
        if not hide:
            return await handler(request)

        def name(item):
            return item.get("function", {}).get("name") if isinstance(item, dict) else getattr(item, "name", None)

        return await handler(request.override(tools=[t for t in request.tools if name(t) not in hide]))

    async def abefore_model(self, state, runtime):
        from services.agents_v2 import hooks

        tool_calls = sum(len(m.tool_calls) for m in state["messages"] if isinstance(m, AIMessage))
        ev = hooks.HookEvent(run=self.run, plan=self.run.plan, goal=self.run.goal, extra={"tool_calls": tool_calls})
        notes = []
        for name in self.run.hooks:
            fn = hooks.ON_ROUND.get(name)
            text = fn(ev) if fn else None
            if text:
                notes.append(text)
        if not notes:
            return None
        return {"messages": [SystemMessage(id=f"plan_round_{self.run.rounds}", content="\n".join(notes))]}

    async def awrap_tool_call(self, request, handler):
        from langgraph.types import Command

        call = request.tool_call
        if call["name"] == "update_plan":
            last = next((m for m in reversed(request.state.get("messages", [])) if isinstance(m, AIMessage)), None)
            if last is not None and sum(1 for c in last.tool_calls if c["name"] == "update_plan") > 1:
                return ToolMessage(content=json.dumps({"error": "update_plan was called more than once in one response; "
                                   "send one call with the whole plan", "code": "invalid_plan", "retry": "change_request"}),
                                   tool_call_id=call["id"], name=call["name"], status="error")
        res = await handler(request)
        if call["name"] == "update_plan" and isinstance(res, ToolMessage):
            try:
                payload = json.loads(str(res.content))
            except (TypeError, ValueError):
                payload = {}
            plan = (payload.get("data") or {}).get("plan") if isinstance(payload, dict) else None
            if isinstance(plan, list) and not payload.get("error"):
                self.run.plan = plan
                self.ctx.plan = plan
                self.run.last_plan_round = self.run.rounds
                self._audit("plan:update", {"steps": len(plan), "open": sum(1 for s in plan if s.get("status") in
                            ("pending", "in_progress")), "explanation": (payload.get("data") or {}).get("explanation")})
                return Command(update={"plan": plan, "messages": [res]})
        if call["name"] == "update_goal":
            from services.agents_v2 import goals
            self.run.goal = goals.get(self.run.thread_id)
        return res

    def _audit(self, action: str, detail: dict) -> None:
        from services import audit

        try:
            with SessionLocal() as db:
                audit.record(db, actor=f"agent:{self.run.agent_id}", action=action, target=self.run.thread_id,
                             detail={"run_id": self.run.run_id, **detail})
                db.commit()
        except Exception:  # noqa: BLE001 - audit must not break the agent loop
            pass

    @hook_config(can_jump_to=["model"])
    async def aafter_agent(self, state, runtime):
        from services.agents_v2 import hooks, planning

        msgs = state["messages"]
        structured = state.get("structured_response")
        last = msgs[-1] if msgs else None
        final_text = isinstance(last, AIMessage) and not last.tool_calls
        if not final_text and structured is None:
            return None  # interrupted or ended on a tool message
        if self.run.stopped:
            return None
        ev = hooks.HookEvent(run=self.run, plan=self.run.plan, goal=self.run.goal,
                             answer=str(last.content) if final_text else "", structured=structured)
        reasons, fired = [], []
        for name in self.run.hooks:
            fn = hooks.ON_STOP.get(name)
            if fn is None:
                continue
            decision = fn(ev)
            if decision.action == "stop":
                reasons, fired = [], []
                break
            if decision.action == "continue" and decision.reason:
                reasons.append(decision.reason)
                fired.append(name)
        can_nudge = self.run.nudges < self.run.nudge_limit and self._remaining() >= 2
        if reasons and can_nudge:
            self.run.nudges += 1
            self.run.goal_nudged = self.run.goal_nudged or "goal_incomplete" in fired
            self.run.research_gate_nudged = self.run.research_gate_nudged or "research_gate" in fired
            self.run.nudge_log.append({"hooks": fired, "round": self.run.rounds})
            self._audit("hook:" + "+".join(fired), {"nudge": self.run.nudges, "limit": self.run.nudge_limit})
            return {"jump_to": "model", "messages": [HumanMessage(
                id=f"plan_hook_{self.run.run_id}_{self.run.nudges}",
                content=f"[harness check {self.run.nudges}/{self.run.nudge_limit}] " + "\n".join(reasons))]}
        open_steps = planning.open_steps(self.run.plan)
        json_answer = isinstance(last, AIMessage) and str(last.content).lstrip().startswith(("{", "[", "```"))
        if open_steps and final_text and isinstance(last.content, str) and structured is None and not json_answer:
            self._audit("hook:plan_incomplete_released", {"open": [s["id"] for s in open_steps]})
            note = "\n\nPlan incomplete: " + ", ".join(f"{s['step']} ({s['status']})" for s in open_steps[:6]) + "."
            return {"messages": [last.model_copy(update={"content": last.content + note})]}
        return None


class HandleToolErrorsMiddleware(AgentMiddleware):
    """11. Unexpected tool exceptions become a ToolMessage the model can act on (interrupts pass through)."""

    async def awrap_tool_call(self, request, handler):
        from langgraph.errors import GraphInterrupt

        try:
            return await handler(request)
        except GraphInterrupt:
            raise
        except Exception as exc:  # noqa: BLE001
            tc = request.tool_call
            return ToolMessage(content=json.dumps({"error": f"{type(exc).__name__}: {exc}"[:500], "code": "tool_failed"}),
                               tool_call_id=tc["id"], name=tc["name"], status="error")


def stack(run: AgentRun, *, interrupt_on: dict[str, Any] | None = None, preload_ev: list[str] | None = None,
          extra: list[AgentMiddleware] | None = None, ctx=None) -> list[AgentMiddleware]:
    """``extra``: the file mount (deepagents ``FilesystemMiddleware``) and similar tool-providing layers; they sit
    after Rubric and before HITL so HITL and error handling still wrap their tools."""
    from langchain.agents.middleware import HumanInTheLoopMiddleware

    layers: list[AgentMiddleware] = [ClockMiddleware(run), BudgetMiddleware(run), LoopGuardMiddleware(run),
                                     BackgroundTaskMiddleware(run), EvidenceMiddleware(run, preload_ev),
                                     OffloadMiddleware(), CompactionMiddleware(run), CacheControlMiddleware(),
                                     RubricMiddleware(run),
                                     *([PlanningMiddleware(run, ctx)] if ctx is not None and run.planning != "off" else []),
                                     *(extra or [])]
    if interrupt_on:
        layers.append(HumanInTheLoopMiddleware(interrupt_on=interrupt_on))
    layers.append(HandleToolErrorsMiddleware())
    return layers
