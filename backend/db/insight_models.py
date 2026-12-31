"""Plane 5–6 records: stories, extractions, insights (v3 contract + revisions), governance, products."""

from __future__ import annotations

from sqlalchemy import Boolean, Column, FetchedValue, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.watch_history import install as install_watch_history
from db.workspace import PrivateResource, WorkspaceOwned
from infra.workspace import workspace_id as current_workspace_id


class Story(WorkspaceOwned, Base):
    __workflow_parent_column__ = "run_id"
    __tablename__ = "stories"

    namespace = Column(String, nullable=False, default="live:frontier", index=True)

    id = Column(String, primary_key=True)
    run_id = Column(String, nullable=True, index=True)
    pack = Column(String, nullable=False, default="frontier")
    title = Column(Text, nullable=False)
    canonical_url = Column(Text, nullable=True)
    url_hash = Column(String, nullable=True, index=True)
    entities = Column(JSONB, nullable=False, default=list)
    first_seen_at = TS(nullable=False, default=now)
    last_seen_at = TS(nullable=False, default=now)
    available_at = TS(nullable=True, index=True)  # earliest member available_at
    source_count = Column(Integer, nullable=False, default=1)
    independent_sources = Column(Integer, nullable=False, default=1)
    triage = Column(JSONB, nullable=True)  # {label, probs, model, prompt_ref}
    status = Column(String, nullable=False, default="open")  # open | suppressed | insight | closed
    embedding_context = Column(JSONB, nullable=True)
    centroid = Column(JSONB, nullable=True)  # embedding centroid (list) for clustering


class StoryItem(WorkspaceOwned, Base):
    __story_parent_column__ = "story_id"
    __tablename__ = "story_items"

    story_id = Column(String, primary_key=True)
    item_id = Column(String, primary_key=True)
    similarity = Column(Float, nullable=True)
    joined_by = Column(String, nullable=False, default="url")  # url | embedding | seed
    added_at = TS(nullable=False, default=now)


class StoryTimeline(WorkspaceOwned, Base):
    __workflow_parent_column__ = "run_id"
    __story_parent_column__ = "story_id"
    """Per run: rank, source count, first/last seen → new / rising / fading markers (TrendRadar RC25)."""

    __tablename__ = "story_timeline"

    story_id = Column(String, primary_key=True)
    run_id = Column(String, primary_key=True)
    rank = Column(Integer, nullable=True)
    source_count = Column(Integer, nullable=False, default=1)
    marker = Column(String, nullable=True)  # new | rising | fading | steady
    at = TS(nullable=False, default=now)


class Extraction(WorkspaceOwned, Base):
    __workflow_parent_column__ = "run_id"
    __story_parent_column__ = "story_id"
    """Reader output per story (tool-less reader): facts + insight draft fields, or an abstention."""

    __tablename__ = "extractions"

    id = Column(String, primary_key=True)
    story_id = Column(String, nullable=False, index=True)
    item_ids = Column(JSONB, nullable=False, default=list)
    reader = Column(String, nullable=False)
    insight_type = Column(String, nullable=True)
    prompt_ref = Column(String, nullable=True)
    output = Column(JSONB, nullable=True)
    status = Column(String, nullable=False)  # ok | abstain
    abstain_reason = Column(Text, nullable=True)
    run_id = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)


class Insight(WorkspaceOwned, Base):
    __workflow_parent_column__ = "run_id"
    __story_parent_column__ = "story_id"
    """The v3 Insight contract, plus revisions (review improvement)."""

    __tablename__ = "insights"

    history = Column(JSONB, nullable=False, default=list, server_default="[]", server_onupdate=FetchedValue())

    namespace = Column(String, nullable=False, default="live:frontier", index=True)

    id = Column(String, primary_key=True)
    story_id = Column(String, nullable=False, index=True)
    pack = Column(String, nullable=False, default="frontier")
    type = Column(String, nullable=False, index=True)
    type_version = Column(Integer, nullable=True)
    claim = Column(Text, nullable=False)
    entities = Column(JSONB, nullable=False, default=list)
    citations = Column(JSONB, nullable=False, default=list)  # [{text, ev: [ids], status: ok|struck, reason}]
    evidence_ids = Column(JSONB, nullable=False, default=list)
    exposure_paths = Column(JSONB, nullable=False, default=list)
    thesis_impacts = Column(JSONB, nullable=False, default=list)  # [{thesis, pillar, impact, ev}]
    forecast = Column(JSONB, nullable=True)  # {ticker, direction, horizon_days, p, basis}
    falsifier = Column(Text, nullable=True)
    swing_factor = Column(Text, nullable=True)
    audience_takes = Column(JSONB, nullable=False, default=dict)  # {investment: {...}, ai_team: {...}}
    technical_detail = Column(Text, nullable=True)
    novelty_note = Column(Text, nullable=True)
    confidence = Column(Float, nullable=True)
    data_limitations = Column(JSONB, nullable=False, default=list)
    coverage_gaps = Column(JSONB, nullable=False, default=list)
    themes = Column(JSONB, nullable=False, default=list)
    features = Column(JSONB, nullable=False, default=dict)
    tier = Column(String, nullable=True, index=True)  # critical | high | medium | low
    tier_rationale = Column(Text, nullable=True)
    score_version = Column(String, nullable=True)
    order_key = Column(JSONB, nullable=True)  # fixed tie-break: corroboration, novelty, recency
    # draft | verified | caveated | published | suppressed | retracted
    status = Column(String, nullable=False, default="draft", index=True)
    field_status = Column(JSONB, nullable=False, default=dict)  # T4 per field: publishable|caveated|blocked
    debate_ref = Column(String, nullable=True)
    revision = Column(Integer, nullable=False, default=1)
    supersedes_id = Column(String, nullable=True)
    change_kind = Column(String, nullable=False, default="new")  # new | update | correction | retraction
    available_at = TS(nullable=True, index=True)
    published_at = TS(nullable=True)
    run_id = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)
    __table_args__ = (UniqueConstraint("workspace_id", "id", name="uq_insight_workspace_id"),)


class WhyFlagged(WorkspaceOwned, Base):
    __insight_parent_column__ = "insight_id"
    """The engine's trace (rows fired), not an LLM explanation."""

    __tablename__ = "why_flagged"

    insight_id = Column(String, primary_key=True)
    features = Column(JSONB, nullable=False, default=dict)
    gates = Column(JSONB, nullable=False, default=dict)
    materiality = Column(JSONB, nullable=False, default=dict)  # {row, rationale, inputs}
    routing = Column(JSONB, nullable=False, default=dict)  # per audience
    exposure_path = Column(JSONB, nullable=True)
    score_version = Column(String, nullable=False)
    created_at = TS(nullable=False, default=now)


class SuppressionLog(WorkspaceOwned, Base):
    __workflow_parent_column__ = "run_id"
    __tablename__ = "suppression_log"

    id = Column(String, primary_key=True)
    unit_kind = Column(String, nullable=False)  # item | story | insight | claim | alert
    unit_id = Column(String, nullable=False, index=True)
    step = Column(String, nullable=False)
    rule = Column(String, nullable=False)  # rule id / check name that fired
    reason = Column(Text, nullable=False)
    detail = Column(JSONB, nullable=False, default=dict)
    audience = Column(String, nullable=True)
    run_id = Column(String, nullable=True, index=True)
    rescued_by = Column(String, nullable=True)  # Filtered view rescue → gate-recall labels
    rescued_at = TS(nullable=True)
    created_at = TS(nullable=False, default=now, index=True)


class Alert(WorkspaceOwned, Base):
    __insight_parent_column__ = "insight_id"
    __tablename__ = "alerts"

    namespace = Column(String, nullable=False, default="live:frontier", index=True)
    id = Column(String, primary_key=True)
    insight_id = Column(String, nullable=False, index=True)
    story_id = Column(String, nullable=False)
    audience = Column(String, nullable=False)
    rule = Column(String, nullable=False)
    title = Column(Text, nullable=False)
    body = Column(Text, nullable=False)
    action = Column(JSONB, nullable=False, default=dict)  # action block for the audience
    writer = Column(String, nullable=False, default="code")  # code | alert_writer
    status = Column(String, nullable=False, default="pending")  # pending | sent | held | suppressed | frozen
    hold_until = TS(nullable=True)
    as_of = TS(nullable=True, index=True)  # the run clock's as_of: dup guard / caps compare on this (replay-safe)
    delivery = Column(JSONB, nullable=False, default=dict)  # per channel: {inbox, email, slack, webhook}
    created_at = TS(nullable=False, default=now)
    sent_at = TS(nullable=True)


class FollowUp(WorkspaceOwned, Base):
    __insight_parent_column__ = "insight_id"
    __optional_actor_column__ = "owner"
    """Opened from falsifiers, catalysts and debate cruxes; matched against new insights (watch conditions)."""

    __tablename__ = "follow_ups"

    id = Column(String, primary_key=True)
    insight_id = Column(String, nullable=True, index=True)
    kind = Column(String, nullable=False)  # falsifier | catalyst | crux | watch | question
    text = Column(Text, nullable=False)
    entities = Column(JSONB, nullable=False, default=list)
    rule = Column(JSONB, nullable=True)  # watch condition: {entities, types, keywords, feature, op, value}
    owner = Column(String, nullable=True)
    due_at = TS(nullable=True)
    status = Column(String, nullable=False, default="open")  # open | confirmed | refuted | expired | closed
    matched_insight_id = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)
    reopened_at = TS(nullable=True)  # rearmed watches only consider subsequent insights
    closed_at = TS(nullable=True)
    history = Column(JSONB, nullable=False, server_default="[]", server_onupdate=FetchedValue())


install_watch_history(FollowUp.__table__)


class InsightLedger(WorkspaceOwned, Base):
    __insight_parent_column__ = "insight_id"
    """Hash-chained, append-only record of every insight revision and publish (RC28)."""

    __tablename__ = "insight_ledger"

    workspace_id = Column(String, ForeignKey("workspaces.id"), primary_key=True, default=current_workspace_id, index=True)
    seq = Column(Integer, primary_key=True, autoincrement=False)
    insight_id = Column(String, nullable=False, index=True)
    revision = Column(Integer, nullable=False)
    event = Column(String, nullable=False)  # created | revised | published | suppressed | corrected | retracted | frozen_alert
    payload_hash = Column(String, nullable=False)
    prompt_keys = Column(JSONB, nullable=False, default=list)
    prev_hash = Column(String, nullable=False, default="")
    row_hash = Column(String, nullable=False)
    at = TS(nullable=False, default=now)


class FrozenAlert(WorkspaceOwned, Base):
    __insight_parent_column__ = "insight_id"
    """What exactly was sent: immutable copy for L5 forward tests and audit."""

    __tablename__ = "frozen_alerts"

    alert_id = Column(String, primary_key=True)
    insight_id = Column(String, nullable=False)
    audience = Column(String, nullable=False)
    body = Column(Text, nullable=False)
    forecast = Column(JSONB, nullable=True)
    row_hash = Column(String, nullable=False)
    frozen_at = TS(nullable=False, default=now)


class DecisionLog(WorkspaceOwned, Base):
    __insight_parent_column__ = "insight_id"
    """Forecasts frozen at publish time (hash-chained); settled by the outcome loop (M8)."""

    __tablename__ = "decision_log"

    namespace = Column(String, nullable=False, default="live:frontier", index=True)

    workspace_id = Column(String, ForeignKey("workspaces.id"), primary_key=True, default=current_workspace_id, index=True)
    seq = Column(Integer, primary_key=True, autoincrement=False)
    id = Column(String, nullable=False, unique=True)
    insight_id = Column(String, nullable=False, index=True)
    source = Column(String, nullable=False, default="single")  # single | bull | bear | judge
    agent = Column(String, nullable=True)
    prompt_ref = Column(String, nullable=True)
    insight_type = Column(String, nullable=True)
    ticker = Column(String, nullable=True)
    direction = Column(String, nullable=True)  # up | down | flat
    p = Column(Float, nullable=True)
    horizon_days = Column(Integer, nullable=True)
    t0 = TS(nullable=False)  # day 0 per exchange calendar
    frozen_at = TS(nullable=False, default=now)
    capture_version = Column(Integer, nullable=False, default=1, server_default='1')
    forecast_context = Column(JSONB, nullable=False, default=dict, server_default='{}')
    prev_hash = Column(String, nullable=False, default="")
    row_hash = Column(String, nullable=False)
    settled_at = TS(nullable=True)
    outcome = Column(JSONB, nullable=True)  # {S_h, AR_h, sigma20, bucket, hit}
    lesson = Column(Text, nullable=True)


class Feedback(WorkspaceOwned, Base):
    __insight_parent_column__ = "insight_id"
    __tablename__ = "feedback"

    id = Column(String, primary_key=True)
    insight_id = Column(String, nullable=False, index=True)
    user_id = Column(String, nullable=False)
    audience = Column(String, nullable=True)
    vote = Column(Integer, nullable=False)  # +1 / -1
    reason = Column(Text, nullable=True)
    action = Column(String, nullable=True)  # acted | muted | snoozed | useful | wrong
    created_at = TS(nullable=False, default=now)


class Correction(WorkspaceOwned, Base):
    __insight_parent_column__ = "insight_id"
    __tablename__ = "corrections"

    id = Column(String, primary_key=True)
    insight_id = Column(String, nullable=False, index=True)
    superseded_id = Column(String, nullable=False)
    kind = Column(String, nullable=False)  # correction | retraction
    note = Column(Text, nullable=False)
    cited_by = Column(JSONB, nullable=False, default=list)  # [{product_id, kind, key, period}] that cited the old one
    detail = Column(JSONB, nullable=False, default=dict)  # {reason, trigger, material: [...]}
    created_at = TS(nullable=False, default=now)


class Watchlist(WorkspaceOwned, Base):
    __private_actor_column__ = "user_id"
    __tablename__ = "watchlists"

    id = Column(String, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    entities = Column(JSONB, nullable=False, default=list)
    tickers = Column(JSONB, nullable=False, default=list)
    muted_types = Column(JSONB, nullable=False, default=list)
    created_at = TS(nullable=False, default=now)

    __table_args__ = (UniqueConstraint("workspace_id", "user_id", "name", name="uq_watchlist"),)


class Product(WorkspaceOwned, Base):
    __workflow_parent_column__ = "run_id"
    """Digests, memos, notes, reviews: one row per rendered product (M6)."""

    __tablename__ = "products"

    namespace = Column(String, nullable=False, default="live:frontier", index=True)

    id = Column(String, primary_key=True)
    kind = Column(String, nullable=False, index=True)  # note | digest | memo | book_review | thesis_review | catch_up | radar
    key = Column(String, nullable=False)  # digest key / thesis id / ...
    audience = Column(String, nullable=True)
    period = Column(String, nullable=True)
    title = Column(Text, nullable=False)
    body = Column(Text, nullable=False)  # rendered markdown with footnotes
    sections = Column(JSONB, nullable=False, default=dict)
    evidence_ids = Column(JSONB, nullable=False, default=list)
    insight_ids = Column(JSONB, nullable=False, default=list)
    lint = Column(JSONB, nullable=False, default=dict)
    verify = Column(JSONB, nullable=False, default=dict)
    language = Column(String, nullable=False, default="en")
    status = Column(String, nullable=False, default="draft")  # draft | published | blocked | nothing_material
    run_id = Column(String, nullable=True)
    writer = Column(String, nullable=True)
    approved_by = Column(String, nullable=True)  # HITL publish (deep-dive memo)
    created_at = TS(nullable=False, default=now)
    published_at = TS(nullable=True)

    __table_args__ = (Index("idx_products_kind_key", "kind", "key", "created_at"),)


class Debate(PrivateResource, WorkspaceOwned, Base):
    __insight_parent_column__ = "insight_id"
    __tablename__ = "debates"

    id = Column(String, primary_key=True)
    insight_id = Column(String, nullable=False, index=True)
    trigger = Column(String, nullable=False)
    pack = Column(JSONB, nullable=False, default=list)  # frozen evidence ids
    bull = Column(JSONB, nullable=True)
    bear = Column(JSONB, nullable=True)
    rebuttals = Column(JSONB, nullable=True)
    struck = Column(JSONB, nullable=False, default=list)
    judge = Column(JSONB, nullable=True)  # {lean, p, width, cruxes, falsifiers, model}
    risk_veto = Column(JSONB, nullable=True)
    shadow = Column(Boolean, nullable=False, default=True)
    cost_usd = Column(Float, nullable=False, default=0.0)
    created_at = TS(nullable=False, default=now)
