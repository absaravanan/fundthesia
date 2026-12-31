"""Plane 7, learning and eval lab: gold labels, trials, eval runs and run cards, scorecards, weights."""

from __future__ import annotations

from sqlalchemy import Boolean, Column, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base
from db.types import TS, now
from db.workspace import PrivateResource, WorkspaceKeyed


class GoldLabel(WorkspaceKeyed, Base):
    __tablename__ = "gold_labels"

    id = Column(String, primary_key=True)
    pack = Column(String, nullable=False, default="frontier")
    story_id = Column(String, nullable=True, index=True)
    item_key = Column(String, nullable=True)  # stable key when the story is not in this DB (fixtures, held-out sets)
    audience = Column(String, nullable=False)
    label = Column(String, nullable=False)  # critical | high | medium | low | irrelevant
    rater = Column(String, nullable=False)  # user:<id> | jury:<model>
    split = Column(String, nullable=False, default="validation")  # validation | held_out | calibration
    event_group = Column(String, nullable=True, index=True)
    note = Column(Text, nullable=True)
    created_at = TS(nullable=False, default=now)

    __table_args__ = (UniqueConstraint("workspace_id", "pack", "story_id", "item_key", "audience", "rater", name="uq_gold"),)


class Trial(WorkspaceKeyed, Base):
    """Trial ledger: hypothesis → config hash → metric on the validation set → decision (by code)."""

    __tablename__ = "trials"

    id = Column(String, primary_key=True)
    hypothesis = Column(Text, nullable=False)
    config = Column(JSONB, nullable=False, default=dict)
    config_hash = Column(String, nullable=False)
    author = Column(String, nullable=False)
    metric = Column(String, nullable=True)
    champion = Column(JSONB, nullable=True)  # {value, ci}
    challenger = Column(JSONB, nullable=True)
    decision = Column(String, nullable=False, default="open")  # open | promoted | rejected
    decided_by = Column(String, nullable=False, default="code")
    reason = Column(Text, nullable=True)
    created_at = TS(nullable=False, default=now)
    decided_at = TS(nullable=True)


class EvalRun(PrivateResource, WorkspaceKeyed, Base):
    """One eval execution; the run card (fingerprint, model ids, prompt versions, cutoff-overlap flag)."""

    __tablename__ = "eval_runs"

    id = Column(String, primary_key=True)
    suite = Column(String, nullable=False)  # L1 | L2 | L3 | L4 | L5 | gate
    level = Column(String, nullable=False)
    fingerprint = Column(String, nullable=False)
    card = Column(JSONB, nullable=False, default=dict)
    metrics = Column(JSONB, nullable=False, default=dict)
    passed = Column(Boolean, nullable=True)
    trial_id = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)


class Scorecard(WorkspaceKeyed, Base):
    """Per source / type / agent / prompt version metrics from settled forecasts and labels."""

    __tablename__ = "scorecards"

    id = Column(String, primary_key=True)
    dimension = Column(String, nullable=False)  # source | type | agent | prompt
    key = Column(String, nullable=False)
    period = Column(String, nullable=False)
    n = Column(Integer, nullable=False, default=0)
    brier = Column(Float, nullable=True)
    hit_rate = Column(Float, nullable=True)
    rank_ic = Column(Float, nullable=True)
    pm_cost = Column(Float, nullable=True)
    t_stat = Column(Float, nullable=True)
    weight = Column(Float, nullable=False, default=1.0)
    proposed_weight = Column(Float, nullable=True)
    detail = Column(JSONB, nullable=False, default=dict)
    created_at = TS(nullable=False, default=now)

    __table_args__ = (UniqueConstraint("workspace_id", "dimension", "key", "period", name="uq_scorecard"),)


class Heartbeat(Base):
    """Local dead-man record (M9): the worker beats every tick; a check run OUTSIDE the worker (API process, host
    cron ``cli ops-check``) alerts ops when the last beat is too old. The external HEARTBEAT_URL ping stays the
    primary dead-man; this is the in-repo, testable mirror of it."""

    __tablename__ = "ops_heartbeats"

    source = Column(String, primary_key=True)  # worker | scheduler | ...
    beat_at = TS(nullable=False, default=now)
    detail = Column(JSONB, nullable=False, default=dict)


class Tombstone(WorkspaceKeyed, Base):
    """GDPR erasure tombstone (ARCHITECTURE §8b): only salted hashes of the purged person's id, names and handles,
    so a register reload or re-ingest can refuse them without keeping the personal data."""

    __tablename__ = "compliance_tombstones"

    hash = Column(String, primary_key=True)
    kind = Column(String, nullable=False)  # node | name | handle
    purged_id = Column(String, nullable=False, index=True)  # hash-of-node-id group key (not the raw id)
    reason = Column(Text, nullable=True)
    created_at = TS(nullable=False, default=now)


class DatasetRelease(WorkspaceKeyed, Base):
    __table_args__ = (UniqueConstraint("workspace_id", "digest", name="uq_dataset_workspace_digest"),)
    __tablename__ = "dataset_releases"
    id = Column(String, primary_key=True)
    pack = Column(String, nullable=False)
    digest = Column(String, nullable=False)
    manifest = Column(JSONB, nullable=False)
    test_opened_at = TS(nullable=True)
    test_result = Column(JSONB, nullable=True)
    created_at = TS(nullable=False, default=now)
