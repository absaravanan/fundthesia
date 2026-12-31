"""arXiv API (Atom). Newest submissions for categories / authors / a query.

Pages ``sortBy=submittedDate&sortOrder=descending`` until entries fall below
the watermark (``last_published``) or ``since``. Pages run newest to oldest,
so the watermark only advances on the final batch of a run; earlier batches
carry the old watermark plus the ids seen so far, which keeps a crashed run
safe to resume. ``external_id`` is the arXiv id without version, so a new
version (v2, v3...) updates the same item.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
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
    as_list,
    parse_datetime,
)
from infra.connectors.registry import register

API_URL = "https://export.arxiv.org/api/query"
SEEN_LIMIT = 500
_VERSION_RE = re.compile(r"v(\d+)$")
_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV = "{http://arxiv.org/schemas/atom}"


def affiliations_by_entry(content: bytes) -> dict[str, dict[str, str]]:
    """``{entry id: {author name: affiliation}}``; feedparser keeps only one per entry."""
    out: dict[str, dict[str, str]] = {}
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return out
    for entry in root.iter(f"{_ATOM}entry"):
        entry_id = (entry.findtext(f"{_ATOM}id") or "").strip()
        affs: dict[str, str] = {}
        for author in entry.iter(f"{_ATOM}author"):
            name = (author.findtext(f"{_ATOM}name") or "").strip()
            values = [(a.text or "").strip() for a in author.iter(f"{_ARXIV}affiliation") if (a.text or "").strip()]
            if name and values:
                affs[name] = "; ".join(values)
        if affs:
            out[entry_id] = affs
    return out


def split_arxiv_id(raw: str) -> tuple[str, int | None]:
    """``http://arxiv.org/abs/2411.01234v2`` -> (``2411.01234``, 2)."""
    text = (raw or "").strip()
    if "/abs/" in text:
        text = text.split("/abs/", 1)[1]
    m = _VERSION_RE.search(text)
    if m:
        return text[: m.start()], int(m.group(1))
    return text, None


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    return " ".join(text.split())


@register
class ArxivConnector(SourceConnector):
    spec = ConnectorSpec(
        type="arxiv",
        name="arXiv",
        category=Category.SOURCE,
        description="New arXiv papers for categories, authors or a search query, via the arXiv Atom API.",
        config_schema={
            "type": "object",
            "properties": {
                "categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Categories",
                    "description": "arXiv categories, combined with OR (e.g. cs.CL, cs.LG, cs.AI).",
                    "default": ["cs.CL", "cs.LG", "cs.AI"],
                },
                "query": {
                    "type": "string",
                    "title": "Search query",
                    "description": "Optional raw search_query fragment ANDed with the rest, e.g. ti:\"language model\".",
                    "default": "",
                },
                "authors": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Authors",
                    "description": "Optional author names, combined with OR (au:\"Name\").",
                    "default": [],
                },
                "max_results_per_page": {
                    "type": "integer",
                    "title": "Results per page",
                    "description": "Entries per API request (arXiv allows up to 2000; keep it small).",
                    "default": 100,
                    "minimum": 1,
                    "maximum": 2000,
                },
                "max_pages": {
                    "type": "integer",
                    "title": "Max pages per run",
                    "description": "Upper bound on requests per run (one request every 3 s).",
                    "default": 5,
                    "minimum": 1,
                },
            },
        },
        streams=(
            StreamSpec(
                name="papers",
                description="Papers by submission date, newest first",
                cursor_field="published",
                item_kind="paper",
            ),
        ),
        cursor="timestamp",
        default_cron="30 1 * * *",
        rate_limit=RateLimit(1, 3, "C", "arXiv API terms: no more than 1 request every 3 seconds"),
        docs_url="https://info.arxiv.org/help/api/user-manual.html",
        status="stable",
        supports_backfill=True,
        icon="arxiv",
    )

    def search_query(self) -> str:
        parts: list[str] = []
        cats = as_list(self.config.get("categories"))
        if cats:
            parts.append("(" + " OR ".join(f"cat:{c}" for c in cats) + ")")
        authors = as_list(self.config.get("authors"))
        if authors:
            parts.append("(" + " OR ".join(f'au:"{a}"' for a in authors) + ")")
        query = (self.config.get("query") or "").strip()
        if query:
            parts.append(f"({query})")
        return " AND ".join(parts) or "all:*"

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        if self.ctx.historical_scope:
            async for batch in self._history(stream, since=since, cursor=cursor):
                yield batch
            return
        per_page = int(self.config.get("max_results_per_page") or 100)
        max_pages = int(self.config.get("max_pages") or 5)
        watermark = parse_datetime(cursor.get("last_published"))
        seen: list[str] = list(cursor.get("seen_ids") or [])
        seen_set = set(seen)

        bound = since or watermark
        if bound is None and self.ctx.backfill_days:
            bound = self.ctx.now - timedelta(days=self.ctx.backfill_days)

        newest = watermark
        query = self.search_query()
        for page in range(max_pages):
            res = await self.ctx.http.get(
                API_URL,
                params={
                    "search_query": query,
                    "start": page * per_page,
                    "max_results": per_page,
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                },
            )
            parsed = feedparser.parse(res.content)
            affs = affiliations_by_entry(res.content)
            entries = list(parsed.entries)
            records: list[RawRecord] = []
            reached_bound = False
            for entry in entries:
                published = parse_datetime(entry.get("published"))
                if bound and published and published < bound:
                    reached_bound = True
                    break
                payload = self._payload(entry, published, affs.get(entry.get("id", ""), {}))
                versioned = f"{payload['arxiv_id']}v{payload['version'] or 1}"
                if published and (newest is None or published > newest):
                    newest = published
                if versioned in seen_set:
                    continue
                seen_set.add(versioned)
                seen.append(versioned)
                records.append(RawRecord(stream=stream, external_id=payload["arxiv_id"], payload=payload))

            last = reached_bound or len(entries) < per_page or page == max_pages - 1
            # Only the last batch moves the watermark; older pages may still be unread.
            mark = newest if last else watermark
            yield ChangeBatch(
                records=records,
                cursor={
                    "last_published": mark.isoformat() if mark else None,
                    "seen_ids": seen[-SEEN_LIMIT:],
                },
            )
            if last:
                break

    async def _history(self, stream: str, *, since: datetime, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        end = self.ctx.window_end
        per_page = max(1, min(2000, int(self.config.get("max_results_per_page") or 100)))
        max_pages = max(1, int(self.config.get("max_pages") or 5))
        offset = int(cursor.get("offset", 0))
        complete = bool(cursor.get("complete"))
        query = f"({self.search_query()}) AND submittedDate:[{since.strftime('%Y%m%d%H%M')} TO {end.strftime('%Y%m%d%H%M')}]"
        def stats():
            return {"window_since": since.isoformat(), "window_end": end.isoformat(), "window_covered": complete,
                    "pagination_offset": offset, "history_resumable": not complete,
                    "version_limit": "arXiv API metadata may describe a later revision; inspect version timestamps"}
        if complete:
            yield ChangeBatch(records=[], cursor=cursor, stats=stats())
            return
        for _ in range(max_pages):
            res = await self.ctx.http.get(API_URL, params={"search_query": query, "start": offset,
                "max_results": per_page, "sortBy": "submittedDate", "sortOrder": "descending"})
            parsed = feedparser.parse(res.content)
            if parsed.bozo and not parsed.entries:
                raise ValueError("arXiv response was not a valid populated Atom feed")
            affs = affiliations_by_entry(res.content)
            entries = list(parsed.entries)
            records = []
            for entry in entries:
                if entry.get("id", "").endswith("/errors"):
                    raise ValueError("arXiv rejected the historical query")
                published = parse_datetime(entry.get("published"))
                if published and since <= published < end:
                    payload = self._payload(entry, published, affs.get(entry.get("id", ""), {}))
                    records.append(RawRecord(stream=stream, external_id=payload["arxiv_id"], payload=payload))
            offset += len(entries)
            total = int(parsed.feed.get("opensearch_totalresults", 0) or 0)
            complete = len(entries) < per_page or (total > 0 and offset >= total)
            cursor = {"offset": offset, "complete": complete, "query": query}
            yield ChangeBatch(records=records, cursor=cursor, stats=stats())
            if complete:
                break

    @staticmethod
    def _payload(
        entry: dict[str, Any], published: datetime | None, affiliations: dict[str, str]
    ) -> dict[str, Any]:
        arxiv_id, version = split_arxiv_id(entry.get("id", ""))
        abs_url = entry.get("link") or f"https://arxiv.org/abs/{arxiv_id}"
        pdf_url = None
        for link in entry.get("links", []):
            if link.get("title") == "pdf" or link.get("type") == "application/pdf":
                pdf_url = link.get("href")
        authors = [a["name"] for a in entry.get("authors", []) if a.get("name")]
        primary = (entry.get("arxiv_primary_category") or {}).get("term")
        updated = parse_datetime(entry.get("updated"))
        return {
            "arxiv_id": arxiv_id,
            "version": version,
            "title": _clean(entry.get("title")),
            "summary": _clean(entry.get("summary")),
            "authors": authors,
            "affiliations": affiliations,
            "abs_url": abs_url,
            "pdf_url": pdf_url,
            "published": published.isoformat() if published else None,
            "updated": updated.isoformat() if updated else None,
            "primary_category": primary,
            "categories": [t.get("term") for t in entry.get("tags", []) if t.get("term")],
            "comment": entry.get("arxiv_comment"),
            "journal_ref": entry.get("arxiv_journal_ref"),
            "doi": entry.get("arxiv_doi"),
        }

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        meta: dict[str, Any] = {
            "arxiv_id": p.get("arxiv_id"),
            "version": p.get("version"),
            "categories": p.get("categories") or [],
            "primary_category": p.get("primary_category"),
            "pdf_url": p.get("pdf_url"),
            "comment": p.get("comment"),
            "updated": p.get("updated"),
        }
        if p.get("affiliations"):
            meta["affiliations"] = p["affiliations"]
        if p.get("journal_ref"):
            meta["journal_ref"] = p["journal_ref"]
        if p.get("doi"):
            meta["doi"] = p["doi"]
        return [
            Item(
                kind="paper",
                external_id=record.external_id,
                title=p.get("title"),
                url=p.get("abs_url"),
                text=p.get("summary"),
                authors=p.get("authors") or [],
                published_at=parse_datetime(p.get("published")),
                meta=meta,
            )
        ]
