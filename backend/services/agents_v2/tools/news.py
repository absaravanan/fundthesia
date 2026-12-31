"""``data.news`` (2): corroboration from GDELT / news RSS items."""

from __future__ import annotations

from pydantic import Field
from sqlalchemy import select

from db.base import SessionLocal
from db.insight_models import StoryItem
from db.platform_models import SourceItem
from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool
from services.agents_v2.tools.labs import _items, _rows, _since

D = dict(family="data", provider="GDELT / news RSS (stored items)", as_of_aware=True, evidence=True)
MAINSTREAM = ("reuters.com", "bloomberg.com", "ft.com", "wsj.com", "cnbc.com", "nytimes.com", "theinformation.com",
              "handelsblatt.com", "techcrunch.com", "theverge.com")


class NewsReq(Req):
    query: str = Field(max_length=200)
    since: str | None = None
    sources: list[str] | None = None


@tool("data_news_search", request=NewsReq, description="Search stored news (GDELT, RSS) since a date for corroboration; "
      "snippets are untrusted. Not a web search and not lab-owned posts.", **D)
def data_news_search(ctx: ToolContext, req: NewsReq):
    rows = _items(ctx, kinds=("news", "article"), since=_since(ctx, req.since, 14), text=req.query, limit=60)
    if req.sources:
        rows = [r for r in rows if any(s in (r.url or "") for s in req.sources)]
    return ToolResult(data=_rows(rows, 300), provenance=ctx.prov("news", view=req.query))


class FirstReq(Req):
    story_id: str


@tool("data_news_first_mainstream", request=FirstReq, description="When a story first reached a mainstream outlet "
      "(lead-time proxy for evals). Returns no_data when no mainstream source is stored yet.", **D)
def data_news_first_mainstream(ctx: ToolContext, req: FirstReq):
    with SessionLocal() as db:
        rows = db.execute(select(SourceItem).join(StoryItem, StoryItem.item_id == SourceItem.item_id)
                          .where(StoryItem.story_id == req.story_id, SourceItem.available_at <= ctx.as_of)
                          .order_by(SourceItem.available_at)).scalars().all()
    first = rows[0] if rows else None
    main = next((r for r in rows if any(m in (r.url or "") for m in MAINSTREAM)), None)
    if main is None:
        raise ToolError("no mainstream coverage stored for this story", code="no_data", retry="later")
    lead = (main.available_at - first.available_at).total_seconds() / 86400 if first else None
    return ToolResult(data={"first_seen": first.available_at.isoformat() if first else None,
                            "first_mainstream": main.available_at.isoformat(), "outlet": main.url,
                            "lead_days": round(lead, 2) if lead is not None else None},
                      provenance=ctx.prov("story members", subject=req.story_id))
