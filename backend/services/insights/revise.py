"""Insight revisions (review improvement): a later development on the same story is a new revision that
supersedes the previous one, with ``change_kind`` new | update | correction | retraction. Corrections and
retractions also land in the public corrections log, with the products (digests, notes, memos) that cited the
superseded insight, so their readers can be told.

A revision is **material** when the tier changes, a new entity appears, or a number changes; only material
updates may alert (routing clamps a non-material update to the digest, ``revision_not_material``). Re-wording
alone is stored as an update but does not re-alert. Retractions come from :func:`retract` (the source was deleted,
or a later verification failed).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.insight_models import Correction, Insight, Product
from db.types import new_id

VISIBLE = ("draft", "verified", "caveated", "published")


def latest_for_story(db: Session, story_id: str) -> Insight | None:
    return db.execute(select(Insight).where(Insight.story_id == story_id, Insight.status != "suppressed")
                      .order_by(Insight.revision.desc()).limit(1)).scalar_one_or_none()


def _numbers(text: str) -> set[tuple[str, float]]:
    from services.verify.numbers import parse

    return {(n.family, round(n.value, 6)) for n in parse(text or "")}


def material_changes(prev: Insight, *, claim: str, tier: str | None = None, entities: list[str] | None = None
                     ) -> list[str]:
    out = []
    if tier is not None and prev.tier and tier != prev.tier:
        out.append(f"tier:{prev.tier}->{tier}")
    new_ents = sorted(set(entities or []) - set(prev.entities or []))
    if new_ents:
        out.append("new_entity:" + ",".join(new_ents[:5]))
    if _numbers(claim) != _numbers(prev.claim):
        out.append("numbers")
    return out


def plan(db: Session, story_id: str, *, claim: str, correction: bool = False, retraction: bool = False,
         tier: str | None = None, entities: list[str] | None = None) -> tuple[int, str | None, str]:
    """Returns (revision, supersedes_id, change_kind). Use :func:`plan_full` for the material-change list."""
    rev, sup, kind, _ = plan_full(db, story_id, claim=claim, correction=correction, retraction=retraction, tier=tier,
                                  entities=entities)
    return rev, sup, kind


def plan_full(db: Session, story_id: str, *, claim: str, correction: bool = False, retraction: bool = False,
              tier: str | None = None, entities: list[str] | None = None
              ) -> tuple[int, str | None, str, list[str] | None]:
    """(revision, supersedes_id, change_kind, material) — ``material`` is None for a new insight."""
    from db.insight_models import Story
    db.execute(select(Story).where(Story.id == story_id).with_for_update()).scalar_one_or_none()
    prev = latest_for_story(db, story_id)
    if prev is None:
        return 1, None, "new", None
    material = material_changes(prev, claim=claim, tier=tier, entities=entities)
    if retraction:
        kind = "retraction"
    elif correction:
        kind = "correction"
    elif prev.claim.strip() == claim.strip() and not material:
        kind = "unchanged"
    else:
        kind = "update"
    return prev.revision + 1, prev.id, kind, material


def citing_products(db: Session, insight_ids: list[str], *, shared_only: bool = False) -> list[dict[str, Any]]:
    out = []
    for iid in insight_ids:
        for p in db.execute(select(Product).where(Product.insight_ids.contains([iid]))).scalars():
            if shared_only:
                from db.workflow_privacy import workflow_is_private
                if workflow_is_private(db, p.run_id):
                    continue
            out.append({"product_id": p.id, "kind": p.kind, "key": p.key, "period": p.period, "insight_id": iid})
    return out


def _chain(db: Session, insight: Insight) -> list[str]:
    """Ids of every earlier revision of the story (products may cite any of them)."""
    return list(db.execute(select(Insight.id).where(Insight.story_id == insight.story_id, Insight.id != insight.id,
                                                    Insight.revision < insight.revision)).scalars().all())


def record_correction(db: Session, insight: Insight, note: str, *, detail: dict[str, Any] | None = None
                      ) -> Correction | None:
    if insight.change_kind not in ("correction", "retraction") or not insight.supersedes_id:
        return None
    from db.workflow_privacy import workflow_is_private
    c = Correction(id=new_id("corr"), insight_id=insight.id, superseded_id=insight.supersedes_id,
                   kind=insight.change_kind, note=note, cited_by=citing_products(db, _chain(db, insight), shared_only=not workflow_is_private(db, insight.run_id)),
                   detail=detail or {})
    db.add(c)
    prev = db.get(Insight, insight.supersedes_id)
    if prev is not None and insight.change_kind == "retraction":
        prev.status = "retracted"
    db.flush()
    return c


def retract(db: Session, insight_id: str, *, reason: str, trigger: str, run_id: str | None = None,
            as_of: Any = None) -> Insight | None:
    """Retract the latest revision of an insight's story: a new ``retraction`` revision (status ``retracted``),
    the old one marked retracted, a corrections-log row with the citing products and a ledger event."""
    from services.verify.ledger import append as ledger_append

    cur = db.get(Insight, insight_id)
    if cur is None:
        return None
    latest = latest_for_story(db, cur.story_id) or cur
    if latest.change_kind == "retraction" or latest.status == "retracted":
        return None
    r = Insight(namespace=latest.namespace, id=new_id("ins"), story_id=latest.story_id, pack=latest.pack, type=latest.type,
                type_version=latest.type_version, claim=f"RETRACTED: {latest.claim}"[:2000], entities=latest.entities,
                citations=latest.citations, evidence_ids=latest.evidence_ids, exposure_paths=latest.exposure_paths,
                thesis_impacts=[], forecast=None, falsifier=None, audience_takes={}, confidence=latest.confidence,
                data_limitations=[*(latest.data_limitations or []), f"retracted: {reason}"[:300]],
                coverage_gaps=latest.coverage_gaps, themes=latest.themes,
                features={**(latest.features or {}), "retraction": {"reason": reason, "trigger": trigger}},
                tier=latest.tier, tier_rationale=f"retraction: {reason}"[:300], score_version=latest.score_version,
                order_key=latest.order_key, status="retracted", field_status={}, revision=latest.revision + 1,
                supersedes_id=latest.id, change_kind="retraction",
                available_at=as_of or latest.available_at, run_id=run_id)
    db.add(r)
    db.flush()
    record_correction(db, r, note=reason, detail={"reason": reason, "trigger": trigger})
    ledger_append(db, r, "retracted")
    return r


def retract_deleted_sources(db: Session, *, as_of: Any = None, run_id: str | None = None) -> list[str]:
    """Retract visible insights whose every cited source item was deleted (purged, or ``meta.deleted``)."""
    from db.data_models import Evidence
    from db.platform_models import SourceItem

    out = []
    for ins in db.execute(select(Insight).where(Insight.status.in_(VISIBLE))).scalars().all():
        evs = db.execute(select(Evidence).where(Evidence.id.in_(ins.evidence_ids or []))).scalars().all()
        srcs = [e.source_item_id for e in evs if e.source_item_id]
        if not srcs:
            continue
        alive = [i for i in (db.get(SourceItem, s) for s in srcs) if i is not None and not (i.meta or {}).get("deleted")]
        if not alive:
            r = retract(db, ins.id, reason="every cited source was deleted", trigger="source_deleted", run_id=run_id,
                        as_of=as_of)
            if r is not None:
                out.append(r.id)
    return out
