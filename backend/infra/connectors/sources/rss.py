"""RSS / Atom feeds (lab blogs, news feeds). Conditional GET per feed."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import feedparser

from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorSpec,
    Item,
    RateLimit,
    RawRecord,
    SourceConnector,
    StreamSpec,
    WindowCoverage,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.registry import register


def _entry_time(entry: dict[str, Any]) -> datetime | None:
    for key in ("published", "updated", "created"):
        dt = parse_datetime(entry.get(key))
        if dt:
            return dt
    return None


def _strip_html(html: str | None) -> str | None:
    if not html:
        return html
    try:
        import lxml.html

        return lxml.html.fromstring(html).text_content().strip()
    except Exception:
        return html


@register
class RssConnector(SourceConnector):
    spec = ConnectorSpec(
        type="rss",
        name="RSS / Atom feeds",
        category=Category.SOURCE,
        description="Polls RSS or Atom feeds with ETag / Last-Modified. One connection can hold many feeds.",
        config_schema={
            "type": "object",
            "required": ["feeds"],
            "properties": {
                "feeds": {
                    "type": "array",
                    "items": {"type": "string", "format": "uri"},
                    "title": "Feed URLs",
                    "description": "One feed URL per line.",
                },
                "max_entries_per_feed": {
                    "type": "integer",
                    "title": "Max entries per feed",
                    "description": (
                        "Entries read per feed per run. Feeds list only their latest 10-50 entries, so a backfill "
                        "window older than the oldest entry is reported as not covered (window_covered: false)."
                    ),
                    "default": 50,
                },
                "item_kind": {
                    "type": "string",
                    "title": "Item kind",
                    "enum": ["post", "news", "video", "paper"],
                    "default": "post",
                },
            },
        },
        streams=(StreamSpec(name="entries", description="Feed entries", cursor_field="published", item_kind="post"),),
        cursor="etag",
        default_cron="*/30 * * * *",
        rate_limit=RateLimit(2, 1, "A", "Polite default; feeds are cached by ETag"),
        status="stable",
        supports_backfill=False,
        icon="rss",
    )

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        feeds_state: dict[str, Any] = dict(cursor.get("feeds") or {})
        limit = int(self.config.get("max_entries_per_feed") or 50)
        cov = WindowCoverage(since)
        for feed_url in as_list(self.config.get("feeds")):
            state = dict(feeds_state.get(feed_url) or {})
            res = await self.ctx.http.get(feed_url, etag=state.get("etag"), last_modified=state.get("last_modified"))
            if res.not_modified:
                continue
            parsed = feedparser.parse(res.content)
            seen = set(state.get("seen") or [])
            records: list[RawRecord] = []
            entries = parsed.entries[:limit]
            times = [_entry_time(e) for e in entries]
            # A feed is a sliding window of its latest entries: if even its oldest entry is newer
            # than ``since`` we cannot confirm the backfill window was covered.
            cov.observe(feed_url, times, more=bool(entries))
            for entry, published in zip(entries, times):
                ext_id = entry.get("id") or entry.get("link") or stable_hash(entry.get("title", ""))
                if not cov.in_window(published):
                    continue  # older than the requested window: not news for this run
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=str(ext_id),
                        payload={
                            "feed_url": feed_url,
                            "feed_title": parsed.feed.get("title"),
                            "id": ext_id,
                            "title": entry.get("title"),
                            "link": entry.get("link"),
                            "summary": entry.get("summary"),
                            "content": (entry.get("content") or [{}])[0].get("value") if entry.get("content") else None,
                            "authors": [a.get("name") for a in entry.get("authors", []) if a.get("name")]
                            or ([entry["author"]] if entry.get("author") else []),
                            "published": published.isoformat() if published else None,
                            "tags": [t.get("term") for t in entry.get("tags", []) if t.get("term")],
                        },
                    )
                )
            feeds_state[feed_url] = {
                "etag": res.etag,
                "last_modified": res.last_modified,
                # Bounded memory of recent ids for feeds without dates.
                "seen": [r.external_id for r in records][:200] or list(seen)[:200],
            }
            yield ChangeBatch(records=records, cursor={"feeds": feeds_state}, stats=cov.stats())

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        return [
            Item(
                kind=self.config.get("item_kind") or "post",
                external_id=record.external_id,
                title=p.get("title"),
                url=p.get("link"),
                text=_strip_html(p.get("content") or p.get("summary")),
                authors=p.get("authors") or [],
                published_at=parse_datetime(p.get("published")),
                meta={"feed_url": p.get("feed_url"), "feed_title": p.get("feed_title"), "tags": p.get("tags") or []},
            )
        ]
