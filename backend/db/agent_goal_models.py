"""Thread goals (``/goal``): one goal per conversation thread that an agent keeps working toward across turns."""

from __future__ import annotations

from sqlalchemy import Column, Float, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import WorkspaceKeyed


class AgentGoal(WorkspaceKeyed, Base):
    __private_actor_column__ = "user_id"
    __tablename__ = "agent_goals"

    thread_id = Column(String, primary_key=True)
    id = Column(String, nullable=False, index=True)
    user_id = Column(String, nullable=True, index=True)
    agent_id = Column(String, nullable=True)
    objective = Column(Text, nullable=False)
    # [{text, met, ev_ids}] — criteria the agent must meet with cited evidence
    done_when = Column(JSONB, nullable=False, default=list)
    # Declared harness checks, e.g. ["delegation", "research_review_gate"]; replaces keyword detection.
    checks = Column(JSONB, nullable=False, default=list)
    # active | paused | complete | blocked | abandoned | budget_exhausted | stopped
    status = Column(String, nullable=False, default="active", index=True)
    set_by = Column(String, nullable=False, default="user")  # user | caller
    max_turns = Column(Integer, nullable=False, default=6)
    budget_usd = Column(Float, nullable=False, default=3.0)
    turns_used = Column(Integer, nullable=False, default=0)
    spent_usd = Column(Float, nullable=False, default=0.0)
    summary = Column(Text, nullable=True)
    stop_reason = Column(Text, nullable=True)
    # {reason, turn} of the last blocked report; blocked becomes final when it repeats on the next turn
    blocker = Column(JSONB, nullable=True)
    # consecutive automatic turns with no new evidence or plan progress / failed turns
    idle_streak = Column(Integer, nullable=False, default=0)
    failure_streak = Column(Integer, nullable=False, default=0)
    progress = Column(JSONB, nullable=False, default=dict)  # {evidence, closed_steps} at the end of the last turn
    plan = Column(JSONB, nullable=True)  # last known plan (for the console and chat chip)
    created_at = TS(nullable=False, default=now)
    updated_at = TS(nullable=False, default=now, onupdate=now)
