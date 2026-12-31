"""The register agent's guardrails and cadence (ARCHITECTURE §4.1), around ``action_register_write``:

* **Second opinion** — promotion to ``core`` and unanchored merges need a second model *from another family* to
  agree: one cheap gateway call (``judge_a`` or ``judge_b``, whichever is cross-family to the register agent's
  model). The agent cannot supply the verdict itself.
* **Circuit breaker** — write-check rejection rate above 30% since the later of day start or explicit operator resume (≥ 10 writes), or core changes above 20% of
  the core register in a week: the agent is **paused** (persisted in the Postgres store) and the ``ops`` audience
  gets a notification. :func:`resume` lifts the pause (an operator action).
* **Cadence** — :func:`daily_cycle` works the inbox (open discovery candidates, broken or quiet channels, queued
  urgent events) under the $1/day cap; :func:`on_register_event` is the outbox handler for urgent events
  (``channel_broken``, ``new_card_pdf``, ``talent_signal``) and defers ``register.event_cycle``.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from db.base import SessionLocal
from db.kg_models import RegisterChangelog
from infra.jobs.app import app
from infra.jobs.periodic import workspace_periodic
from infra.jobs.policy import JobPolicy
from infra.jobs.runtime import platform_task

logger = logging.getLogger(__name__)

AGENT_ID = "register_agent"
BREAKER_REJECT_RATE = 0.30
BREAKER_MIN_WRITES = 10
CORE_WEEKLY_CHANGE_RATE = 0.20
CORE_MIN_DENOMINATOR = 10  # with fewer core entities than this, one change would trip the 20% rule
DAILY_CAP_USD = float(os.getenv("REGISTER_AGENT_DAILY_USD", "1.0"))
URGENT_TOPICS = ("channel_broken", "new_card_pdf", "talent_signal")
INBOX_NS = ("register_inbox",)


# ---------------------------------------------------------------------------
# Second opinion (cross-family)
# ---------------------------------------------------------------------------


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["agree", "disagree"]
    reason: str = Field(default="", max_length=600)


SECOND_OPINION_PROMPT = (
    "You are a second reviewer from a different model family. A register agent proposes a change to the tracked "
    "register. Agree only if the quoted evidence supports it on its own. Same-name people need a strong anchor.",
    "Operation: {{op}}\nArguments: {{args}}\nRationale: {{rationale}}\nEvidence (verbatim quotes with URLs):\n"
    "{{evidence}}",
)


def _writer_family(pack: str = "frontier") -> str:
    from services.agents_v2 import spec as spec_mod
    from services.llm.gateway import resolve_for

    try:
        s = spec_mod.load(AGENT_ID, pack)
        return resolve_for(s.model_role, block_llm=s.llm, tier=s.trust_tier).family
    except Exception:  # noqa: BLE001
        return resolve_for("orchestrator", tier="operator").family


async def second_opinion(op: str, args: dict[str, Any], evidence: list[dict[str, Any]], rationale: str, *,
                         ref: dict[str, Any] | None = None, pack: str = "frontier") -> dict[str, Any]:
    """One cheap call to a judge whose model family differs from the register agent's."""
    import json

    from services.llm import gateway
    from services.llm.prompts import inline

    writer = _writer_family(pack)
    profile = None
    for cand in ("judge_a", "judge_b"):
        try:
            s = gateway.resolve_for(cand, tier="analyst")
        except Exception:  # noqa: BLE001
            continue
        if s.family != writer:
            profile, model = cand, s.model
            break
    if profile is None:
        return {"verdict": "abstain", "reason": f"no judge profile outside the {writer} family"}
    p = inline("register_second_opinion", *SECOND_OPINION_PROMPT)
    res = await gateway.call(profile, p, {"op": op, "args": json.dumps(args, default=str)[:3000],
                                          "rationale": rationale[:1000],
                                          "evidence": json.dumps(evidence, default=str)[:6000]},
                             schema=Verdict, ref={**(ref or {}), "agent": f"{AGENT_ID}:second_opinion"}, tier="analyst")
    if not hasattr(res, "parsed"):
        return {"verdict": "abstain", "reason": getattr(res, "reason", "abstained"), "model": model}
    return {"verdict": res.parsed.verdict, "reason": res.parsed.reason, "model": model, "profile": profile,
            "family_writer": writer}


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------


def _agent_rows(q):
    return q.where(RegisterChangelog.actor.like(f"agent:{AGENT_ID}%"))


def reject_rate_today(db, as_of: datetime) -> tuple[int, int]:
    day = as_of.replace(hour=0, minute=0, second=0, microsecond=0)
    q = _agent_rows(select(RegisterChangelog.outcome, func.count()).where(RegisterChangelog.recorded_at >= day))
    rows = dict(db.execute(q.group_by(RegisterChangelog.outcome)).all())
    return sum(rows.values()), rows.get("rejected", 0)


def core_changes_week(db, as_of: datetime) -> tuple[int, int]:
    """(applied changes in the last 7 days that touched core entities, size of the core register)."""
    from services.kg import register

    cores = {n["id"] for n in register.register_as_of(db, statuses=("core",))}
    since = as_of - timedelta(days=7)
    rows = db.execute(_agent_rows(select(RegisterChangelog).where(RegisterChangelog.recorded_at >= since,
                                                                  RegisterChangelog.outcome == "applied",
                                                                  RegisterChangelog.action.in_(
                                                                      ("set_status", "retire", "merge"))))).scalars()
    n = 0
    for r in rows:
        a = r.args or {}
        if a.get("status") == "core" or {a.get("id"), a.get("loser"), a.get("winner")} & cores:
            n += 1
    return n, len(cores)


def touches_core(db, op: str, args: dict[str, Any]) -> bool:
    if op not in ("set_status", "retire", "merge"):
        return False
    if args.get("status") == "core":
        return True
    from services.kg import register

    cores = {n["id"] for n in register.register_as_of(db, statuses=("core",))}
    return bool({args.get("id"), args.get("loser"), args.get("winner")} & cores)


def rejection_window_start(as_of: datetime, state: dict[str, Any]) -> datetime:
    """Only an explicitly recorded operator resume advances the rejection-rate window."""
    day = as_of.replace(hour=0, minute=0, second=0, microsecond=0)
    raw = state.get("resumed_at")
    if not state.get("resumed_by") or not isinstance(raw, (str, datetime)):
        return day
    try:
        resumed = raw if isinstance(raw, datetime) else datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if resumed.tzinfo is None or resumed.utcoffset() is None or resumed > as_of:
            return day
    except (ValueError, TypeError, OverflowError):
        return day
    return max(day, resumed)


def breaker_reject_rate(db, as_of: datetime) -> tuple[int, int]:
    from services.agents_v2 import memory

    since = rejection_window_start(as_of, memory.agent_state(AGENT_ID))
    query = _agent_rows(select(RegisterChangelog.outcome, func.count()).where(
        RegisterChangelog.recorded_at >= since))
    rows = dict(db.execute(query.group_by(RegisterChangelog.outcome)).all())
    return sum(rows.values()), rows.get("rejected", 0)


def breaker_reason(db, as_of: datetime, *, op: str, args: dict[str, Any]) -> str | None:
    writes, rejected = breaker_reject_rate(db, as_of)
    if writes >= BREAKER_MIN_WRITES and rejected / writes > BREAKER_REJECT_RATE:
        return f"rejection rate {rejected}/{writes} in the current operator-review window is above {BREAKER_REJECT_RATE:.0%}"
    if touches_core(db, op, args):
        changes, cores = core_changes_week(db, as_of)
        if (changes + 1) / max(cores, CORE_MIN_DENOMINATOR) > CORE_WEEKLY_CHANGE_RATE:
            return (f"core changes this week would be {changes + 1} of {cores} core entities "
                    f"(> {CORE_WEEKLY_CHANGE_RATE:.0%})")
    return None


def open_breaker(reason: str, *, agent_id: str = AGENT_ID) -> dict[str, Any]:
    """Pause the agent (persisted) and alert ops (deduped per agent per day)."""
    from infra.notifications import notify
    from services.agents_v2 import memory

    st = memory.pause_agent(agent_id, reason, by="circuit_breaker")
    try:
        notify(f"{agent_id} paused: circuit breaker", f"{reason}. The agent will not run until an operator resumes "
               f"it (POST /api/agents/{agent_id}/resume).", kind="failure", severity="critical", audience="ops",
               source_kind="agent", agent_id=agent_id,
               dedupe_key=f"breaker:{agent_id}:{datetime.now(timezone.utc).date().isoformat()}",
               data={"reason": reason, "agent": agent_id})
    except Exception as exc:  # noqa: BLE001 - the pause must stick even if the inbox write fails
        logger.warning("breaker notification failed: %s", exc)
    return st


def resume(agent_id: str = AGENT_ID, *, by: str) -> dict[str, Any]:
    from services.agents_v2 import memory

    return memory.unpause_agent(agent_id, by=by)


# ---------------------------------------------------------------------------
# Cadence: daily cycle + urgent events
# ---------------------------------------------------------------------------


def _spent_today(agent_id: str = AGENT_ID) -> float:
    from db.llm_models import LLMCall

    day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    with SessionLocal() as db:
        return float(db.execute(select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0)).where(
            LLMCall.ts >= day, LLMCall.agent.like(f"{agent_id}%"))).scalar_one())


def inbox_brief(pack: str = "frontier", *, limit: int = 25) -> str:
    from db.kg_models import Candidate, Channel
    from services.agents_v2 import memory

    with SessionLocal() as db:
        cands = db.execute(select(Candidate).where(Candidate.status == "open")
                           .order_by(Candidate.score.desc()).limit(limit)).scalars().all()
        broken = db.execute(select(Channel).where(Channel.status.in_(("broken", "paused"))).limit(limit)).scalars().all()
    events = (memory.kv_get(INBOX_NS, pack) or {}).get("events", [])
    lines = [f"Daily register cycle for pack {pack}. Decide, act through action_register_write with evidence, "
             "write a rationale. Skip anything you cannot evidence."]
    if cands:
        lines.append("Discovery candidates:")
        lines += [f"- {c.id} {c.kind} '{c.name}' score={c.score:.2f} sources={c.sources} "
                  f"evidence={str(c.evidence[-2:])[:2500]}" for c in cands]
    if broken:
        lines.append("Broken or paused channels:")
        lines += [f"- {c.node_id} {c.type} ({c.connector_type}) status={c.status}" for c in broken]
    if events:
        lines.append("Urgent events:")
        lines += [f"- {e['topic']}: {e['payload']}" for e in events[-limit:]]
    if len(lines) == 1:
        lines.append("Inbox is empty: check quiet channels and coverage gaps only.")
    return "\n".join(lines)


async def daily_cycle(pack: str | None = None, *, principal: Any = None) -> dict[str, Any]:
    """One register cycle under the daily cap; skipped while paused. Clears the urgent-event inbox it worked."""
    from services.agents_v2 import memory
    from services.agents_v2.runner import run_agent
    from services.auth.service import execution_principal
    from services.workspaces.runtime import default_pack

    pack = pack or default_pack()

    if memory.is_paused(AGENT_ID):
        return {"skipped": "paused", "state": memory.agent_state(AGENT_ID)}
    spent = _spent_today()
    if spent >= DAILY_CAP_USD:
        return {"skipped": f"daily cap ${DAILY_CAP_USD:.2f} reached (${spent:.2f})"}
    brief = inbox_brief(pack)
    p = principal or execution_principal()
    res = await run_agent(AGENT_ID, brief, principal=p, pack=pack, budget_usd=max(0.0, DAILY_CAP_USD - spent))
    memory.kv_put(INBOX_NS, pack, {"events": []})
    return {"ran": True, "answer": res["answer"][:1000], "tool_calls": res["tool_calls"], "stopped": res["stopped"]}


@platform_task(name="register.daily_cycle", queue="agents", policy=JobPolicy(max_retries=0, timeout_s=1800))
async def daily_cycle_job(*, pack: str | None = None) -> dict[str, Any]:
    return await daily_cycle(pack)


@platform_task(name="register.event_cycle", queue="agents", policy=JobPolicy(max_retries=0, timeout_s=1800))
async def event_cycle_job(*, pack: str | None = None) -> dict[str, Any]:
    return await daily_cycle(pack)


def on_register_event(db, payload: dict[str, Any], *, topic: str) -> dict[str, Any]:
    """Outbox handler for urgent register events: queue the event, then defer one event cycle per pack."""
    from services.agents_v2 import memory
    from services.config import store
    from services.workspaces.runtime import default_pack

    pack = payload.get("pack") or default_pack()
    try:
        store.get_active(db, pack, "agent", AGENT_ID, fallback_global=True)
    except store.ConfigNotFound:
        return {"queued": False, "reason": "no configured register agent"}
    inbox = memory.kv_get(INBOX_NS, pack) or {"events": []}
    inbox["events"] = [*inbox.get("events", []), {"topic": topic, "payload": payload}][-100:]
    memory.kv_put(INBOX_NS, pack, inbox)
    deferred = False
    try:
        from infra.jobs.execution import EXECUTION_KWARG, capture_execution
        from infra.workspace import workspace_id
        event_cycle_job.configure(queueing_lock=f"workspace:{workspace_id()}:register:{pack}").defer(
            pack=pack, **{EXECUTION_KWARG: capture_execution()})
        deferred = True
    except Exception as exc:  # noqa: BLE001 - the event stays in the inbox for the daily cycle
        logger.info("register event cycle not deferred (%s); the daily cycle will pick it up", exc)
    return {"queued": True, "deferred": deferred}


def install_outbox_handlers() -> None:
    """Chain the register event cycle after any handler infra already has for the topic (both run, in order)."""
    from infra import outbox

    for topic in URGENT_TOPICS:
        prev = outbox.HANDLERS.get(topic)
        if getattr(prev, "_register_chained", False):
            continue

        def chained(db, payload, _t=topic, _prev=prev):
            out = _prev(db, payload) if _prev is not None else None
            return {"handler": out, "register": on_register_event(db, payload, topic=_t)}

        chained.__name__ = f"{getattr(prev, '__name__', 'none')}+register_cycle"
        chained._register_chained = True
        outbox.HANDLERS[topic] = chained


install_outbox_handlers()


@app.periodic(cron="0 6 * * *", periodic_id="register-daily-cycle")
@app.task(name="register.daily_tick", queue="agents", queueing_lock="register:frontier")
@workspace_periodic("register.daily_tick")
async def daily_tick(timestamp: int) -> dict[str, Any]:
    """Daily register cadence; imported by the worker through background.tasks."""
    return await daily_cycle()
