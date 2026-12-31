"""GDELT DOC 2.0 API: keyword news monitoring across worldwide online news.

Each query keeps its own time window. The next run starts at the last
``seendate`` minus a small overlap, and recently seen URL hashes drop the
duplicates the overlap brings back. ``seendate`` is when GDELT first saw the
article, which is the first-mainstream-coverage timestamp used for lead-time
evaluation, so it becomes ``published_at``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorError,
    ConnectorSpec,
    ErrorClass,
    Item,
    RateLimit,
    RawRecord,
    SourceConnector,
    StreamSpec,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.registry import register

API = "https://api.gdeltproject.org/api/v2/doc/doc"
OVERLAP = timedelta(minutes=15)
SEEN_LIMIT = 500
_TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid", "ocid", "cmpid")


def canonical_url(url: str) -> str:
    """Lower-case scheme/host, drop fragment, tracking params and trailing slash."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith(_TRACKING_PREFIXES)]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower() or "https", parts.netloc.lower(), path, urlencode(query), ""))


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y%m%d%H%M%S")


def _queries(value: Any) -> list[dict[str, str]]:
    out = []
    for q in as_list(value) if isinstance(value, str) else (value or []):
        if isinstance(q, dict):
            query = str(q.get("query") or "").strip()
            name = str(q.get("name") or query).strip()
        else:
            query = name = str(q).strip()
        if query:
            out.append({"name": name, "query": query})
    return out


def _build_query(query: str, source_lang: str | None) -> str:
    # GDELT rejects bare OR expressions; they must be parenthesised.
    if " OR " in query and not query.startswith("("):
        query = f"({query})"
    if source_lang:
        query = f"{query} sourcelang:{source_lang}"
    return query


@register
class GdeltConnector(SourceConnector):
    spec = ConnectorSpec(
        type="gdelt",
        name="GDELT news",
        category=Category.SOURCE,
        description="Keyword queries against the GDELT DOC 2.0 article list. Free, no key, about one request per 5 s.",
        config_schema={
            "type": "object",
            "required": ["queries"],
            "properties": {
                "queries": {
                    "type": "array",
                    "title": "Queries",
                    "description": (
                        'GDELT query strings, e.g. "Anthropic" OR "OpenAI". Either plain strings or '
                        "{name, query} objects; the name is kept on each item."
                    ),
                    "items": {
                        "anyOf": [
                            {"type": "string"},
                            {
                                "type": "object",
                                "required": ["query"],
                                "properties": {
                                    "name": {"type": "string", "title": "Name"},
                                    "query": {"type": "string", "title": "Query"},
                                },
                            },
                        ]
                    },
                    "default": [],
                },
                "source_lang": {
                    "type": "string",
                    "title": "Source language",
                    "description": "Optional GDELT sourcelang filter, e.g. english. Empty means all languages.",
                    "default": "",
                },
                "max_records": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 250,
                    "title": "Max records per query",
                    "description": "Articles per request (GDELT maximum 250). Newest first.",
                    "default": 75,
                },
                "lookback_hours": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 2160,
                    "title": "First-run lookback (hours)",
                    "description": "How far back the first run of a query reads. Later runs continue from the last article.",
                    "default": 24,
                },
            },
        },
        streams=(
            StreamSpec(name="articles", description="News articles matching the queries", cursor_field="seendate", item_kind="news"),
        ),
        cursor="timestamp",
        default_cron="0 * * * *",
        rate_limit=RateLimit(1, 5, "O", "API answers 'Please limit requests to one every 5 seconds' when exceeded"),
        cost="free",
        docs_url="https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/",
        status="stable",
        supports_backfill=True,
        icon="newspaper",
    )

    async def _fetch(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        res = await self.ctx.http.get(API, params=params)
        text = res.text.strip()
        if not text:
            return []
        try:
            body = json.loads(text, strict=False)
        except ValueError as exc:
            snippet = text[:200]
            error_class = ErrorClass.RATE_LIMITED if "limit requests" in text.lower() else ErrorClass.RETRYABLE
            raise ConnectorError(f"GDELT returned non-JSON: {snippet}", error_class, retry_after=5.0) from exc
        if not isinstance(body, dict):
            return []
        return [a for a in body.get("articles") or [] if isinstance(a, dict) and a.get("url")]

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        state_all: dict[str, Any] = dict(cursor.get("queries") or {})
        now = self.ctx.now
        lookback = timedelta(hours=int(self.config.get("lookback_hours") or 24))
        max_records = max(1, min(250, int(self.config.get("max_records") or 75)))
        source_lang = (self.config.get("source_lang") or "").strip() or None

        for q in _queries(self.config.get("queries")):
            state = dict(state_all.get(q["name"]) or {})
            last = parse_datetime(state.get("last_seendate"))
            if last:
                start = last - OVERLAP
            elif since:
                start = since
            else:
                start = now - lookback
            params = {
                "query": _build_query(q["query"], source_lang),
                "mode": "ArtList",
                "format": "json",
                "maxrecords": max_records,
                "sort": "DateDesc",
                "startdatetime": _fmt(start),
                "enddatetime": _fmt(now),
            }
            articles = await self._fetch(params)
            seen = list(state.get("seen") or [])
            seen_set = set(seen)
            records: list[RawRecord] = []
            newest = last
            for a in articles:
                ext_id = stable_hash(canonical_url(a["url"]))[:32]
                seendate = parse_datetime(a.get("seendate"))
                if seendate and (newest is None or seendate > newest):
                    newest = seendate
                if ext_id in seen_set:
                    continue
                seen_set.add(ext_id)
                seen.insert(0, ext_id)
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=ext_id,
                        payload={
                            **a,
                            "query_name": q["name"],
                            "query": q["query"],
                            "seendate_iso": seendate.isoformat() if seendate else None,
                        },
                    )
                )
            state_all[q["name"]] = {
                "last_seendate": newest.isoformat() if newest else state.get("last_seendate"),
                "seen": seen[:SEEN_LIMIT],
            }
            yield ChangeBatch(records=records, cursor={"queries": state_all})

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        return [
            Item(
                kind="news",
                external_id=record.external_id,
                title=p.get("title"),
                url=p.get("url"),
                text=None,
                authors=[],
                published_at=parse_datetime(p.get("seendate_iso") or p.get("seendate")),
                meta={
                    "domain": p.get("domain"),
                    "language": p.get("language"),
                    "sourcecountry": p.get("sourcecountry"),
                    "query_name": p.get("query_name"),
                    "seendate": p.get("seendate"),
                    "socialimage": p.get("socialimage") or None,
                    "url_mobile": p.get("url_mobile") or None,
                },
            )
        ]
