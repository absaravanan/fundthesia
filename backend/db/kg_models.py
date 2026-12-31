"""Fund knowledge graph and register (HARNESS §3.1, ARCHITECTURE §4.1), bitemporal.

Every fact row carries ``valid_from/valid_to`` (when it was true) and ``recorded_at/superseded_at``
(when we knew it). Tables are append-only: a correction closes the old row and adds a new one, so
``as_of(d)`` returns rows valid on d **and** recorded on or before d.
"""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    FetchedValue,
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
from db.workspace import WorkspaceKeyed

NODE_KINDS = ("fund", "mandate", "position", "instrument", "issuer", "private_company", "lab", "person", "theme",
              "thesis", "pillar", "org", "stealth")
STATUSES = ("core", "watch", "candidate", "retired")


def _bitemporal():
    return dict(
        valid_from=TS(nullable=True),
        valid_to=TS(nullable=True),
        recorded_at=TS(nullable=False, default=now),
        superseded_at=TS(nullable=True),
    )


class Node(WorkspaceKeyed, Base):
    __tablename__ = "kg_nodes"

    history = Column(JSONB, nullable=False, default=list, server_default="[]", server_onupdate=FetchedValue())

    id = Column(String, primary_key=True)  # stable, never reused (CRSP/FIGI rule)
    kind = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    pack = Column(String, nullable=False, default="frontier")
    tier = Column(Integer, nullable=True)
    attrs = Column(JSONB, nullable=False, default=dict)  # aliases, tickers, cik, region, …
    redirect_to = Column(String, nullable=True)  # merge = redirect
    created_at = TS(nullable=False, default=now)


class Edge(WorkspaceKeyed, Base):
    __tablename__ = "kg_edges"

    history = Column(JSONB, nullable=False, default=list, server_default="[]", server_onupdate=FetchedValue())

    id = Column(String, primary_key=True)
    src = Column(String, nullable=False, index=True)
    dst = Column(String, nullable=False, index=True)
    # holds | in | issued_by | listed_on | exposure | member | sensitivity | about | pillar_of | benchmark | invested_in
    kind = Column(String, nullable=False)
    attrs = Column(JSONB, nullable=False, default=dict)  # direction, weight, disclosed|estimated, edge_type parent|economic
    source_ev = Column(String, nullable=True)
    valid_from = TS(nullable=True)
    valid_to = TS(nullable=True)
    recorded_at = TS(nullable=False, default=now)
    superseded_at = TS(nullable=True)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "src"], ["kg_nodes.workspace_id", "kg_nodes.id"], name="fk_edge_src_workspace"), ForeignKeyConstraint(["workspace_id", "dst"], ["kg_nodes.workspace_id", "kg_nodes.id"], name="fk_edge_dst_workspace"), Index("idx_edges_kind", "kind", "src"),)


class RegisterMembership(WorkspaceKeyed, Base):
    __tablename__ = "register_membership"

    id = Column(String, primary_key=True)
    node_id = Column(String, nullable=False, index=True)
    status = Column(String, nullable=False)  # core | watch | candidate | retired
    rationale = Column(Text, nullable=True)
    valid_from = TS(nullable=True)
    valid_to = TS(nullable=True)
    recorded_at = TS(nullable=False, default=now)
    superseded_at = TS(nullable=True)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "node_id"], ["kg_nodes.workspace_id", "kg_nodes.id"], name="fk_registermembership_node_id_workspace"),)


class Affiliation(WorkspaceKeyed, Base):
    __tablename__ = "affiliations"

    id = Column(String, primary_key=True)
    person_id = Column(String, nullable=False, index=True)
    org_id = Column(String, nullable=False, index=True)
    role = Column(String, nullable=True)
    source = Column(String, nullable=True)
    confidence = Column(Integer, nullable=False, default=80)
    valid_from = TS(nullable=True)
    valid_to = TS(nullable=True)
    recorded_at = TS(nullable=False, default=now)
    superseded_at = TS(nullable=True)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "person_id"], ["kg_nodes.workspace_id", "kg_nodes.id"], name="fk_affiliation_person_id_workspace"), ForeignKeyConstraint(["workspace_id", "org_id"], ["kg_nodes.workspace_id", "kg_nodes.id"], name="fk_affiliation_org_id_workspace"),)


class Identity(WorkspaceKeyed, Base):
    __tablename__ = "identities"

    id = Column(String, primary_key=True)
    node_id = Column(String, nullable=False, index=True)
    platform = Column(String, nullable=False)  # github | x | bluesky | orcid | s2 | openalex | hf | site | linkedin
    handle = Column(String, nullable=False)
    numeric_id = Column(String, nullable=True)  # X / GitHub numeric ids survive renames
    confidence = Column(Integer, nullable=False, default=80)
    anchor = Column(String, nullable=True)  # declared | numeric | s2 | splink | judge
    evidence = Column(JSONB, nullable=False, default=list)
    valid_from = TS(nullable=True)
    valid_to = TS(nullable=True)
    recorded_at = TS(nullable=False, default=now)
    superseded_at = TS(nullable=True)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "node_id"], ["kg_nodes.workspace_id", "kg_nodes.id"], name="fk_identity_node_id_workspace"), Index("idx_identity_handle", "platform", "handle"),)


class Channel(WorkspaceKeyed, Base):
    """Typed channels per entity (blog, card page, pricing, changelog, job board, X, GitHub, HF, EDGAR …).
    The reconciler derives connections, cursors and push subscriptions from these rows."""

    __tablename__ = "channels"

    id = Column(String, primary_key=True)
    node_id = Column(String, nullable=False, index=True)
    type = Column(String, nullable=False)  # blog | cards | pricing | changelog | jobs | x | github | hf | edgar | arxiv | site
    connector_type = Column(String, nullable=False)
    config = Column(JSONB, nullable=False, default=dict)
    cadence = Column(String, nullable=True)  # cron
    reliability = Column(String, nullable=False, default="A")  # Admiralty A–F, G impersonation
    status = Column(String, nullable=False, default="active")  # active | paused | broken | retired
    connection_id = Column(String, nullable=True)
    pack_source = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "node_id"], ["kg_nodes.workspace_id", "kg_nodes.id"], name="fk_channel_node_id_workspace"), UniqueConstraint("workspace_id", "node_id", "type", "connector_type", name="uq_channel"),)


class Claim(WorkspaceKeyed, Base):
    """Fields that change (employer, role, handles, bio) live here with provenance, not as columns."""

    __tablename__ = "claims"

    id = Column(String, primary_key=True)
    entity_id = Column(String, nullable=False, index=True)
    prop = Column(String, nullable=False)
    value = Column(JSONB, nullable=False)
    source_id = Column(String, nullable=True)  # item / evidence / url
    reliability = Column(String, nullable=False, default="C")  # A–F
    confidence = Column(Integer, nullable=False, default=70)
    retrieved_at = TS(nullable=False, default=now)
    first_seen = TS(nullable=False, default=now)
    last_seen = TS(nullable=False, default=now)
    status = Column(String, nullable=False, default="active")  # active | superseded | rejected
    locked = Column(Boolean, nullable=False, default=False)  # human-corrected: competing claims only
    author = Column(String, nullable=False, default="code")
    recorded_at = TS(nullable=False, default=now)

    __table_args__ = (ForeignKeyConstraint(["workspace_id", "entity_id"], ["kg_nodes.workspace_id", "kg_nodes.id"], name="fk_claim_entity_id_workspace"), Index("idx_claims_prop", "entity_id", "prop"),)


class RegisterChangelog(WorkspaceKeyed, Base):
    """Append-only: every register action (agent, code or human) with evidence and rationale.
    Backtests replay this with ``register_as_of``; they never re-run the agent."""

    __tablename__ = "register_changelog"

    id = Column(String, primary_key=True)
    seq = Column(Integer, nullable=False)
    action = Column(String, nullable=False)  # add_entity | add_channel | link_identity | record_affiliation | set_status | merge | judge | revert | seed
    args = Column(JSONB, nullable=False, default=dict)
    evidence = Column(JSONB, nullable=False, default=list)
    rationale = Column(Text, nullable=True)
    actor = Column(String, nullable=False)
    model = Column(String, nullable=True)
    prompt_ref = Column(String, nullable=True)
    outcome = Column(String, nullable=False, default="applied")  # applied | rejected | pending_second_opinion | reverted
    reject_reason = Column(Text, nullable=True)
    valid_from = TS(nullable=True)
    recorded_at = TS(nullable=False, default=now)
    reverted_by = Column(String, nullable=True)


    __table_args__ = (UniqueConstraint("workspace_id", "seq", name="uq_register_changelog_seq"),)

class ResolutionJudgement(WorkspaceKeyed, Base):
    __tablename__ = "resolution_judgements"

    id = Column(String, primary_key=True)
    a = Column(String, nullable=False)
    b = Column(String, nullable=False)
    verdict = Column(String, nullable=False)  # same | not_same | unsure
    by = Column(String, nullable=False)
    evidence = Column(JSONB, nullable=False, default=list)
    score = Column(Float, nullable=True)
    at = TS(nullable=False, default=now)

    __table_args__ = (UniqueConstraint("workspace_id", "a", "b", name="uq_judgement_pair"),)


class Candidate(WorkspaceKeyed, Base):
    """Discovery funnel: source → candidate (with evidence) → dedupe → score → register agent."""

    __tablename__ = "register_candidates"

    id = Column(String, primary_key=True)
    kind = Column(String, nullable=False)  # lab | person | stealth | channel | identity
    key = Column(String, nullable=False)  # normalised dedupe key
    name = Column(String, nullable=False)
    sources = Column(JSONB, nullable=False, default=list)  # discovery sources that found it
    evidence = Column(JSONB, nullable=False, default=list)
    features = Column(JSONB, nullable=False, default=dict)
    score = Column(Float, nullable=False, default=0.0)
    status = Column(String, nullable=False, default="open")  # open | promoted | rejected | expired
    linked_entity = Column(String, nullable=True)
    first_seen = TS(nullable=False, default=now)
    last_evidence_at = TS(nullable=False, default=now)
    decided_at = TS(nullable=True)

    __table_args__ = (UniqueConstraint("workspace_id", "kind", "key", name="uq_candidate_key"),)


class ContributorScore(WorkspaceKeyed, Base):
    """Key-rule features (a)–(d) per person, computed by code for the register agent."""

    __tablename__ = "contributor_scores"

    person_id = Column(String, primary_key=True)
    lab_id = Column(String, primary_key=True)
    founder_or_lead = Column(Boolean, nullable=False, default=False)  # (a)
    card_contributor = Column(Boolean, nullable=False, default=False)  # (b)
    output_share = Column(Float, nullable=False, default=0.0)  # (c) fractional credit, 3y
    output_rank_pct = Column(Float, nullable=True)
    alumni_12m = Column(Boolean, nullable=False, default=False)  # (d)
    key = Column(Boolean, nullable=False, default=False)
    computed_at = TS(nullable=False, default=now)


class ResolutionQueueItem(WorkspaceKeyed, Base):
    __workspace_bulk__ = True
    """Low-confidence person pairs from production entity resolution, queued for the register agent's
    ``judge`` tool (M5). A pair is queued once; the agent's verdict lands in ``resolution_judgements``."""

    __tablename__ = "resolution_queue"

    id = Column(String, primary_key=True)
    a = Column(String, nullable=False)
    b = Column(String, nullable=False)
    probability = Column(Float, nullable=False, default=0.0)
    weight = Column(Float, nullable=True)
    evidence = Column(JSONB, nullable=False, default=list)
    reason = Column(String, nullable=False, default="low_confidence")  # low_confidence | ambiguous_surname | id_remap
    status = Column(String, nullable=False, default="open")  # open | judged | dismissed
    verdict = Column(String, nullable=True)
    created_at = TS(nullable=False, default=now)
    decided_at = TS(nullable=True)

    __table_args__ = (UniqueConstraint("workspace_id", "a", "b", name="uq_resolution_queue_pair"),
                      Index("idx_resolution_queue_open", "status", "probability"))
