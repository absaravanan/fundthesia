"""Deterministic scoring features (ARCHITECTURE §4.4 step 3), cached by content hash:

* ``source_tier``: filing > official (lab domain / verified org handle, Admiralty A) > staff (B) > press (C) >
  social / aggregator (D–F);
* ``corroboration``: independent sources (distinct hosts) in the story;
* ``novelty``: 1 − max cosine to insights of the last 90 days;
* ``exposure``: holding / theme / none, from the exposure map and the fund graph;
* ``person_tier``: best tier among people involved (talent moves).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.data_models import SourceRevision
from db.insight_models import Insight, Story
from db.kg_models import Node
from db.platform_models import SourceItem
from services.features import embeddings
from services.insights.retained import at as retained_at

TIER_ORDER = ["filing", "official", "staff", "press", "social"]
RELIABILITY_TIER = {"A": "official", "B": "staff", "C": "press", "D": "social", "E": "social", "F": "social"}


def source_tier(db: Session, items: list[SourceItem], *, as_of=None) -> str | None:
    best = None
    for it in items:
        if it.kind == "filing" or it.connector_type == "edgar":
            return "filing"
        # Trust is captured with the observed bytes; current connection settings cannot redate it.
        captured = {}
        if not captured and as_of is not None:
            from services.evidence.snapshots import valid
            records = db.scalars(select(SourceRevision).where(SourceRevision.item_id == it.item_id,
                SourceRevision.observed_at <= as_of).order_by(SourceRevision.observed_at.desc()))
            for record in records:
                if valid(record) and record.snapshot.get("text") == it.text and record.snapshot.get("content_hash") == it.content_hash:
                    captured = record.snapshot.get("source_scoring") or {}
                    break
        tier = RELIABILITY_TIER.get(captured.get("reliability"))
        if tier is not None and (best is None or TIER_ORDER.index(tier) < TIER_ORDER.index(best)):
            best = tier
    return best


def novelty(db: Session, text: str, as_of, *, days: int = 90, namespace: str = "live:frontier") -> float | None:
    candidates = list(db.scalars(select(Insight).order_by(Insight.id).limit(1001)))
    if len(candidates) > 1000:
        return None  # A truncated corpus cannot establish novelty.
    prior = []
    from services.evidence.store import get_many
    for current in candidates:
        row = retained_at(current, as_of)
        if row is None or row.namespace != namespace or row.status not in ("published", "verified", "caveated"):
            continue
        if row.available_at is None or not as_of - timedelta(days=days) <= row.available_at <= as_of:
            continue
        sources = get_many(db, row.evidence_ids)
        if len(sources) != len(set(row.evidence_ids)) or not sources:
            return None
        if any(ev.available_at is None or ev.available_at > as_of for ev in sources.values()):
            return None
        prior.append(row.claim)
    if not prior:
        return None
    cohort = embeddings.embed_batch([text, *prior])
    return embeddings.novelty(cohort.vectors[0], list(cohort.vectors[1:]))


def exposure(db: Session, entities: list[str], themes: list[str], as_of) -> tuple[str | None, list[dict[str, Any]]]:
    from services.insights.exposure_scoring import measure
    return measure(db, entities, as_of=as_of)


def entity_tier(db, entities, kind, as_of):
    values = []
    for identity in entities:
        if not identity.startswith(kind + ":"):
            continue
        profile = retained_at(db.get(Node, identity), as_of)
        if profile is None or type(profile.tier) is not int or profile.tier <= 0:
            return None
        values.append(profile.tier)
    return min(values) if values else None


def person_tier(db: Session, entities: list[str], *, as_of=None) -> int | None:
    return entity_tier(db, entities, "person", as_of) if as_of else None


def compute(db: Session, *, story: Story, items: list[SourceItem], draft: dict[str, Any], as_of) -> dict[str, Any]:
    claim = draft.get("claim")
    if not isinstance(claim, str) or not claim.strip():
        raise ValueError("scoring requires the extracted claim")
    ents = list(dict.fromkeys(draft.get("entities") or []))
    exp, paths = exposure(db, ents, draft.get("themes") or [], as_of)
    from services.evidence.store import put
    receipt = put(db, kind="feature", value={"format": "workspace-exposure/v1", "as_of": as_of.isoformat(),
        "exposure": exp, "paths": paths}, producer="code:exposure-score/v1", available_at=as_of,
        inputs=list(dict.fromkeys([*(draft.get("evidence_ids") or []), *[path["holding_source_ev"] for path in paths if path.get("holding_source_ev")]])))
    from services.insights.stories import independent_origins
    return {
        "exposure_method": {"format": "workspace-exposure/v1", "authority_evidence_id": receipt.id},
        "type": draft.get("type"),
        "source_tier": source_tier(db, items, as_of=as_of),
        "corroboration": independent_origins(items),
        "novelty": novelty(db, claim, as_of, namespace=story.namespace),
        "exposure": exp,
        "person_tier": person_tier(db, ents, as_of=as_of) if draft.get("entity_resolution_complete") else None,
        "lab_tier": entity_tier(db, ents, "lab", as_of) if draft.get("entity_resolution_complete") else None,
        "verified_citations": sum(1 for c in draft.get("citations", []) if c.get("status") == "ok"),
        "abstained": bool(draft.get("abstained")),
        "duplicate": bool(draft.get("duplicate")),
        "in_window": bool(draft.get("in_window", True)),
        "contested": bool(draft.get("contested")),
        "_paths": paths,
    }
