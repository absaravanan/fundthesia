"""Register discovery funnel (ARCHITECTURE §4.1b): deterministic sources → candidate rows → score.

source → ``register_candidates`` (with evidence) → dedupe against the register → candidate score →
register agent (top-N per daily cycle) → changelog → reconciler. Signals are deterministic; decisions are
the agent's. The score only orders the inbox.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.kg_models import Candidate, Identity, Node
from db.types import new_id, now
from services.kg.register import find_by_name
from services.kg.resolve import norm

WEIGHTS = {"sources": 1.0, "linked": 1.5, "output": 0.5, "exposure": 1.2, "recency": 0.3}
EXPIRE_DAYS = 60


def key_for(kind: str, name: str) -> str:
    return f"{kind}:{norm(name)}"


def add_candidate(db: Session, *, kind: str, name: str, source: str, evidence: dict[str, Any],
                  linked_entity: str | None = None, features: dict[str, Any] | None = None) -> Candidate | None:
    """Dedupe against the register first; an already-registered entity is not a candidate."""
    from services.kg.semantic import enabled
    semantic_mode = enabled(db)
    if semantic_mode:
        features = {**(features or {}), "semantic_decision": True}
    if not semantic_mode and kind in ("lab", "person", "stealth") and find_by_name(db, name, kinds=[kind if kind != "stealth" else "lab"]):
        return None
    key = key_for(kind, name)
    c = db.execute(select(Candidate).where(Candidate.kind == kind, Candidate.key == key)).scalar_one_or_none()
    if c is None:
        c = Candidate(id=new_id("cand"), kind=kind, key=key, name=name, sources=[source], evidence=[evidence],
                      features=features or {}, linked_entity=linked_entity)
        db.add(c)
    else:
        if c.status == "rejected":
            return c
        if source not in c.sources:
            c.sources = [*c.sources, source]
        c.evidence = [*c.evidence, evidence][-20:]
        c.features = {**(c.features or {}), **(features or {})}
        c.linked_entity = c.linked_entity or linked_entity
        c.last_evidence_at = now()
        if c.status == "expired":
            c.status = "open"
    c.score = score(c)
    db.flush()
    return c


def score(c: Candidate) -> float:
    f = c.features or {}
    if f.get("semantic_decision"):
        return float(f.get("llm_importance") or 0)
    s = WEIGHTS["sources"] * len(set(c.sources))
    s += WEIGHTS["linked"] * (1 if c.linked_entity else 0)
    s += WEIGHTS["output"] * min(float(f.get("recent_output", 0)), 5)
    s += WEIGHTS["exposure"] * (1 if f.get("touches_exposure") else 0)
    return round(s, 3)


def inbox(db: Session, *, limit: int = 30, kind: str | None = None) -> list[Candidate]:
    q = select(Candidate).where(Candidate.status == "open")
    if kind:
        q = q.where(Candidate.kind == kind)
    return list(db.execute(q.order_by(Candidate.score.desc(), Candidate.first_seen).limit(limit)).scalars())


def decide(db: Session, cand_id: str, status: str, *, entity: str | None = None) -> Candidate:
    c = db.get(Candidate, cand_id)
    c.status, c.decided_at, c.linked_entity = status, now(), entity or c.linked_entity
    db.flush()
    return c


def expire_stale(db: Session) -> int:
    cutoff = now() - timedelta(days=EXPIRE_DAYS)
    rows = db.execute(select(Candidate).where(Candidate.status == "open", Candidate.last_evidence_at < cutoff)
                      ).scalars().all()
    for c in rows:
        c.status = "expired"
    return len(rows)


# ---------------------------------------------------------------------------
# Deterministic discovery sources (each is a diff of lists we already fetch)
# ---------------------------------------------------------------------------


def from_epoch_models(db: Session, rows: Iterable[dict[str, Any]]) -> int:
    """Epoch notable-models CSV rows: {model, organization, publication_date, ...}."""
    n = 0
    for r in rows:
        for org in [o.strip() for o in str(r.get("organization") or r.get("Organization") or "").split(",") if o.strip()]:
            if add_candidate(db, kind="lab", name=org, source="epoch_notable_models",
                             evidence={"model": r.get("model") or r.get("Model"), "date": r.get("publication_date")}):
                n += 1
    return n


def from_hf_trending(db: Session, models: Iterable[dict[str, Any]], top_k: int = 30) -> int:
    n = 0
    for m in list(models)[:top_k]:
        org = (m.get("id") or "").split("/")[0]
        if org and add_candidate(db, kind="lab", name=org, source="hf_trending",
                                 evidence={"model": m.get("id"), "likes": m.get("likes")}):
            n += 1
    return n


def from_openrouter_models(db: Session, models: Iterable[dict[str, Any]], known_providers: set[str]) -> int:
    n = 0
    for m in models:
        provider = (m.get("id") or "").split("/")[0]
        if provider and provider not in known_providers and add_candidate(
                db, kind="lab", name=provider, source="openrouter_providers", evidence={"model": m.get("id")}):
            n += 1
    return n


def from_coauthors(db: Session, person_id: str, coauthors: Iterable[dict[str, Any]]) -> int:
    n = 0
    for c in coauthors:
        if add_candidate(db, kind="person", name=c["name"], source="coauthors", linked_entity=person_id,
                         evidence={"paper": c.get("paper"), "with": person_id},
                         features={"recent_output": c.get("papers", 1)}):
            n += 1
    return n


def from_card_contributors(db: Session, lab_id: str, names: Iterable[str], card: str) -> int:
    n = 0
    for name in names:
        if add_candidate(db, kind="person", name=name, source="card_contributors", linked_entity=lab_id,
                         evidence={"card": card}, features={"card_contributor": True}):
            n += 1
    return n


def from_form_d(db: Session, filings: Iterable[dict[str, Any]], alumni_names: set[str]) -> int:
    """SEC Form D: a new issuer whose related persons include lab alumni → stealth/spinout candidate."""
    n = 0
    for f in filings:
        persons = {norm(p) for p in f.get("related_persons", [])}
        hits = persons & {norm(a) for a in alumni_names}
        if hits and add_candidate(db, kind="stealth", name=f["issuer"], source="form_d",
                                  evidence={"accession": f.get("accession"), "alumni": sorted(hits)},
                                  features={"touches_exposure": False}):
            n += 1
    return n


def unregistered_name(db: Session, name: str, *, kind: str, insight_id: str) -> Candidate | None:
    """Outbox handler: the extractor attributed a claim to a name we do not track."""
    return add_candidate(db, kind=kind, name=name, source="extraction", evidence={"insight": insight_id})


def known_handles(db: Session, platform: str) -> set[str]:
    return {h.lower() for h in db.execute(select(Identity.handle).where(Identity.platform == platform)).scalars()}


def lab_names(db: Session) -> set[str]:
    return {norm(n) for n in db.execute(select(Node.name).where(Node.kind == "lab")).scalars()}
