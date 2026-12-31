"""Plane 2, workflow engine: run records, unit ledger, idempotency ledgers."""

from __future__ import annotations

from sqlalchemy import Column, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import WorkspaceKeyed


class WorkflowRun(WorkspaceKeyed, Base):
    __private_background_workflow__ = True
    __tablename__ = "workflow_runs"

    id = Column(String, primary_key=True)
    execution_attempt = Column(String, nullable=True)
    preset = Column(String, nullable=False, index=True)  # pack/key@version
    clock = Column(JSONB, nullable=False, default=dict)  # {mode, as_of, window_days}
    fingerprint = Column(String, nullable=False)
    pins = Column(JSONB, nullable=False, default=dict)  # config versions, models, code version
    params = Column(JSONB, nullable=False, default=dict)
    # queued | running | succeeded | failed | cancelled | interrupted
    status = Column(String, nullable=False, default="queued", index=True)
    cost_usd = Column(Float, nullable=False, default=0.0)
    trigger = Column(String, nullable=False, default="api")  # schedule | agent | ui | api | replay
    triggered_by = Column(String, nullable=True)
    schedule_run_id = Column(String, nullable=True)
    error = Column(Text, nullable=True)
    output = Column(JSONB, nullable=True)
    started_at = TS(nullable=True)
    ended_at = TS(nullable=True)
    created_at = TS(nullable=False, default=now, index=True)


class StepRun(WorkspaceKeyed, Base):
    __workflow_parent_column__ = "run_id"
    __tablename__ = "step_runs"

    id = Column(String, primary_key=True)
    run_id = Column(String, nullable=False, index=True)
    step = Column(String, nullable=False)
    kind = Column(String, nullable=False)  # deterministic | llm | agent
    fan_index = Column(Integer, nullable=True)
    status = Column(String, nullable=False, default="running")  # running | succeeded | failed | abstained | skipped
    items_in = Column(Integer, nullable=False, default=0)
    items_out = Column(Integer, nullable=False, default=0)
    abstained = Column(Integer, nullable=False, default=0)
    dropped = Column(Integer, nullable=False, default=0)
    cost_usd = Column(Float, nullable=False, default=0.0)
    attempts = Column(Integer, nullable=False, default=1)
    error = Column(Text, nullable=True)
    trace_id = Column(String, nullable=True)
    detail = Column(JSONB, nullable=False, default=dict)
    started_at = TS(nullable=False, default=now)
    ended_at = TS(nullable=True)

    __table_args__ = (Index("idx_step_runs_run", "run_id", "step"),)


class ItemStage(WorkspaceKeyed, Base):
    __workflow_parent_column__ = "run_id"
    __workspace_bulk__ = True
    """Unit ledger: per-unit status, version and cost per step (review improvement).

    Gives exact resume, "re-run where version < n" and the noise funnel.
    """

    __tablename__ = "item_stages"

    namespace = Column(String, primary_key=True, default="live:frontier")
    unit_kind = Column(String, primary_key=True)  # item | story | insight | entity
    unit_id = Column(String, primary_key=True)
    step = Column(String, primary_key=True)
    version = Column(Integer, nullable=False, default=1)  # step version (prompt/rules/code version hash → int)
    version_key = Column(String, nullable=False, default="")
    # pending | running | done | dropped | abstained | failed
    status = Column(String, nullable=False, default="pending")
    attempts = Column(Integer, nullable=False, default=0)
    drop_reason = Column(Text, nullable=True)
    cost_usd = Column(Float, nullable=False, default=0.0)
    run_id = Column(String, nullable=True)
    claimed_by = Column(String, nullable=True)
    claimed_at = TS(nullable=True)
    lease_expires_at = TS(nullable=True)
    attempt_token = Column(String, nullable=True)
    output_ref = Column(String, nullable=True)
    updated_at = TS(nullable=False, default=now)

    __table_args__ = (Index("idx_item_stages_step", "step", "status", "version"),)


class AlertSend(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    """Idempotency: one send per (story, audience, rule, period)."""

    __tablename__ = "alert_sends"

    id = Column(String, primary_key=True)
    namespace = Column(String, nullable=False, default="live:frontier")
    revision = Column(Integer, nullable=False, default=1)
    story_id = Column(String, nullable=False)
    audience = Column(String, nullable=False)
    rule = Column(String, nullable=False)
    period = Column(String, nullable=False)
    insight_id = Column(String, nullable=True)
    channel = Column(String, nullable=False, default="inbox")
    status = Column(String, nullable=False, default="sent")  # sent | suppressed | failed | quiet_hours
    sent_at = TS(nullable=False, default=now)

    __table_args__ = (UniqueConstraint("workspace_id", "namespace", "insight_id", "revision", "audience", "channel", name="uq_alert_sends"),)


class DigestRun(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    __tablename__ = "digest_runs"

    id = Column(String, primary_key=True)
    date = Column(String, nullable=False)
    digest_key = Column(String, nullable=False)
    product_id = Column(String, nullable=True)
    status = Column(String, nullable=False, default="done")
    created_at = TS(nullable=False, default=now)

    __table_args__ = (UniqueConstraint("workspace_id", "date", "digest_key", name="uq_digest_runs"),)


class DeliveryIntent(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    __table_args__ = (UniqueConstraint("workspace_id", "key", name="uq_delivery_intent_key"),)
    __tablename__ = "delivery_intents"
    id = Column(String, primary_key=True)
    key = Column(String, nullable=False)
    alert_id = Column(String, nullable=True, index=True)
    namespace = Column(String, nullable=False, default="live:frontier")
    channel = Column(String, nullable=False)
    audience = Column(String, nullable=False)
    payload = Column(JSONB, nullable=False)
    insight_id = Column(String, nullable=True)
    revision = Column(Integer, nullable=True)
    execution = Column(JSONB, nullable=True)
    # pending | running | sent | uncertain | cancelled
    status = Column(String, nullable=False, default="pending", index=True)
    attempts = Column(Integer, nullable=False, default=0)
    attempt_token = Column(String, nullable=True)
    lease_expires_at = TS(nullable=True)
    due_at = TS(nullable=False, default=now)
    error = Column(Text, nullable=True)
    created_at = TS(nullable=False, default=now)
    sent_at = TS(nullable=True)
