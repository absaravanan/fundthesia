"""Claims with provenance and a survivorship rule (ARCHITECTURE §4.1).

* Changing fields (employer, role, handles, bio) are claims, not columns.
* Current view: one value per (entity, prop): a locked (human-corrected) claim wins; otherwise the most
  reliable source (Admiralty A best), then the most recent ``last_seen``.
* A locked claim can never be overwritten: the extractor and the register agent may only add a
  competing claim, which is noted in the changelog (OpenCTI max-confidence rule).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.kg_models import Claim
from db.types import new_id, now
from services.kg.register import log, resolve_id

RELIABILITY_ORDER = "ABCDEFG"


def add(db: Session, *, entity: str, prop: str, value: Any, source_id: str | None = None, reliability: str = "C",
        confidence: int = 70, author: str = "code", seen_at: datetime | None = None) -> Claim:
    if prop.startswith("workspace."):
        raise ValueError("workspace metadata requires the validated entity operation")
    entity = resolve_id(db, entity)
    t = seen_at or now()
    existing = db.execute(select(Claim).where(Claim.entity_id == entity, Claim.prop == prop,
                                              Claim.status == "active")).scalars().all()
    for c in existing:
        if c.value == value and c.source_id == source_id:
            c.last_seen = max(c.last_seen, t)
            db.flush()
            return c
    locked = next((c for c in existing if c.locked), None)
    row = Claim(id=new_id("clm"), entity_id=entity, prop=prop, value=value, source_id=source_id,
                reliability=reliability, confidence=confidence, author=author, first_seen=t, last_seen=t,
                retrieved_at=t)
    db.add(row)
    db.flush()
    if locked is not None and locked.value != value:
        log(db, action="competing_claim", args={"entity": entity, "prop": prop, "value": value,
                                                "locked_value": locked.value}, actor=author,
            rationale="locked claim kept; competing claim recorded")
    return row


def lock(db: Session, *, entity: str, prop: str, value: Any, actor: str, rationale: str = "human correction") -> Claim:
    """Human correction: lock this value; earlier claims stay as history."""
    if prop.startswith("workspace."):
        raise ValueError("workspace metadata requires the validated entity operation")
    entity = resolve_id(db, entity)
    for c in db.execute(select(Claim).where(Claim.entity_id == entity, Claim.prop == prop,
                                            Claim.locked.is_(True))).scalars():
        c.locked = False
        c.status = "superseded"
    row = add(db, entity=entity, prop=prop, value=value, source_id=f"human:{actor}", reliability="A", confidence=100,
              author=actor)
    row.locked = True
    db.flush()
    log(db, action="lock_claim", args={"entity": entity, "prop": prop, "value": value}, actor=actor,
        rationale=rationale)
    return row


def _rank(c: Claim) -> tuple:
    return (0 if c.locked else 1, RELIABILITY_ORDER.find(c.reliability or "F"), -c.last_seen.timestamp(),
            -c.confidence)


def current(db: Session, entity: str, prop: str | None = None, as_of: datetime | None = None) -> dict[str, Any]:
    entity = resolve_id(db, entity)
    q = select(Claim).where(Claim.entity_id == entity, Claim.status.in_(("active", "superseded")))
    if prop:
        q = q.where(Claim.prop == prop)
    if as_of is not None:
        q = q.where(Claim.first_seen <= as_of, Claim.recorded_at <= as_of)
    else:
        q = q.where(Claim.status == "active")
    by_prop: dict[str, list[Claim]] = {}
    for c in db.execute(q).scalars():
        by_prop.setdefault(c.prop, []).append(c)
    out = {}
    for p, cs in by_prop.items():
        best = sorted(cs, key=_rank)[0]
        out[p] = {"value": best.value, "source_id": best.source_id, "reliability": best.reliability,
                  "locked": best.locked, "competing": len({str(c.value) for c in cs}) - 1}
    return out
