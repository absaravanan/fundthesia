"""``data.labs`` (11): frontier lab and people sources, read from stored items (connectors did the fetching)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from pydantic import Field
from sqlalchemy import select

from db.base import SessionLocal
from db.data_models import Feature
from db.platform_models import SourceItem
from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool
from services.workflow.clock import parse_dt

D = dict(family="data", provider="frontier pack connectors (stored items)", as_of_aware=True, evidence=True)


def _items(ctx: ToolContext, *, entity: str | None = None, kinds: tuple[str, ...] | None = None,
           connector: str | None = None, since=None, text: str | None = None, limit: int = 30) -> list[SourceItem]:
    with SessionLocal() as db:
        q = select(SourceItem).where(SourceItem.available_at <= ctx.as_of)
        if since:
            q = q.where(SourceItem.available_at >= since)
        if kinds:
            q = q.where(SourceItem.kind.in_(kinds))
        if connector:
            q = q.where(SourceItem.connector_type == connector)
        if entity:
            q = q.where(SourceItem.entities.contains([entity]))
        if text:
            q = q.where((SourceItem.title.ilike(f"%{text}%")) | (SourceItem.text.ilike(f"%{text}%")))
        return list(db.execute(q.order_by(SourceItem.available_at.desc()).limit(limit)).scalars())


def _rows(items: list[SourceItem], text_chars: int = 600) -> list[dict[str, Any]]:
    return [{"item_id": i.item_id, "kind": i.kind, "title": i.title, "url": i.url,
             "available_at": i.available_at.isoformat() if i.available_at else None,
             "excerpt": (i.text or "")[:text_chars], "untrusted": True} for i in items]


def _since(ctx: ToolContext, s: str | None, default_days: int = 30):
    return parse_dt(s) or ctx.as_of - timedelta(days=default_days)


class LabSinceReq(Req):
    lab_id: str
    since: str | None = None


class PostsReq(LabSinceReq):
    channel: str | None = Field(default=None, description="blog | news | research")


@tool("data_labs_posts", capability="entities", request=PostsReq, description="A lab's own posts (blog, news, research pages) since a date, "
      "with excerpts. Untrusted text; use quotes as evidence. Not for third-party news (data_news_search).", **D)
def data_labs_posts(ctx: ToolContext, req: PostsReq):
    rows = _items(ctx, entity=req.lab_id, kinds=("article", "post", "release"), since=_since(ctx, req.since))
    return ToolResult(data=_rows(rows), provenance=ctx.prov("lab channels", subject=req.lab_id))


@tool("data_labs_model_cards", capability="entities", request=LabSinceReq, description="Model and system cards (PDF or page) published by a "
      "lab since a date, with extracted text excerpts. Use for capability and contributor questions.", **D)
def data_labs_model_cards(ctx: ToolContext, req: LabSinceReq):
    rows = [i for i in _items(ctx, entity=req.lab_id, since=_since(ctx, req.since, 180), limit=200)
            if "card" in (i.title or "").lower() or "card" in (i.url or "").lower()]
    return ToolResult(data=_rows(rows, 1200), provenance=ctx.prov("lab channels", subject=req.lab_id, view="cards"))


class DiffReq(Req):
    lab_id: str
    page: str = Field(description="pricing | changelog | team | careers")


@tool("data_labs_page_diff", capability="entities", request=DiffReq, description="Recent changes on a tracked lab page (pricing, changelog, "
      "team, careers): added/removed lines; '~' marks trivial changes. Not the full page.", **D)
def data_labs_page_diff(ctx: ToolContext, req: DiffReq):
    rows = [i for i in _items(ctx, entity=req.lab_id, kinds=("page_change", "entity_added", "entity_changed",
                                                             "entity_removed"), limit=60)
            if req.page.lower() in ((i.meta or {}).get("label") or i.url or "").lower()]
    return ToolResult(data=[{**r, "trivial": r["title"].startswith("~")} for r in _rows(rows, 2000)],
                      provenance=ctx.prov("page_diff", subject=req.lab_id, view=req.page, method="page diff"))


class JobsReq(Req):
    lab_id: str
    team: str | None = None


@tool("data_labs_jobs", capability="entities", request=JobsReq, description="Open and removed job postings for a lab (Greenhouse/Ashby/Lever), "
      "optionally filtered by team; hiring-intent signal. Not headcount.", **D)
def data_labs_jobs(ctx: ToolContext, req: JobsReq):
    rows = _items(ctx, entity=req.lab_id, kinds=("job_posted", "job_removed"), since=ctx.as_of - timedelta(days=90),
                  text=req.team, limit=200)
    posted = [r for r in rows if r.kind == "job_posted"]
    return ToolResult(data={"open_or_new": len(posted), "removed": len(rows) - len(posted), "postings": _rows(rows, 200)},
                      provenance=ctx.prov("job boards", subject=req.lab_id))


class ContractsReq(Req):
    lab_id: str | None = None
    counterparty: str | None = None


@tool("data_labs_compute_contracts", capability="entities", request=ContractsReq, description="The compute-contract ledger: deals between labs "
      "and suppliers (MW, value, term, prepaid share, status) with evidence. Not market prices.", **D)
def data_labs_compute_contracts(ctx: ToolContext, req: ContractsReq):
    from services.insights.products.contracts import ledger

    with SessionLocal() as db:
        rows = ledger(db, as_of=ctx.as_of, lab_id=req.lab_id, counterparty=req.counterparty)
    return ToolResult(data=rows, provenance=ctx.prov("compute-contract ledger", subject=req.lab_id, method="extracted"))


class KpiReq(Req):
    lab_id: str
    series: list[str] = Field(default_factory=lambda: ["arr_usd_bn", "qoq_growth_pct"], max_length=8)


@tool("data_labs_kpis", capability="entities", request=KpiReq, description="Lab KPI series (ARR, QoQ growth, cash, headcount) marked reported "
      "or estimate, point-in-time. Private labs: from filings, disclosures and reported press figures.", **D)
def data_labs_kpis(ctx: ToolContext, req: KpiReq):
    with SessionLocal() as db:
        rows = db.execute(select(Feature).where(Feature.entity == req.lab_id, Feature.name.in_(req.series),
                                                Feature.available_at <= ctx.as_of).order_by(Feature.as_of)).scalars().all()
    if not rows:
        raise ToolError("no KPI points visible for this lab", code="no_data", retry="later")
    return ToolResult(data=[{"series": f.name, "as_of": f.as_of.isoformat(), "value": f.value, "unit": f.unit,
                             "basis": (f.value_json or {}).get("basis", "reported"), "ev": f.source_ev} for f in rows],
                      provenance=ctx.prov("lab KPI tracker", subject=req.lab_id),
                      inputs=[f.source_ev for f in rows if f.source_ev])


class PapersReq(Req):
    query: str | None = None
    authors: list[str] | None = None
    since: str | None = None


@tool("data_papers_search", request=PapersReq, description="Papers (arXiv, Semantic Scholar) by keyword or author since a "
      "date. Thin for OpenAI/Anthropic (known bias). Not news.", **D)
def data_papers_search(ctx: ToolContext, req: PapersReq):
    rows = _items(ctx, kinds=("paper",), since=_since(ctx, req.since, 90), text=req.query, limit=100)
    if req.authors:
        names = {a.lower() for a in req.authors}
        rows = [r for r in rows if names & {a.lower() for a in (r.authors or [])}]
    return ToolResult(data=_rows(rows, 400), provenance=ctx.prov("arxiv / scholar"))


class GhReq(Req):
    org_or_repo: str
    since: str | None = None


@tool("data_github_activity", request=GhReq, description="Releases, new repos and top contributors for a GitHub org or "
      "repo since a date. Code activity signal; not stars history.", **D)
def data_github_activity(ctx: ToolContext, req: GhReq):
    rows = [i for i in _items(ctx, connector="github", since=_since(ctx, req.since), limit=300)
            if req.org_or_repo.lower() in ((i.url or "") + " " + (i.title or "")).lower()]
    return ToolResult(data=_rows(rows, 300), provenance=ctx.prov("GitHub", subject=req.org_or_repo))


class HfReq(Req):
    org: str
    since: str | None = None


@tool("data_hf_models", request=HfReq, description="Models and datasets an HF org published since a date (downloads, "
      "likes, licence when known). Adoption signal for open models.", **D)
def data_hf_models(ctx: ToolContext, req: HfReq):
    rows = [i for i in _items(ctx, connector="huggingface", since=_since(ctx, req.since), limit=300)
            if req.org.lower() in (i.url or "").lower()]
    return ToolResult(data=[{**r, "meta": i.meta} for r, i in zip(_rows(rows, 200), rows)],
                      provenance=ctx.prov("Hugging Face", subject=req.org))


class XReq(Req):
    handles: list[str] = Field(max_length=20)
    since: str | None = None


@tool("data_x_posts", request=XReq, description="Stored X posts by handles since a date (X connector, off by default "
      "under the budget cap). Author statements, not verified facts.", **D)
def data_x_posts(ctx: ToolContext, req: XReq):
    hs = {h.lower().lstrip("@") for h in req.handles}
    rows = [i for i in _items(ctx, connector="x", since=_since(ctx, req.since, 14), limit=300)
            if hs & {a.lower().lstrip("@") for a in (i.authors or [])}]
    gaps = [] if rows else [{"source": "x", "reason": "no stored posts (connector off or no posts); not evidence of absence"}]
    return ToolResult(data={"posts": _rows(rows, 400), "coverage_gaps": gaps}, provenance=ctx.prov("X"))


class OrReq(Req):
    since: str | None = None


@tool("data_openrouter_models", request=OrReq, description="Models added or changed on OpenRouter since a date (provider, "
      "pricing, context). Price-performance frontier input; not benchmarks.", **D)
def data_openrouter_models(ctx: ToolContext, req: OrReq):
    rows = [i for i in _items(ctx, kinds=("entity_added", "entity_changed", "entity_removed"),
                              since=_since(ctx, req.since, 30), limit=300)
            if "openrouter" in ((i.meta or {}).get("label") or i.url or "").lower()]
    return ToolResult(data=_rows(rows, 400), provenance=ctx.prov("OpenRouter models (page_diff json)"))
