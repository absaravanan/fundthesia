"""NewsAPI.org ``/v2/everything``: mainstream coverage for corroboration and lead time.

The free Developer plan is for development only (delayed articles, short
history); production use needs a paid plan. GDELT stays the free default;
this connector adds publisher-grade metadata when a key is paid for. Every
request is counted against ``monthly_request_cap`` (0 by default).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any

from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorError,
    ConnectorSpec,
    ErrorClass,
    Item,
    NotConfigured,
    RateLimit,
    RawRecord,
    SourceConnector,
    StreamSpec,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.budget import BUDGET_SCHEMA, MonthlyBudget
from infra.connectors.registry import register

API = "https://newsapi.org/v2/everything"
PAGE_SIZE = 100


@register
class NewsApiConnector(SourceConnector):
    spec = ConnectorSpec(
        type="newsapi",
        name="NewsAPI",
        category=Category.SOURCE,
        description="News articles matching queries (e.g. a lab name) from NewsAPI.org. Paid plan for production use.",
        config_schema={
            "type": "object",
            "required": ["queries"],
            "properties": {
                "queries": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Queries",
                    "description": 'Search queries, e.g. "Anthropic" OR "Claude". One per line.',
                },
                "domains": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Domains",
                    "description": "Optional whitelist, e.g. reuters.com, bloomberg.com, ft.com.",
                    "default": [],
                },
                "language": {"type": "string", "title": "Language", "default": "en"},
                "max_pages_per_query": {"type": "integer", "title": "Pages per query", "default": 1, "minimum": 1, "maximum": 10},
                "first_run_hours": {"type": "integer", "title": "First run window (hours)", "default": 24, "minimum": 1},
                "api_key": {"type": "string", "title": "API key", "default": "", "secret": True},
                **BUDGET_SCHEMA,
            },
        },
        streams=(StreamSpec(name="articles", description="Articles per query", cursor_field="publishedAt", item_kind="news"),),
        auth="api_key",
        cursor="timestamp",
        default_cron="15 * * * *",
        rate_limit=RateLimit(1, 1, "A", "Plan quotas are daily request counts; see the monthly cap"),
        cost="paid",
        docs_url="https://newsapi.org/docs/endpoints/everything",
        status="beta",
        supports_backfill=True,
        icon="newspaper",
    )

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        if stream != "articles":
            raise ConnectorError(f"Unknown stream '{stream}'", ErrorClass.INVALID)
        key = (self.secrets.get("api_key") or "").strip()
        if not key:
            raise NotConfigured("NewsAPI api_key is not set", field="api_key")
        budget = MonthlyBudget("NewsAPI", cursor, self.config, self.ctx.now)
        last: dict[str, str] = dict(cursor.get("last") or {})
        default_from = self.ctx.now - timedelta(hours=int(self.config.get("first_run_hours") or 24))
        domains = ",".join(as_list(self.config.get("domains")))
        for query in dict.fromkeys(q.strip() for q in as_list(self.config.get("queries")) if q.strip()):
            qkey = stable_hash(query)[:12]
            start = parse_datetime(last.get(qkey)) or since or default_from
            newest = start
            records: list[RawRecord] = []
            for page in range(1, int(self.config.get("max_pages_per_query") or 1) + 1):
                params: dict[str, Any] = {
                    "q": query,
                    "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "sortBy": "publishedAt",
                    "pageSize": PAGE_SIZE,
                    "page": page,
                    "language": self.config.get("language") or "en",
                }
                if domains:
                    params["domains"] = domains
                budget.reserve(1)
                res = await self.ctx.http.get(API, params=params, headers={"X-Api-Key": key})
                budget.spend(1)
                body = res.json() or {}
                if body.get("status") == "error":
                    code = ErrorClass.AUTH if "apiKey" in str(body.get("code")) else ErrorClass.PERMANENT
                    raise ConnectorError(f"NewsAPI: {body.get('code')}: {body.get('message')}", code)
                articles = body.get("articles") or []
                for art in articles:
                    published = parse_datetime(art.get("publishedAt"))
                    if not art.get("url") or (published and published <= start):
                        continue
                    if published and published > newest:
                        newest = published
                    records.append(RawRecord(stream, art["url"], {"query": query, **art}))
                if len(articles) < PAGE_SIZE:
                    break
            last[qkey] = newest.isoformat()
            yield ChangeBatch(records=records, cursor={"last": dict(last), "usage": budget.snapshot()})

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        source = p.get("source") or {}
        return [
            Item(
                kind="news",
                external_id=record.external_id,
                title=p.get("title"),
                url=p.get("url"),
                text=p.get("description") or p.get("content"),
                authors=[a.strip() for a in (p.get("author") or "").split(",") if a.strip()],
                published_at=parse_datetime(p.get("publishedAt")),
                meta={"source": source.get("name"), "source_id": source.get("id"), "query": p.get("query"), "platform": "newsapi"},
            )
        ]
