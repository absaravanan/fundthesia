"""Workspace trends, coverage signals, and explicitly configured model comparisons."""

from fastapi import APIRouter, Depends, HTTPException

from api.common import parse_as_of, resolve_audience
from db.base import SessionLocal
from services.auth import Principal, current_principal
from services.insights.products import signals

router = APIRouter(prefix="/intel", tags=["intel"])


@router.get("/radar")
def radar(as_of: str | None = None, audience: str | None = None, entity: str | None = None,
        fund: str | None = None, snapshot_id: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        selected = resolve_audience(db, p, audience)
        from sqlalchemy import select

        from api.common import VISIBLE, audience_definition
        from db.insight_models import Insight
        from db.kg_models import Node
        definition = audience_definition(db, selected)
        entity_ids, coverage = None, None
        if fund:
            from services.investments.fund_relevance import context
            from services.workspaces.capabilities import require_tool
            require_tool('portfolio')
            if definition['presentation'] != 'investment':
                raise HTTPException(422, 'Fund trends require an investment research focus')
            scoped = context(db, fund, at, snapshot_id=snapshot_id, shared=True)
            entity_ids = set(scoped['positions'])
            entity_ids.update(row.subject_id for row in scoped['relationships'] if row.instrument_id in scoped['positions'])
            coverage = scoped['coverage']
        elif snapshot_id:
            raise HTTPException(422, 'Select a fund for snapshot-scoped trends')
        if entity:
            record = db.get(Node, entity)
            if record is None or record.created_at > at:
                raise HTTPException(404, 'Trend subject unavailable at this cutoff')
            entity_ids = {entity} if entity_ids is None else entity_ids.intersection({entity})
        out = {"as_of": at.isoformat(), "trends": signals.radar(db, at,
            insight_types=set(definition['insight_types']) or None, entity_ids=entity_ids),
            "silence": signals.silence_signals(db, at)[:20],
            'scope': {'audience': selected, 'entity': entity, 'fund': fund, 'snapshot_id': snapshot_id, 'coverage': coverage}}
        frontier = getattr(signals, "frontier_snapshot", None)
        # Resolve display names in one batch; identifiers remain stable in links.
        ids = {identifier for trend in out["trends"] for identifier in trend.get("entities", [])}
        ids.update("thesis:" + trend["theme"] for trend in out["trends"] if trend.get("theme"))
        names = {node.id: node.name for node in db.scalars(select(Node).where(Node.id.in_(ids)))} if ids else {}
        finding_ids = {identifier for trend in out["trends"] for identifier in trend.get("insight_ids", [])}
        findings = {row.id: row for row in db.scalars(select(Insight).where(Insight.id.in_(finding_ids), Insight.available_at <= at,
            Insight.status.in_(VISIBLE)))} if finding_ids else {}
        for trend in out["trends"]:
            trend["label"] = names.get("thesis:" + trend.get("theme", ""))
            trend["entity_names"] = names
            trend["findings"] = [{"id": identifier, "claim": findings[identifier].claim,
                                  "sample": identifier.startswith("smp_") or bool((findings[identifier].features or {}).get("sample"))} for identifier in trend.get("insight_ids", []) if identifier in findings]
            trend["sample"] = any(row["sample"] for row in trend["findings"])
        out["frontier"] = frontier(db, at) if frontier and definition.get("model_comparisons", False) else None
        out["emergent_topics"] = _emergent_topics(db, at)
        return out


def _emergent_topics(db, at) -> dict | None:
    """Emergent topics from the latest weekly trends product at the cutoff (labels were paid for once, at write time).

    Reading the stored section keeps this route free of model calls; display names are resolved here."""
    from sqlalchemy import select

    from db.insight_models import Product
    from db.kg_models import Node

    product = db.scalars(select(Product).where(Product.kind == "radar", Product.key == "trends", Product.created_at <= at)
                         .order_by(Product.created_at.desc()).limit(1)).first()
    section = dict((product.sections or {}).get("emergent_topics") or {}) if product else {}
    if not section:
        return None
    topics = [dict(t) for t in section.get("topics") or []]
    ids = {i for t in topics for i in (t.get("labs") or []) + (t.get("people") or [])}
    names = {n.id: n.name for n in db.scalars(select(Node).where(Node.id.in_(ids)))} if ids else {}
    for topic in topics:
        topic["entity_names"] = {i: names.get(i, i) for i in (topic.get("labs") or []) + (topic.get("people") or [])}
    section["topics"] = topics
    section["product_id"], section["period"] = product.id, product.period
    return section


@router.get("/trends")
def trends(as_of: str | None = None, p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        return signals.radar(db, parse_as_of(as_of))
