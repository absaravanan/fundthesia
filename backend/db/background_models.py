"""Background tasks (v3): non-blocking tool calls whose results are injected back into the conversation."""

from __future__ import annotations

from sqlalchemy import Boolean, Column, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import WorkspaceKeyed
from infra.workspace import current_scope


class BackgroundTask(WorkspaceKeyed, Base):
    __private_actor_column__ = "user_id"
    __tablename__ = "background_tasks"

    id = Column(String, primary_key=True)
    kind = Column(String, nullable=False)  # tool | workflow | agent | cmd
    target = Column(String, nullable=False)  # tool/operation name, pack/preset, agent id, command label
    args = Column(JSONB, nullable=False, default=dict)
    thread_id = Column(String, nullable=True, index=True)  # conversation to notify
    spawned_by = Column(String, nullable=False)  # agent:<id>@user:<id> | user:<id>
    user_id = Column(String, nullable=True)
    parent_task_id = Column(String, nullable=True, index=True)
    # queued | running | succeeded | failed | cancelled | timed_out
    status = Column(String, nullable=False, default="queued", index=True)
    progress = Column(JSONB, nullable=False, default=dict)
    summary = Column(Text, nullable=True)  # short result summary injected as task-notification
    output_ref = Column(String, nullable=True)  # /data/tasks/<id>/...
    result = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)
    cost_usd = Column(Float, nullable=False, default=0.0)
    timeout_s = Column(Integer, nullable=False, default=3600)
    job_id = Column(Integer, nullable=True)
    workflow_run_id = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)
    cancel_requested_at = TS(nullable=True)
    attempt_token = Column(String, nullable=True)
    started_at = TS(nullable=True)
    ended_at = TS(nullable=True)


class TaskNotification(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    __private_task_child__ = True
    user_id = Column(String, nullable=False, default=lambda: current_scope().user_id)
    __private_actor_column__ = "user_id"
    """Delivered exactly once: mid-turn (BackgroundTaskMiddleware drains it) or by an idle wake-up."""

    __tablename__ = "task_notifications"

    id = Column(String, primary_key=True)
    task_id = Column(String, nullable=False, index=True)
    thread_id = Column(String, nullable=False)
    status = Column(String, nullable=False)
    summary = Column(Text, nullable=False)
    created_at = TS(nullable=False, default=now)
    delivered_at = TS(nullable=True)
    delivered_via = Column(String, nullable=True)  # mid_turn | wake_up
    wakeups = Column(Integer, nullable=False, default=0)

    __table_args__ = (Index("idx_task_notif_pending", "thread_id", "delivered_at"),
                      UniqueConstraint("workspace_id", "task_id", "thread_id", "status", name="uq_task_terminal_notification"))


class ThreadActivity(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    __private_actor_column__ = "user_id"
    """Whether an agent turn is running on a thread (decides mid-turn drain vs idle wake-up)."""

    __tablename__ = "thread_activity"

    thread_id = Column(String, primary_key=True)
    busy = Column(Boolean, nullable=False, default=False)
    agent_id = Column(String, nullable=True)
    user_id = Column(String, nullable=True)
    updated_at = TS(nullable=False, default=now)


class ThreadMessage(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    __private_task_child__ = True
    user_id = Column(String, nullable=False, default=lambda: current_scope().user_id)
    __private_actor_column__ = "user_id"
    """Durable conversation inbox; append and notification consumption share a transaction.

    Graph state rehydrates these messages by stable ID, making checkpoint replay idempotent.
    """
    __tablename__ = "thread_messages"
    id = Column(String, primary_key=True)
    thread_id = Column(String, nullable=False, index=True)
    task_id = Column(String, nullable=False)
    body = Column(Text, nullable=False)
    created_at = TS(nullable=False, default=now)
