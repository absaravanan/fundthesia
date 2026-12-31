"""``insight`` (5): the insight store (verified insights only; hybrid search = pgvector-free FTS + embeddings)."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
from pydantic import Field
from sqlalchemy import select

from db.base import SessionLocal
from db.insight_models import DecisionLog, FollowUp, Insight, Story, WhyFlagged
from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool
from services.features import embeddings
from services.insights.stories import members
from services.workflow.clock import parse_dt

I = dict(family="insight", provider="insight store", as_of_aware=True, evidence=True)
TIER_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
VISIBLE = ("verified", "caveated", "published")


def card(i: Insight) -> dict:
    return {"insight_id": i.id, "type": i.type, "tier": i.tier, "claim": i.claim, "entities": i.entities[:6],
            "evidence_ids": i.evidence_ids[:8], "available_at": i.available_at.isoformat() if i.available_at else None,
            "status": i.status, "revision": i.revision, "change_kind": i.change_kind}


class SearchReq(Req):
    query: str = Field(default="", max_length=300)
    entities: list[str] | None = None
    types: list[str] | None = None
    tier_min: str | None = None
    since: str | None = None
    limit: int = Field(default=15, ge=1, le=50)


@tool("insight_search", request=SearchReq, description="Hybrid search over verified insights (keywords + embedding "
      "similarity) with entity/type/tier/date filters, as of the clock. The default way to find what we know.",
      tier="core", **I)
def insight_search(ctx: ToolContext, req: SearchReq):
    since = parse_dt(req.since) or ctx.as_of - timedelta(days=120)
    with SessionLocal() as db:
        q = select(Insight).where(Insight.status.in_(VISIBLE), Insight.available_at <= ctx.as_of,
                                  Insight.available_at >= since)
        if req.types:
            q = q.where(Insight.type.in_(req.types))
        rows = db.execute(q.limit(500)).scalars().all()
    if req.entities:
        rows = [r for r in rows if set(req.entities) & set(r.entities)]
    if req.tier_min:
        rows = [r for r in rows if TIER_RANK.get(r.tier or "low", 0) >= TIER_RANK.get(req.tier_min, 0)]
    if req.query and rows:
        cohort = embeddings.embed_batch([req.query, *[r.claim for r in rows]])
        qv, vecs = cohort.vectors[0], cohort.vectors[1:]
        kw = [sum(w in r.claim.lower() for w in req.query.lower().split()) for r in rows]
        scored = sorted(zip(rows, vecs, kw), key=lambda t: -(embeddings.cosine(qv, np.asarray(t[1])) + 0.15 * t[2]))
        rows = [r for r, _, _ in scored]
    else:
        rows.sort(key=lambda r: (-TIER_RANK.get(r.tier or "low", 0), r.available_at), reverse=False)
    return ToolResult(data=[card(r) for r in rows[: req.limit]], provenance=ctx.prov("insight store"),
                      inputs=[e for r in rows[: req.limit] for e in r.evidence_ids[:2]])


class GetReq(Req):
    insight_id: str


@tool("insight_get", request=GetReq, description="One insight in full (claim, citations with ev- ids, exposure paths, "
      "thesis impacts, forecast, falsifier, why-flagged). Use before explaining or acting on it.", tier="core", **I)
def insight_get(ctx: ToolContext, req: GetReq):
    with SessionLocal() as db:
        i = db.get(Insight, req.insight_id)
        if i is None or (i.available_at and i.available_at > ctx.as_of):
            raise ToolError("insight not visible as of the clock", code="not_visible_as_of", retry="never")
        wf = db.get(WhyFlagged, i.id)
        data = {**card(i), "citations": i.citations, "exposure_paths": i.exposure_paths,
                "thesis_impacts": i.thesis_impacts, "forecast": i.forecast, "falsifier": i.falsifier,
                "swing_factor": i.swing_factor, "field_status": i.field_status, "data_limitations": i.data_limitations,
                "coverage_gaps": i.coverage_gaps,
                "why_flagged": {"materiality": wf.materiality, "routing": wf.routing, "features": wf.features,
                                "score_version": wf.score_version} if wf else None}
        from services.insights.audience_projection import project
        data = project(db, data, principal=ctx.principal)
    return ToolResult(data=data, provenance=ctx.prov("insight store", subject=req.insight_id,
                                                     available_at=i.available_at), inputs=data.get("evidence_ids", []))


class StoryReq(Req):
    story_id: str


@tool("insight_story", request=StoryReq, description="A story: member items (titles, sources, dates), corroboration and "
      "its insight revisions. Use to see how a development unfolded.", **I)
def insight_story(ctx: ToolContext, req: StoryReq):
    with SessionLocal() as db:
        s = db.get(Story, req.story_id)
        if s is None:
            raise ToolError("unknown story", code="no_data", retry="never")
        items = [m for m in members(db, s.id) if m.available_at and m.available_at <= ctx.as_of]
        revs = db.execute(select(Insight).where(Insight.story_id == s.id, Insight.available_at <= ctx.as_of)
                          .order_by(Insight.revision)).scalars().all()
    return ToolResult(data={"story_id": s.id, "title": s.title, "independent_sources": s.independent_sources,
                            "items": [{"title": m.title, "url": m.url, "at": m.available_at.isoformat()} for m in items],
                            "revisions": [card(r) for r in revs]}, provenance=ctx.prov("stories"))


class FuReq(Req):
    entity_id: str | None = None
    status: str | None = "open"


@tool("insight_followups", capability="watch", request=FuReq, description="Open (or other status) follow-ups and watch conditions, "
      "optionally for one entity: falsifiers, catalysts, debate cruxes with due dates.", **I)
def insight_followups(ctx: ToolContext, req: FuReq):
    with SessionLocal() as db:
        q = select(FollowUp).where(FollowUp.created_at <= ctx.as_of)
        if req.status:
            q = q.where(FollowUp.status == req.status)
        rows = db.execute(q.order_by(FollowUp.due_at)).scalars().all()
    if req.entity_id:
        rows = [r for r in rows if req.entity_id in (r.entities or [])]
    return ToolResult(data=[{"id": r.id, "kind": r.kind, "text": r.text, "due_at": r.due_at.isoformat() if r.due_at else None,
                             "status": r.status, "insight_id": r.insight_id} for r in rows[:50]],
                      provenance=ctx.prov("follow-ups"))


class DecReq(Req):
    type: str | None = None
    ticker: str | None = None
    settled_only: bool = True


@tool("insight_decisions", capability="portfolio", request=DecReq, description="Past forecasts from the decision log and how they settled "
      "(as-of filtered lessons for writers). Not a forecast generator.", **I)
def insight_decisions(ctx: ToolContext, req: DecReq):
    with SessionLocal() as db:
        q = select(DecisionLog).where(DecisionLog.frozen_at <= ctx.as_of)
        if req.type:
            q = q.where(DecisionLog.insight_type == req.type)
        if req.ticker:
            q = q.where(DecisionLog.ticker == req.ticker.upper())
        if req.settled_only:
            q = q.where(DecisionLog.settled_at.is_not(None), DecisionLog.settled_at <= ctx.as_of)
        rows = db.execute(q.order_by(DecisionLog.frozen_at.desc()).limit(50)).scalars().all()
    return ToolResult(data=[{"insight_id": r.insight_id, "ticker": r.ticker, "direction": r.direction, "p": r.p,
                             "outcome": r.outcome, "lesson": r.lesson} for r in rows], provenance=ctx.prov("decision log"))
