"""Plane 3, LLM gateway: call log, response cache, budget ledger."""

from __future__ import annotations

from sqlalchemy import Boolean, Column, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed


class LLMCall(WorkspaceKeyed, PrivateResource, Base):
    __private_execution__ = True
    """One row per gateway call (cache hits included, with cost 0)."""

    __tablename__ = "llm_calls"

    # Nullable for historical rows: never invent collection/billing provenance.
    activity_mode = Column(String, nullable=True, index=True)  # live | demo | replay | cache_only
    usage_observed = Column(Boolean, nullable=True)
    price_snapshot = Column(JSONB, nullable=True)
    request_digest = Column(String, nullable=True)
    input_digest = Column(String, nullable=True)
    interface_digest = Column(String, nullable=True)
    response_digest = Column(String, nullable=True)
    parsed_digest = Column(String, nullable=True)
    execution_origin = Column(JSONB, nullable=True)
    id = Column(String, primary_key=True)
    ts = TS(nullable=False, default=now, index=True)
    role = Column(String, nullable=False)
    model = Column(String, nullable=False)
    family = Column(String, nullable=False, default="")
    prompt_ref = Column(String, nullable=False)  # prompt_id@version
    settings = Column(JSONB, nullable=False, default=dict)  # resolved, not requested
    input_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    cached_tokens = Column(Integer, nullable=False, default=0)
    reasoning_tokens = Column(Integer, nullable=False, default=0)
    cost_usd = Column(Float, nullable=False, default=0.0)
    cost_source = Column(String, nullable=False, default="none")  # provider | price_table | none
    latency_ms = Column(Integer, nullable=False, default=0)
    cache_hit = Column(Boolean, nullable=False, default=False)
    # ok | repaired | abstain | truncated | error | skipped_budget | held_budget | cache_miss
    outcome = Column(String, nullable=False)
    error = Column(Text, nullable=True)
    # who: ref = {workflow, run_id, step, agent, source, unit}
    workflow = Column(String, nullable=True, index=True)
    run_id = Column(String, nullable=True, index=True)
    step = Column(String, nullable=True)
    agent = Column(String, nullable=True)
    source = Column(String, nullable=True)
    unit_id = Column(String, nullable=True)
    batch_id = Column(String, nullable=True)
    trace_id = Column(String, nullable=True)
    cache_key = Column(String, nullable=True)
    spend_id = Column(String, nullable=True, index=True)


class LLMCache(WorkspaceKeyed, PrivateResource, Base):
    __private_execution__ = True
    """Parsed successes only. Key = sha256(role|resolved settings|prompt@v|system|user|schema)."""

    __tablename__ = "llm_cache"

    key = Column(String, primary_key=True)
    role = Column(String, nullable=False)
    model = Column(String, nullable=False)
    prompt_ref = Column(String, nullable=False, index=True)
    response = Column(JSONB, nullable=False)  # {"content":..., "parsed":..., "tool_calls":...}
    usage = Column(JSONB, nullable=False, default=dict)
    created_at = TS(nullable=False, default=now)
    hits = Column(Integer, nullable=False, default=0)


class Budget(WorkspaceKeyed, PrivateResource, Base):
    __private_run_policy__ = True
    """A cap per scope. scope: global | workflow | source | agent; period: day | month | total."""

    __tablename__ = "budgets"

    id = Column(String, primary_key=True)
    scope = Column(String, nullable=False)
    scope_key = Column(String, nullable=False, default="*")
    period = Column(String, nullable=False, default="day")
    cap_usd = Column(Float, nullable=False)
    # skip_llm (degrade to deterministic path) | hold (queue for next period) | degrade (cheaper profile)
    action = Column(String, nullable=False, default="skip_llm")
    degrade_to = Column(String, nullable=True)  # profile used by `degrade`
    hard = Column(Boolean, nullable=False, default=False)  # admin cap: shrink-only, agents cannot raise
    updated_at = TS(nullable=False, default=now)

    __table_args__ = (UniqueConstraint("workspace_id", "scope", "scope_key", "period", name="uq_budget_scope"),)


class BudgetEvent(WorkspaceKeyed, PrivateResource, Base):
    __private_execution__ = True
    """Every switch to skip/hold/degrade is logged (changedetection RC43)."""

    __tablename__ = "budget_events"

    id = Column(String, primary_key=True)
    ts = TS(nullable=False, default=now, index=True)
    budget_id = Column(String, nullable=False)
    scope = Column(String, nullable=False)
    scope_key = Column(String, nullable=False)
    action = Column(String, nullable=False)
    spent_usd = Column(Float, nullable=False)
    cap_usd = Column(Float, nullable=False)
    ref = Column(JSONB, nullable=False, default=dict)


class HeldCall(WorkspaceKeyed, PrivateResource, Base):
    __private_execution__ = True
    """`hold` budget action: the request is queued and replayed next period."""

    __tablename__ = "llm_held_calls"

    id = Column(String, primary_key=True)
    created_at = TS(nullable=False, default=now)
    request = Column(JSONB, nullable=False)
    status = Column(String, nullable=False, default="held")  # held | replaying | done | failed
    released_at = TS(nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    result = Column(JSONB, nullable=True)  # {call_id, cost_usd, model} once replayed
    error = Column(Text, nullable=True)

    __table_args__ = (Index("idx_held_status", "status", "created_at"),)


class LLMBatch(WorkspaceKeyed, PrivateResource, Base):
    __private_execution__ = True
    """Anthropic Message Batches for backfills."""

    __tablename__ = "llm_batches"

    id = Column(String, primary_key=True)
    provider_batch_id = Column(String, nullable=True)
    result_format = Column(String, nullable=True)
    status = Column(String, nullable=False, default="building")  # building | submitted | ended | failed
    requests = Column(JSONB, nullable=False, default=list)
    results = Column(JSONB, nullable=False, default=dict)
    created_at = TS(nullable=False, default=now)
    ended_at = TS(nullable=True)


class BlockCache(WorkspaceKeyed, PrivateResource, Base):
    __workspace_bulk__ = True
    __private_execution__ = True
    """Block contract ``cache: by_input_hash``: a block whose (block, version, input) hash was already
    computed is skipped and its stored output reused. Successes only (never an Abstain)."""

    __tablename__ = "block_cache"

    key = Column(String, primary_key=True)
    block = Column(String, nullable=False, index=True)
    version = Column(Integer, nullable=False, default=0)
    output = Column(JSONB, nullable=True)
    run_id = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)
    hits = Column(Integer, nullable=False, default=0)


class SpendReservation(WorkspaceKeyed, PrivateResource, Base):
    __private_execution__ = True
    """Durable liability, committed BEFORE dispatch; unknown billing is never silently released."""

    __tablename__ = "spend_reservations"
    id = Column(String, primary_key=True)
    created_at = TS(nullable=False, default=now)
    category = Column(String, nullable=False, default="llm")
    ref = Column(JSONB, nullable=False, default=dict)
    estimate_usd = Column(Float, nullable=False)
    cost_usd = Column(Float, nullable=True)
    eur_minor = Column(Integer, nullable=False)
    fx_usd_eur = Column(Float, nullable=False)
    original_currency = Column(String, nullable=False, default="USD")
    original_amount = Column(Float, nullable=True)
    receipt = Column(String, nullable=True)
    # reserved | uncertain | settled | released
    status = Column(String, nullable=False, default="reserved", index=True)
    settled_at = TS(nullable=True)


class UsageSettings(WorkspaceKeyed, Base):
    """Workspace-wide, admin-managed notification preferences."""
    __tablename__ = "usage_settings"
    id = Column(String, primary_key=True, default="usage")
    alerts_enabled = Column(Boolean, nullable=False, default=True)
    alert_percent = Column(Integer, nullable=False, default=80)
    updated_at = TS(nullable=False, default=now)
