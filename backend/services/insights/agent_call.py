"""One guarded way for pipeline steps to call a writer / reviewer agent.

Every pipeline use of an agent has a code fallback, so the call never raises: an exception, an abstention, a budget
or loop-guard stop, or a spent run budget all return ``None`` with the reason in ``last_reason``. ``run_agent`` is
looked up at call time so tests can script it (``monkeypatch.setattr(agent_call, "run_agent", fake)``) or go through
the FakeProvider like any other LLM call.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from sqlalchemy import func, or_, select

logger = logging.getLogger(__name__)

run_agent = None  # tests may replace this with a scripted coroutine


def _runner():
    if run_agent is not None:
        return run_agent
    from services.agents_v2.runner import run_agent as real

    return real


def run_spent(run_id: str | None) -> float:
    """LLM cost of a workflow run including its agent sub-runs (``<run_id>:<agent>``)."""
    if not run_id:
        return 0.0
    from db.base import SessionLocal
    from db.llm_models import LLMCall

    with SessionLocal() as db:
        return float(db.execute(select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0)).where(
            or_(LLMCall.run_id == run_id, LLMCall.run_id.like(f"{run_id}:%")))).scalar_one())


def release_view(view: Any) -> None:
    """End the run's ConfigView read transaction before an agent call. The engine keeps that session open for the
    whole run; an idle-in-transaction session blocks the agent store's first ``CREATE INDEX CONCURRENTLY`` (LangGraph
    ``PostgresStore.setup``), which would hang the run. The view re-reads lazily, pins stay in memory."""
    db = getattr(view, "db", None)
    if db is not None:
        try:
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()


async def call(agent_id: str, message: str, *, evidence_pack: list[str] | None = None, clock: Any = None,
               parent_run: str | None = None, budget_usd: float | None = None, view: Any = None,
               thread_id: str | None = None) -> tuple[dict[str, Any] | None, str]:
    """Returns ``(result, reason)``; ``result`` is ``None`` whenever the caller must fall back to code."""
    if budget_usd is not None and run_spent(parent_run) >= budget_usd:
        return None, "budget"
    release_view(view)
    try:
        extra = {"thread_id": thread_id} if thread_id else {}  # continue an agent's own thread (follow-up turn)
        res = await _runner()(agent_id, message, evidence_pack=evidence_pack, clock=clock, parent_run=parent_run,
                              **extra)
    except Exception as exc:  # noqa: BLE001 - every agent use here has a code fallback
        logger.info("agent %s failed, falling back to code: %s", agent_id, exc)
        return None, f"error: {type(exc).__name__}"
    if res.get("abstained"):
        return None, "abstain"
    if res.get("stopped"):
        return None, f"stopped: {res['stopped']}"
    if not (res.get("answer") or "").strip() or (res.get("answer") or "").startswith("[abstained"):
        return None, "empty"
    return res, "ok"


def parse_json(answer: str) -> dict[str, Any] | None:
    """The last JSON object in an agent answer (agents may wrap JSON in prose or fences)."""
    for m in reversed(list(re.finditer(r"\{.*\}", answer or "", re.DOTALL))):
        try:
            out = json.loads(m.group(0))
            return out if isinstance(out, dict) else None
        except json.JSONDecodeError:
            continue
    return None
