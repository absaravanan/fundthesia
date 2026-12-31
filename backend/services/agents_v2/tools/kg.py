"""``kg`` (8): the fund knowledge graph (Postgres, bitemporal), always read as of the clock."""

from __future__ import annotations

from datetime import timedelta

from pydantic import Field
from sqlalchemy import select

from db.base import SessionLocal
from db.insight_models import Insight
from db.kg_models import Affiliation, Node, RegisterChangelog
from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool
from services.kg import claims, register
from services.kg.queries import exposure_paths, positions, thesis_state
from services.workflow.clock import parse_dt

K = dict(family="kg", provider="Postgres KG (bitemporal)", as_of_aware=True, evidence=True)


class ResolveReq(Req):
    mention: str = Field(max_length=120)
    kind: str | None = None


@tool("kg_resolve", request=ResolveReq, description="Resolve a mention (name, alias, handle, ticker) to a register "
      "entity id. Use before any kg_* call that needs an id; returns candidates, not facts.", tier="core",
      **{**K, "evidence": False})
def kg_resolve(ctx: ToolContext, req: ResolveReq):
    with SessionLocal() as db:
        kinds = [req.kind] if req.kind and req.kind != "ticker" else None
        hits = [{"id": n.id, "kind": n.kind, "name": n.name} for n in register.find_by_name(db, req.mention, kinds)]
        if not hits:
            node = register.find_by_identity(db, "x", handle=req.mention) or \
                register.find_by_identity(db, "github", handle=req.mention)
            if node:
                hits = [{"id": node.id, "kind": node.kind, "name": node.name}]
        if not hits and (req.kind in (None, "ticker")):
            n = db.get(Node, f"instrument:{req.mention.upper()}")
            if n:
                hits = [{"id": n.id, "kind": "instrument", "name": n.name}]
    return ToolResult(data=hits, provenance=ctx.prov("register"))


class EntityReq(Req):
    entity_id: str


@tool("kg_entity", request=EntityReq, description="Card for one entity as of the clock: status, identities, "
      "affiliations, current claims (survivorship), exposure paths. Use after kg_resolve.", tier="core", **K)
def kg_entity(ctx: ToolContext, req: EntityReq):
    with SessionLocal() as db:
        n = register.get_node(db, req.entity_id)
        if n is None or n.created_at > ctx.as_of:
            raise ToolError("entity not known as of the clock", code="not_visible_as_of", retry="never")
        data = {"id": n.id, "kind": n.kind, "name": n.name, "tier": n.tier, "attrs": n.attrs,
                "status": register.current_status(db, n.id, ctx.as_of),
                "identities": [{"platform": i.platform, "handle": i.handle} for i in register.identities_as_of(db, n.id, ctx.as_of)],
                "affiliations": [{"org": a.org_id, "role": a.role, "from": str(a.valid_from)[:10] if a.valid_from else None,
                                  "to": str(a.valid_to)[:10] if a.valid_to else None}
                                 for a in register.affiliations_as_of(db, n.id, ctx.as_of)],
                "claims": claims.current(db, n.id, as_of=ctx.as_of),
                "exposure": exposure_paths(db, n.id, ctx.as_of)[:10]}
        from services.workspaces.entities import enrich_register
        data = enrich_register(db, [data], ctx.as_of)[0]
    return ToolResult(data=data, provenance=ctx.prov("register", subject=req.entity_id))


class PathReq(Req):
    from_entity: str
    to_ticker: str | None = None


@tool("kg_exposure_path", capability="portfolio", request=PathReq, description="Exposure paths from a lab/person to listed tickers (direction, "
      "parent|economic, disclosed|estimated, held). The only source of ticker links an agent may cite.", **K)
def kg_exposure_path(ctx: ToolContext, req: PathReq):
    with SessionLocal() as db:
        paths = exposure_paths(db, req.from_entity, ctx.as_of)
    if req.to_ticker:
        paths = [p for p in paths if p["ticker"] == req.to_ticker.upper()]
    if not paths:
        raise ToolError("no exposure path", code="no_data", retry="never")
    return ToolResult(data=paths, provenance=ctx.prov("exposure map", subject=req.from_entity))


class AsOfReq(Req):
    as_of: str | None = None


class PositionsReq(AsOfReq):
    fund_id: str | None = None


@tool("kg_positions", capability="portfolio", request=PositionsReq, description="The fund's positions (ticker, weight, estimate flag) as of a date "
      "(clamped to the clock). Not prices; use data_market_snapshot for those.", **K)
def kg_positions(ctx: ToolContext, req: PositionsReq):
    with SessionLocal() as db:
        rows = positions(db, fund=req.fund_id, as_of=parse_dt(req.as_of) or ctx.as_of)
    return ToolResult(data=rows, provenance=ctx.prov("fund graph", method="holds edges (bitemporal)"))


class ThesisReq(Req):
    thesis_id: str


@tool("kg_thesis_state", capability="theses", request=ThesisReq, description="A thesis with pillars, falsifiers and linked tickers as of the "
      "clock, plus insights that touched it in the last 90 days.", **K)
def kg_thesis_state(ctx: ToolContext, req: ThesisReq):
    tid = req.thesis_id if req.thesis_id.startswith("thesis:") else f"thesis:{req.thesis_id}"
    with SessionLocal() as db:
        try:
            st = thesis_state(db, tid, ctx.as_of)
        except KeyError:
            raise ToolError("unknown thesis", code="no_data", retry="change_request")
        code = tid.split(":", 1)[1]
        recent = db.execute(select(Insight).where(Insight.available_at <= ctx.as_of,
                                                  Insight.available_at >= ctx.as_of - timedelta(days=90),
                                                  Insight.thesis_impacts.op("@>")([{"thesis": code}]))
                            .order_by(Insight.available_at.desc()).limit(20)).scalars().all()
        st["recent"] = [{"insight_id": i.id, "claim": i.claim,
                         "impact": next((t["impact"] for t in i.thesis_impacts if t.get("thesis") == code), None)}
                        for i in recent]
    return ToolResult(data=st, provenance=ctx.prov("theses", subject=tid))


class MovesReq(Req):
    lab_id: str | None = None
    since: str | None = None


@tool("kg_people_moves", request=MovesReq, description="Affiliation changes (joins, departures) recorded for people, "
      "optionally at one lab, since a date; bitemporal so replays see only what was known.", **K)
def kg_people_moves(ctx: ToolContext, req: MovesReq):
    since = parse_dt(req.since) or ctx.as_of - timedelta(days=90)
    with SessionLocal() as db:
        q = select(Affiliation).where(Affiliation.recorded_at <= ctx.as_of, Affiliation.recorded_at >= since)
        if req.lab_id:
            q = q.where(Affiliation.org_id == req.lab_id)
        rows = db.execute(q.order_by(Affiliation.recorded_at.desc()).limit(100)).scalars().all()
    return ToolResult(data=[{"person": a.person_id, "org": a.org_id, "role": a.role,
                             "event": "left" if a.valid_to else "joined",
                             "date": str(a.valid_to or a.valid_from)[:10], "recorded_at": a.recorded_at.isoformat()}
                            for a in rows], provenance=ctx.prov("affiliations"))


class TimelineReq(Req):
    lab_id: str
    since: str | None = None
    types: list[str] | None = None


@tool("kg_lab_timeline", capability="entities", request=TimelineReq, description="A lab's timeline: insights (by type) and register changes "
      "since a date, oldest first. Use for 'what happened at X'; not for raw posts.", **K)
def kg_lab_timeline(ctx: ToolContext, req: TimelineReq):
    since = parse_dt(req.since) or ctx.as_of - timedelta(days=90)
    with SessionLocal() as db:
        ins = db.execute(select(Insight).where(Insight.entities.contains([req.lab_id]), Insight.available_at <= ctx.as_of,
                                               Insight.available_at >= since).order_by(Insight.available_at)).scalars().all()
        log = db.execute(select(RegisterChangelog).where(RegisterChangelog.recorded_at <= ctx.as_of,
                                                         RegisterChangelog.recorded_at >= since)).scalars().all()
    rows = [{"at": i.available_at.isoformat(), "kind": "insight", "type": i.type, "tier": i.tier, "claim": i.claim,
             "insight_id": i.id} for i in ins if not req.types or i.type in req.types]
    rows += [{"at": c.recorded_at.isoformat(), "kind": "register", "action": c.action} for c in log
             if req.lab_id in str(c.args)]
    return ToolResult(data=sorted(rows, key=lambda r: r["at"]), provenance=ctx.prov("insights + register changelog"))


class RelatedReq(Req):
    entity_id: str
    relation: str = Field(description="co_author | investor | supplier | customer | competitor | member")


@tool("kg_related", request=RelatedReq, description="Entities related by one relation (investor, supplier, customer, "
      "competitor, co_author, member) as of the clock.", **K)
def kg_related(ctx: ToolContext, req: RelatedReq):
    with SessionLocal() as db:
        if req.relation == "co_author":
            n = register.get_node(db, req.entity_id)
            data = (n.attrs or {}).get("coauthors", []) if n else []
        elif req.relation == "member":
            data = [{"person": a.person_id, "role": a.role} for a in register.members_as_of(db, req.entity_id, ctx.as_of)]
        else:
            data = [p for p in exposure_paths(db, req.entity_id, ctx.as_of) if p["direction"] == req.relation]
    return ToolResult(data=data, provenance=ctx.prov("register", subject=req.entity_id, view=req.relation))
