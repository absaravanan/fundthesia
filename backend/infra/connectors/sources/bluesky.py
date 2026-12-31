"""Bluesky author feeds and topic searches through the public AppView (no auth).

* Author feeds: ``app.bsky.feed.getAuthorFeed`` per handle (original posts only),
  paged with the response ``cursor`` back to the last post seen (or to ``since``
  during a backfill), at most ``max_pages`` pages per handle per run.
* Topic searches (optional ``queries``): ``app.bsky.feed.searchPosts`` with
  ``sort=latest``, bounded the same way. Search posts carry the query in ``meta``.

When a backfill window (``since``) is given, posts older than it are dropped and a
handle / query whose last page read is still newer than ``since`` is reported as
``window_covered: false`` in the run stats.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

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
    WindowCoverage,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.registry import register

logger = logging.getLogger(__name__)

APPVIEW = "https://public.api.bsky.app/xrpc"
API = f"{APPVIEW}/app.bsky.feed.getAuthorFeed"
SEARCH_API = f"{APPVIEW}/app.bsky.feed.searchPosts"
SEEN_LIMIT = 200
DEFAULT_MAX_PAGES = 5
MAX_PAGES_LIMIT = 50


def post_url(handle: str, uri: str) -> str:
    rkey = uri.rstrip("/").rsplit("/", 1)[-1]
    return f"https://bsky.app/profile/{handle}/post/{rkey}"


def _post_time(post: dict[str, Any]) -> datetime | None:
    """When the post was made: the record's ``createdAt``, else when the AppView indexed it."""
    return parse_datetime((post.get("record") or {}).get("createdAt") or post.get("indexedAt"))


def _queries(value: Any) -> list[dict[str, str]]:
    """``[{name, query}]`` (a bare string is its own name), deduplicated by query text."""
    out: dict[str, dict[str, str]] = {}
    if isinstance(value, str):
        value = value.splitlines()  # one query per line; commas are valid inside a query
    for q in as_list(value):
        if isinstance(q, dict):
            text = str(q.get("query") or q.get("q") or "").strip()
            name = str(q.get("name") or text).strip()
        else:
            text = name = str(q or "").strip()
        if text and text not in out:
            out[text] = {"name": name or text, "query": text}
    return list(out.values())


@register
class BlueskyConnector(SourceConnector):
    spec = ConnectorSpec(
        type="bluesky",
        name="Bluesky",
        category=Category.SOURCE,
        description=(
            "Original posts (no replies, no reposts) from Bluesky handles, plus optional topic searches, "
            "via the public AppView. Pages back to the last post seen, bounded by max_pages."
        ),
        config_schema={
            "type": "object",
            "properties": {
                "handles": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Handles",
                    "description": "Bluesky handles, e.g. someone.bsky.social (without @).",
                    "default": [],
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "title": "Posts per page",
                    "description": "Page size per handle or query request (API maximum 100).",
                    "default": 50,
                },
                "max_pages": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_PAGES_LIMIT,
                    "title": "Max pages per handle / query",
                    "description": (
                        "Pages followed back (by cursor) to the last post seen or to the backfill window start. "
                        "If the cap is hit first, the run reports window_covered: false."
                    ),
                    "default": DEFAULT_MAX_PAGES,
                },
                "queries": {
                    "type": "array",
                    "title": "Topic searches",
                    "description": (
                        "Optional public post searches (app.bsky.feed.searchPosts, newest first), each with a name "
                        "and a query, e.g. name: test-time training, query: \"test-time training\". Matching posts "
                        "are ingested with the query in meta. Leave empty to follow handles only."
                    ),
                    "items": {
                        "type": "object",
                        "required": ["query"],
                        "properties": {
                            "name": {"type": "string", "title": "Name"},
                            "query": {"type": "string", "title": "Search query"},
                        },
                    },
                    "default": [],
                },
            },
        },
        streams=(
            StreamSpec(
                name="posts",
                description="Author feed posts and topic-search posts",
                cursor_field="indexedAt",
                item_kind="post",
            ),
        ),
        cursor="timestamp",
        default_cron="0 */2 * * *",
        rate_limit=RateLimit(5, 1, "A", "Public AppView limits are per IP and generous; polite default"),
        cost="free",
        docs_url="https://docs.bsky.app/docs/api/app-bsky-feed-get-author-feed",
        status="stretch",
        supports_backfill=False,
        icon="butterfly",
    )

    def _page_size(self) -> int:
        return max(1, min(100, int(self.config.get("limit") or 50)))

    def _max_pages(self) -> int:
        return max(1, min(MAX_PAGES_LIMIT, int(self.config.get("max_pages") or DEFAULT_MAX_PAGES)))

    async def _paged(
        self,
        url: str,
        params: dict[str, Any],
        list_key: str,
        bound: datetime | None,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Follow ``cursor`` until a page reaches ``bound``, the cursor ends, or ``max_pages``.

        Returns the raw entries read and whether older entries were left unread."""
        entries: list[dict[str, Any]] = []
        page_cursor: str | None = None
        size = self._page_size()
        for _ in range(self._max_pages()):
            page_params = {**params, "limit": size}
            if page_cursor:
                page_params["cursor"] = page_cursor
            body = await self.ctx.http.get_json(url, params=page_params)
            body = body if isinstance(body, dict) else {}
            batch = [e for e in body.get(list_key) or [] if isinstance(e, dict)]
            entries.extend(batch)
            page_cursor = body.get("cursor") or None
            if not batch or not page_cursor:
                return entries, False
            if bound is None:
                # No bound (first incremental run without a window): newest page only.
                return entries, True
            times = [t for t in (self._entry_time(e, list_key) for e in batch) if t is not None]
            if times and min(times) < bound:
                return entries, False
        return entries, True

    @staticmethod
    def _entry_time(entry: dict[str, Any], list_key: str) -> datetime | None:
        if list_key == "feed":
            if entry.get("reason"):
                return None  # reposts / pins carry someone else's (or an old) timestamp
            post = entry.get("post") or {}
        else:
            post = entry
        return parse_datetime(post.get("indexedAt")) or _post_time(post)

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        handles_state: dict[str, Any] = dict(cursor.get("handles") or {})
        queries_state: dict[str, Any] = dict(cursor.get("queries") or {})
        cov = WindowCoverage(since)

        def state() -> dict[str, Any]:
            out: dict[str, Any] = {"handles": handles_state}
            if queries_state:
                out["queries"] = queries_state
            return out

        for raw_handle in as_list(self.config.get("handles")):
            handle = str(raw_handle).strip().lstrip("@").lower()
            if not handle:
                continue
            hstate = dict(handles_state.get(handle) or {})
            last = parse_datetime(hstate.get("last_indexed_at")) or since
            seen = list(hstate.get("seen") or [])
            seen_set = set(seen)
            feed, more = await self._paged(API, {"actor": handle, "filter": "posts_no_replies"}, "feed", last)
            own = [e.get("post") or {} for e in feed if not e.get("reason")]
            cov.observe(handle, (_post_time(p) for p in own), more=more)
            records: list[RawRecord] = []
            newest = last
            for post in own:
                uri = post.get("uri")
                if not uri or uri in seen_set:
                    continue
                if not cov.in_window(_post_time(post)):
                    continue
                indexed = parse_datetime(post.get("indexedAt"))
                if last and indexed and indexed < last:
                    continue
                if indexed and (newest is None or indexed > newest):
                    newest = indexed
                seen_set.add(uri)
                seen.insert(0, uri)
                records.append(RawRecord(stream=stream, external_id=uri, payload={**post, "watched_handle": handle}))
            handles_state[handle] = {
                "last_indexed_at": newest.isoformat() if newest else None,
                "seen": seen[:SEEN_LIMIT],
            }
            yield ChangeBatch(records=records, cursor=state(), stats=cov.stats())

        search_unavailable: str | None = None
        for q in _queries(self.config.get("queries")):
            key = stable_hash(q["query"])[:16]
            qstate = dict(queries_state.get(key) or {})
            last = parse_datetime(qstate.get("last_indexed_at")) or since
            seen = list(qstate.get("seen") or [])
            seen_set = set(seen)
            params: dict[str, Any] = {"q": q["query"], "sort": "latest"}
            if last:
                params["since"] = last.isoformat()
            try:
                posts, more = await self._paged(SEARCH_API, params, "posts", last)
            except ConnectorError as exc:
                if exc.error_class not in (ErrorClass.AUTH, ErrorClass.PERMANENT, ErrorClass.NOT_FOUND):
                    raise
                # The public AppView has refused unauthenticated search at times (401/403), and a
                # malformed query answers 400: keep the handle posts and report the gap.
                search_unavailable = f"{q['name']}: {exc}"[:300]
                logger.warning("Bluesky search %r unavailable: %s", q["name"], exc)
                cov.mark_uncovered(f"search:{q['name']}")
                if exc.error_class == ErrorClass.AUTH:
                    break
                continue
            cov.observe(f"search:{q['name']}", (_post_time(p) for p in posts), more=more)
            records = []
            newest = last
            for post in posts:
                uri = post.get("uri")
                if not uri or uri in seen_set:
                    continue
                if not cov.in_window(_post_time(post)):
                    continue
                indexed = parse_datetime(post.get("indexedAt"))
                if last and indexed and indexed < last:
                    continue
                if indexed and (newest is None or indexed > newest):
                    newest = indexed
                seen_set.add(uri)
                seen.insert(0, uri)
                author = (post.get("author") or {}).get("handle")
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=uri,
                        payload={**post, "watched_handle": author, "search": {"name": q["name"], "query": q["query"]}},
                    )
                )
            queries_state[key] = {
                "name": q["name"],
                "query": q["query"],
                "last_indexed_at": newest.isoformat() if newest else None,
                "seen": seen[:SEEN_LIMIT],
            }
            yield ChangeBatch(records=records, cursor=state(), stats=cov.stats())
        if search_unavailable:
            yield ChangeBatch(records=[], cursor=state(), stats={**cov.stats(), "search_unavailable": search_unavailable})

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        author = p.get("author") or {}
        rec = p.get("record") or {}
        handle = author.get("handle") or p.get("watched_handle")
        return [
            Item(
                kind="post",
                external_id=record.external_id,
                title=None,
                url=post_url(handle, record.external_id) if handle else None,
                text=rec.get("text"),
                authors=[handle] if handle else [],
                published_at=parse_datetime(rec.get("createdAt") or p.get("indexedAt")),
                meta={
                    "handle": handle,
                    "display_name": author.get("displayName"),
                    "cid": p.get("cid"),
                    "indexed_at": p.get("indexedAt"),
                    "like_count": p.get("likeCount"),
                    "repost_count": p.get("repostCount"),
                    "reply_count": p.get("replyCount"),
                    **(
                        {"search_query": (p.get("search") or {}).get("query"), "search_name": (p.get("search") or {}).get("name")}
                        if p.get("search")
                        else {}
                    ),
                },
            )
        ]
