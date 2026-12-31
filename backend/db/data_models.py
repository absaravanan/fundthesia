"""Plane 1 data plane additions: coverage gaps, outbox, push deliveries, site inventories, embeddings,
features, price panels, as-filed fundamentals and the evidence store."""

from __future__ import annotations

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed, WorkspaceOwned

EMBED_DIM = 384


class CoverageGap(WorkspaceKeyed, Base):
    """`NoData` outcome: "source X unavailable for a..b; not evidence of absence". Agents and digests render it."""

    __tablename__ = "coverage_gaps"

    id = Column(String, primary_key=True)
    source = Column(String, nullable=False, index=True)  # connection id / provider / pack source id
    stream = Column(String, nullable=True)
    subject = Column(String, nullable=True)  # entity / ticker
    window_start = TS(nullable=True)
    window_end = TS(nullable=True)
    reason = Column(Text, nullable=False)
    kind = Column(String, nullable=False, default="no_data")  # no_data | unavailable | not_configured
    created_at = TS(nullable=False, default=now)
    resolved_at = TS(nullable=True)


class Outbox(WorkspaceKeyed, Base):
    """Internal events written in the same transaction as the change (ARCHITECTURE §4.1a)."""

    __tablename__ = "outbox"

    id = Column(String, primary_key=True)
    topic = Column(String, nullable=False, index=True)  # unregistered_name | new_card_pdf | identity_changed | channel_broken | ...
    key = Column(String, nullable=True)
    payload = Column(JSONB, nullable=False, default=dict)
    created_at = TS(nullable=False, default=now)
    processed_at = TS(nullable=True)
    handler = Column(String, nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    error = Column(Text, nullable=True)

    __table_args__ = (Index("idx_outbox_pending", "processed_at", "created_at"),)


class PushDelivery(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    """Push receivers (WebSub, HF webhooks, Bluesky Jetstream): a hint, deduped on delivery id."""

    __tablename__ = "push_deliveries"

    id = Column(String, primary_key=True)
    channel = Column(String, nullable=False)  # websub | hf_webhook | jetstream
    delivery_id = Column(String, nullable=False)
    topic = Column(String, nullable=True)
    connection_id = Column(String, nullable=True)
    payload = Column(JSONB, nullable=False, default=dict)
    received_at = TS(nullable=False, default=now)
    enqueued = Column(String, nullable=True)

    __table_args__ = (UniqueConstraint("workspace_id", "channel", "delivery_id", name="uq_push_delivery"),)


class WebSubSubscription(WorkspaceKeyed, Base):
    __tablename__ = "websub_subscriptions"

    topic = Column(String, primary_key=True)
    hub = Column(String, nullable=False)
    connection_id = Column(String, nullable=True)
    secret = Column(String, nullable=False)
    lease_expires_at = TS(nullable=True)
    status = Column(String, nullable=False, default="pending")


class ItemEmbedding(WorkspaceKeyed, Base):
    __tablename__ = "item_embeddings"

    identity = Column(JSONB, nullable=True)
    item_id = Column(String, primary_key=True)
    model = Column(String, primary_key=True)
    vector = Column(Vector(EMBED_DIM), nullable=False)
    created_at = TS(nullable=False, default=now)


class Feature(WorkspaceKeyed, Base):
    __measurement__ = True
    __workflow_parent_column__ = "run_id"
    __workspace_bulk__ = True
    """Point-in-time feature store: every number an agent may quote is computed here by code."""

    __tablename__ = "features"

    id = Column(String, primary_key=True)
    analysis_key = Column(String, nullable=False, default="shared")
    entity = Column(String, nullable=False)
    name = Column(String, nullable=False)
    value = Column(Float, nullable=True)
    value_json = Column(JSONB, nullable=True)
    unit = Column(String, nullable=True)
    as_of = TS(nullable=False)
    available_at = TS(nullable=False)
    source_ev = Column(String, nullable=True)
    producer = Column(String, nullable=False, default="code")
    run_id = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)

    __table_args__ = (
        UniqueConstraint("workspace_id", "analysis_key", "entity", "name", "as_of", "producer", name="uq_feature_point"),
        Index("idx_features_lookup", "entity", "name", "available_at"),
    )


class PriceBar(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    __tablename__ = "price_bars"

    ticker = Column(String, primary_key=True)
    date = Column(Date, primary_key=True)
    open = Column(Float, nullable=True)
    high = Column(Float, nullable=True)
    low = Column(Float, nullable=True)
    close = Column(Float, nullable=False)
    adj_close = Column(Float, nullable=True)
    volume = Column(Float, nullable=True)
    source = Column(String, nullable=False)
    available_at = TS(nullable=False)  # close of that session in UTC


class Fundamental(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    """As-filed fundamentals (edgartools): a restated fact counts only from its filing date."""

    __tablename__ = "fundamentals"

    id = Column(String, primary_key=True)
    cik = Column(String, nullable=False, index=True)
    ticker = Column(String, nullable=True, index=True)
    concept = Column(String, nullable=False)
    period_end = Column(Date, nullable=False)
    period_start = Column(Date, nullable=True)
    value = Column(Float, nullable=False)
    unit = Column(String, nullable=True)
    form = Column(String, nullable=True)
    accession = Column(String, nullable=False)
    filed_at = TS(nullable=False)  # = available_at
    restated = Column(String, nullable=True)  # accession this one supersedes

    __table_args__ = (UniqueConstraint("workspace_id", "cik", "concept", "period_end", "accession", name="uq_fundamental_fact"),)


class Evidence(WorkspaceOwned, PrivateResource, Base):
    """Content-addressed evidence (Trading-R1 RC48 + paper-qa RC11). IDs are assigned by the harness."""

    __tablename__ = "evidence"

    id = Column(String, primary_key=True)  # ev-<sha8>
    kind = Column(String, nullable=False)  # quote | number | table | tool_result | feature | date
    value = Column(JSONB, nullable=False)
    unit = Column(String, nullable=True)
    source_item_id = Column(String, nullable=True, index=True)
    span_start = Column(Integer, nullable=True)
    span_end = Column(Integer, nullable=True)
    url = Column(Text, nullable=True)
    published_at = TS(nullable=True)
    available_at = TS(nullable=True)
    producer = Column(String, nullable=False)  # step:<id> | tool:<name> | feature:<name>
    inputs = Column(JSONB, nullable=False, default=list)  # ev-ids
    run_id = Column(String, nullable=True, index=True)
    meta = Column(JSONB, nullable=False, default=dict)
    created_at = TS(nullable=False, default=now)
    __table_args__ = (CheckConstraint("visibility in ('workspace', 'private') and (visibility <> 'private' or owner_id is not null)", name="ck_evidence_visibility"), ForeignKeyConstraint(["workspace_id", "source_item_id"], ["items.workspace_id", "items.item_id"], name="fk_evidence_source_workspace"))


# ---- plane 6 signal tables (FEATURES C10, C10b, I7, I8, I10) -------------------------------------------------


class LabKpi(WorkspaceKeyed, Base):
    __measurement__ = True
    __workflow_parent_column__ = "run_id"
    __insight_parent_column__ = "insight_id"
    __workspace_bulk__ = True
    """Lab KPI tracker (C10): one point per (lab, metric, as_of, producer); ``basis`` reported | estimate."""

    __tablename__ = "lab_kpis"

    id = Column(String, primary_key=True)
    analysis_key = Column(String, nullable=False, default="shared")
    run_id = Column(String, nullable=True)
    lab = Column(String, nullable=False)
    metric = Column(String, nullable=False)  # arr_usd_bn | funding_usd_bn | open_roles | usd_per_mtok | releases_90d | ...
    value = Column(Float, nullable=True)
    unit = Column(String, nullable=True)
    basis = Column(String, nullable=False, default="estimate")  # reported | estimate
    as_of = TS(nullable=False)
    available_at = TS(nullable=False)
    source_ev = Column(String, nullable=True)
    insight_id = Column(String, nullable=True)
    producer = Column(String, nullable=False, default="code")
    created_at = TS(nullable=False, default=now)

    __table_args__ = (
        UniqueConstraint("workspace_id", "analysis_key", "lab", "metric", "as_of", "producer", name="uq_lab_kpi_point"),
        Index("idx_lab_kpis_lookup", "lab", "metric", "available_at"),
    )


class LabComputeContract(WorkspaceKeyed, Base):
    __measurement__ = True
    __workflow_parent_column__ = "run_id"
    __insight_parent_column__ = "insight_id"
    """Compute-contract ledger (C10b): one observation per (lab, counterparty, insight). ``status`` is the change
    this observation made against the previous one visible at its ``available_at`` (new | changed | delayed |
    cancelled | completed | unchanged); the ledger folds observations as of a date."""

    __tablename__ = "lab_compute_contracts"

    id = Column(String, primary_key=True)
    analysis_key = Column(String, nullable=False, default="shared")
    run_id = Column(String, nullable=True)
    lab = Column(String, nullable=False, index=True)
    counterparty = Column(String, nullable=False, index=True)
    capacity_mw = Column(Float, nullable=True)
    usd = Column(Float, nullable=True)
    usd_per_mw = Column(Float, nullable=True)
    term_years = Column(Float, nullable=True)
    prepaid_share = Column(Float, nullable=True)
    site = Column(String, nullable=True)
    power_status = Column(String, nullable=True)
    start_date = Column(Date, nullable=True)
    status = Column(String, nullable=False, default="new")
    changes = Column(JSONB, nullable=False, default=dict)  # {field: {before, after}}
    basis = Column(String, nullable=False, default="estimate")
    insight_id = Column(String, nullable=False)
    evidence = Column(JSONB, nullable=False, default=list)
    available_at = TS(nullable=False)
    created_at = TS(nullable=False, default=now)

    __table_args__ = (UniqueConstraint("workspace_id", "analysis_key", "lab", "counterparty", "insight_id", name="uq_contract_observation"),)


class ModelBenchmark(WorkspaceKeyed, Base):
    __measurement__ = True
    __workflow_parent_column__ = "run_id"
    __insight_parent_column__ = "insight_id"
    __workspace_bulk__ = True
    """Price–performance ledger (I7): (model, benchmark, score, $/Mtok in/out, licence, source, available_at).
    Price-only rows use ``benchmark = '_price'``."""

    __tablename__ = "model_benchmarks"

    id = Column(String, primary_key=True)
    analysis_key = Column(String, nullable=False, default="shared")
    run_id = Column(String, nullable=True)
    insight_id = Column(String, nullable=True)
    model = Column(String, nullable=False)
    lab = Column(String, nullable=True)
    benchmark = Column(String, nullable=False)
    protocol = Column(JSONB, nullable=False, default=dict)
    score = Column(Float, nullable=True)
    usd_in = Column(Float, nullable=True)
    usd_out = Column(Float, nullable=True)
    usd_per_mtok = Column(Float, nullable=True)  # blended 3:1 input:output
    licence = Column(String, nullable=True)
    source = Column(String, nullable=False)  # insight:<id> | item:<id> | stack
    source_ev = Column(String, nullable=True)
    available_at = TS(nullable=False)
    created_at = TS(nullable=False, default=now)

    __table_args__ = (
        UniqueConstraint("workspace_id", "analysis_key", "model", "benchmark", "source", name="uq_model_benchmark"),
        Index("idx_model_benchmarks_lookup", "model", "benchmark", "available_at"),
    )


class ReadCursor(WorkspaceKeyed, Base):
    __private_actor_column__ = "user_id"
    __workspace_bulk__ = True
    """Per-user read cursor for the catch-up brief (I10)."""

    __tablename__ = "read_cursors"

    user_id = Column(String, primary_key=True)
    scope = Column(String, primary_key=True, default="feed")
    read_at = TS(nullable=False)
    updated_at = TS(nullable=False, default=now)


class ExperimentCard(WorkspaceKeyed, Base):
    __measurement__ = True
    __workflow_parent_column__ = "run_id"
    __insight_parent_column__ = "insight_id"
    __table_args__ = (UniqueConstraint("workspace_id", "analysis_key", "insight_id", name="uq_experiment_insight"),)
    """Experiment card on a TRIAL verdict (I8); the outcome is logged back."""

    __tablename__ = "experiment_cards"

    id = Column(String, primary_key=True)
    analysis_key = Column(String, nullable=False, default="shared")
    run_id = Column(String, nullable=True)
    insight_id = Column(String, nullable=False)
    model = Column(String, nullable=True)
    hypothesis = Column(Text, nullable=False)
    eval_suite = Column(String, nullable=False)
    dataset = Column(String, nullable=True)
    expected_cost_usd = Column(Float, nullable=True)
    success_threshold = Column(JSONB, nullable=False, default=dict)
    time_box_days = Column(Integer, nullable=False, default=5)
    status = Column(String, nullable=False, default="proposed")  # proposed | running | passed | failed | abandoned
    outcome = Column(JSONB, nullable=True)
    owner = Column(String, nullable=True)
    evidence_ids = Column(JSONB, nullable=False, default=list)
    created_at = TS(nullable=False, default=now)
    decided_at = TS(nullable=True)


class SourceRevision(WorkspaceOwned, Base):
    __workspace_bulk__ = True
    """Immutable capture of the normalized representation at the time we observed these bytes."""
    __tablename__ = "source_revisions"
    id = Column(String, primary_key=True)
    item_id = Column(String, nullable=False, index=True)
    content_digest = Column(String, nullable=False)
    observed_at = TS(nullable=False)
    public_available_at = TS(nullable=True)
    availability_basis = Column(JSONB, nullable=False, default=dict)
    snapshot = Column(JSONB, nullable=False)
    __table_args__ = (UniqueConstraint("workspace_id", "item_id", "content_digest", name="uq_source_revision"), ForeignKeyConstraint(["workspace_id", "item_id"], ["items.workspace_id", "items.item_id"], name="fk_revision_source_workspace"))
