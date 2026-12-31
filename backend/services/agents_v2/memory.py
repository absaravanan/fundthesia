"""Memory kinds (HARNESS §3.4):

| kind        | store                                   | here                                                    |
|-------------|-----------------------------------------|---------------------------------------------------------|
| episodic    | ``decision_log`` (as-of filtered)       | :func:`lessons` → :func:`lessons_block` for writers     |
| semantic    | knowledge graph                         | kg tools                                                |
| working     | deepagents ``StateBackend``             | the default route of the agent's file mount (checkpointed per thread) |
| preferences | LangGraph ``PostgresStore``             | :func:`get_prefs` / :func:`set_prefs` (runner injects them) |

The same Postgres store holds small persisted agent state (``agent_state``), e.g. a paused agent after its
circuit breaker opened.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from sqlalchemy import select

from db.auth_models import User
from db.base import SessionLocal
from db.insight_models import DecisionLog
from infra.workspace import current_scope

_SETUP_DONE = False
_SETUP_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Postgres store (LangGraph BaseStore)
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def postgres_store() -> Iterator[Any]:
    """LangGraph ``PostgresStore`` (deepagents ``StoreBackend`` uses the same interface); tables created once."""
    global _SETUP_DONE
    from langgraph.store.postgres import PostgresStore

    from services.workflow.engine import _pg_url

    with PostgresStore.from_conn_string(_pg_url()) as store:
        if not _SETUP_DONE:
            with _SETUP_LOCK:
                if not _SETUP_DONE:
                    store.setup()
                    _SETUP_DONE = True
        yield store


def initialize() -> None:
    """Run store DDL before opening request/task transactions (concurrent indexes wait for them)."""
    with postgres_store():
        pass


def scoped_namespace(namespace: tuple[str, ...], key: str) -> tuple[str, ...]:
    """Only named control-state namespaces are shared with workspace members."""
    scope = current_scope()
    if namespace == ("prefs",):
        if scope.user_id is not None and key != scope.user_id:
            raise PermissionError("preferences belong to another user")
        return ("workspaces", scope.workspace_id, "users", key, *namespace)
    if namespace in (("agent_state",), ("register_inbox",)):
        return ("workspaces", scope.workspace_id, "shared", *namespace)
    return ("workspaces", scope.workspace_id, "users", scope.user_id or "__system__", *namespace)


def kv_get(namespace: tuple[str, ...], key: str) -> dict[str, Any] | None:
    with postgres_store() as s:
        item = s.get(scoped_namespace(namespace, key), key)
        # Known legacy preferences have an explicit user key; known control
        # state is shared. Unknown legacy namespaces are never guessed public.
        if item is None and current_scope().workspace_id == "frontier" and namespace in (("prefs",), ("agent_state",), ("register_inbox",)):
            item = s.get(namespace, key)
        return dict(item.value) if item else None


def kv_put(namespace: tuple[str, ...], key: str, value: dict[str, Any]) -> None:
    with postgres_store() as s:
        s.put(scoped_namespace(namespace, key), key, value)


def kv_delete(namespace: tuple[str, ...], key: str) -> None:
    with postgres_store() as s:
        s.delete(scoped_namespace(namespace, key), key)
        if current_scope().workspace_id == "frontier" and namespace in (("prefs",), ("agent_state",), ("register_inbox",)):
            s.delete(namespace, key)


# ---------------------------------------------------------------------------
# Episodic: lessons (as-of filtered, no hindsight)
# ---------------------------------------------------------------------------


def lessons(*, as_of: datetime, insight_type: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
    """Settled forecasts with their lessons, only those settled before ``as_of`` (no hindsight leaks to writers)."""
    with SessionLocal() as db:
        q = select(DecisionLog).where(DecisionLog.settled_at.is_not(None), DecisionLog.settled_at <= as_of,
                                      DecisionLog.lesson.is_not(None))
        if insight_type:
            q = q.where(DecisionLog.insight_type == insight_type)
        rows = db.execute(q.order_by(DecisionLog.settled_at.desc()).limit(limit)).scalars().all()
    return [{"type": r.insight_type, "ticker": r.ticker, "direction": r.direction, "p": r.p,
             "hit": (r.outcome or {}).get("hit"), "lesson": r.lesson, "settled_at": r.settled_at.date().isoformat()}
            for r in rows]


def lessons_block(*, as_of: datetime, insight_type: str | None = None, limit: int = 6) -> str:
    rows = lessons(as_of=as_of, insight_type=insight_type, limit=limit)
    if not rows:
        return ""
    lines = [f"- {r['settled_at']} {r['type'] or ''} {r['ticker'] or ''} {r['direction'] or ''} p={r['p']}: "
             f"{'hit' if r['hit'] else 'miss' if r['hit'] is not None else 'unsettled'}. Lesson: {r['lesson']}"
             for r in rows]
    return f"Lessons from settled calls (as of {as_of.date().isoformat()}; what we got wrong and right):\n" + \
        "\n".join(lines)


# ---------------------------------------------------------------------------
# Preferences (cross-thread, per user)
# ---------------------------------------------------------------------------

PREFS_NS = ("prefs",)


def get_prefs(user_id: str) -> dict[str, Any]:
    """Store value over the legacy ``users.prefs`` column (kept as defaults)."""
    with SessionLocal() as db:
        u = db.get(User, user_id)
        base = dict(u.prefs or {}) if u and current_scope().workspace_id == "frontier" else {}
    return {**base, **(kv_get(PREFS_NS, user_id) or {})}


def set_prefs(user_id: str, **changes: Any) -> dict[str, Any]:
    cur = kv_get(PREFS_NS, user_id) or {}
    new = {k: v for k, v in {**cur, **changes}.items() if v is not None}
    kv_put(PREFS_NS, user_id, new)
    return get_prefs(user_id)


def prefs_block(user_id: str) -> str:
    if not user_id or user_id in ("system", "anonymous"):
        return ""
    prefs = get_prefs(user_id)
    if not prefs:
        return ""
    return "User preferences (apply to format and scope; never to facts): " + \
        "; ".join(f"{k}={v}" for k, v in sorted(prefs.items()))


# ---------------------------------------------------------------------------
# Persisted agent state (pause after a circuit breaker)
# ---------------------------------------------------------------------------

AGENT_NS = ("agent_state",)


def agent_state(agent_id: str) -> dict[str, Any]:
    return kv_get(AGENT_NS, agent_id) or {}


def pause_agent(agent_id: str, reason: str, *, by: str = "code") -> dict[str, Any]:
    from db.types import now

    st = {**agent_state(agent_id), "paused": True, "reason": reason, "paused_at": now().isoformat(), "by": by}
    kv_put(AGENT_NS, agent_id, st)
    return st


def unpause_agent(agent_id: str, *, by: str) -> dict[str, Any]:
    from db.types import now

    st = {**agent_state(agent_id), "paused": False, "resumed_at": now().isoformat(), "resumed_by": by}
    kv_put(AGENT_NS, agent_id, st)
    return st


def is_paused(agent_id: str) -> bool:
    return bool(agent_state(agent_id).get("paused"))
