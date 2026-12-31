"""Semantic Scholar Academic Graph: author identities, affiliations and papers.

Feeds identity resolution (S2 ``authorId`` with ORCID / DBLP external ids,
homepage, aliases) and the affiliation-history signal, and ranks the "layer
below" by recent output. The API is free; a key (``x-api-key``) gives a
dedicated 1 request/second, which is the limit we plan for.

Streams:

* ``authors``  ``POST /author/batch`` (≤1000 ids per call) for tracked author
  ids. First sight emits a ``scholar_author`` item; a later change in
  affiliations, name, aliases or homepage emits a ``profile_change`` item.
  Metrics (paperCount, citationCount, hIndex) are kept in the snapshot but do
  not trigger items on their own.
* ``papers``   ``GET /author/{id}/papers`` per tracked author, keeping papers
  whose publication date falls inside ``lookback_days``. Items are
  re-upserted when citation counts move (the runtime diffs content hashes).
* ``author_search`` ``GET /author/search`` for each name in ``search_names``,
  once per name: ``author_candidate`` items for the identity review queue.
  Never merged automatically.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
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
    Snapshot,
    SourceConnector,
    StreamSpec,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.registry import register

logger = logging.getLogger(__name__)

API = "https://api.semanticscholar.org/graph/v1"
AUTHOR_FIELDS = "authorId,externalIds,url,name,aliases,affiliations,homepage,paperCount,citationCount,hIndex"
PAPER_FIELDS = (
    "paperId,externalIds,url,title,abstract,venue,year,publicationDate,authors,"
    "citationCount,influentialCitationCount,openAccessPdf,fieldsOfStudy"
)
SEARCH_FIELDS = "authorId,name,aliases,affiliations,homepage,paperCount,citationCount,hIndex,externalIds"
BATCH_SIZE = 1000
PAGE_SIZE = 100
WATCHED = ("name", "aliases", "affiliations", "homepage")


def _author_ids(value: Any) -> list[str]:
    out: list[str] = []
    for raw in as_list(value):
        text = str(raw).strip()
        # Accept full profile URLs: https://www.semanticscholar.org/author/Name/123456
        if "/" in text:
            text = text.rstrip("/").rsplit("/", 1)[-1]
        if text.isdigit():
            out.append(text)
    return list(dict.fromkeys(out))


@register
class SemanticScholarConnector(SourceConnector):
    spec = ConnectorSpec(
        type="scholar",
        name="Semantic Scholar",
        category=Category.SOURCE,
        description=(
            "Author identities (ORCID/DBLP ids, homepage, aliases), affiliation changes and recent papers "
            "with citation counts from the Semantic Scholar Academic Graph."
        ),
        config_schema={
            "type": "object",
            "properties": {
                "author_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Author ids",
                    "description": "Semantic Scholar author ids or profile URLs of tracked people.",
                    "default": [],
                },
                "search_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Names to resolve",
                    "description": "People without a known author id; each name is searched once and candidates go to review.",
                    "default": [],
                },
                "lookback_days": {
                    "type": "integer",
                    "title": "Paper window (days)",
                    "description": "Papers published within this window are emitted (and refreshed for citations).",
                    "default": 120,
                    "minimum": 7,
                    "maximum": 3650,
                },
                "max_pages_per_author": {
                    "type": "integer",
                    "title": "Paper pages per author",
                    "description": "Pages of 100 papers read per author per run (prolific authors are capped).",
                    "default": 3,
                    "minimum": 1,
                    "maximum": 50,
                },
                "max_candidates": {
                    "type": "integer",
                    "title": "Candidates per name",
                    "default": 5,
                    "minimum": 1,
                    "maximum": 50,
                },
                "api_key": {
                    "type": "string",
                    "title": "API key",
                    "description": "Free key from semanticscholar.org/product/api; without it requests share a public pool.",
                    "default": "",
                    "secret": True,
                },
            },
        },
        streams=(
            StreamSpec(
                name="authors",
                description="Tracked authors: identity record, then affiliation / name changes",
                sync_mode="snapshot_diff",
                item_kind="scholar_author",
            ),
            StreamSpec(
                name="papers",
                description="Recent papers of tracked authors with citation counts",
                cursor_field="publicationDate",
                item_kind="paper",
            ),
            StreamSpec(
                name="author_search",
                description="Candidate author ids for names without one (identity review queue)",
                sync_mode="full_refresh",
                item_kind="author_candidate",
            ),
        ),
        auth="api_key",
        cursor="snapshot",
        default_cron="15 3 * * *",
        rate_limit=RateLimit(1, 1, "C", "Introductory API-key limit: 1 request/second across all endpoints"),
        docs_url="https://api.semanticscholar.org/api-docs/graph",
        status="beta",
        supports_backfill=True,
        icon="graduation-cap",
    )

    def _headers(self) -> dict[str, str]:
        key = (self.secrets.get("api_key") or "").strip()
        return {"x-api-key": key} if key else {}

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        if stream == "authors":
            async for batch in self._authors(stream, cursor):
                yield batch
        elif stream == "papers":
            async for batch in self._papers(stream, since, cursor):
                yield batch
        elif stream == "author_search":
            async for batch in self._search(stream, cursor):
                yield batch
        else:
            raise ConnectorError(f"Unknown stream '{stream}'", ErrorClass.INVALID)

    # -- authors ----------------------------------------------------------------
    async def _authors(self, stream: str, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        ids = _author_ids(self.config.get("author_ids"))
        for start in range(0, len(ids), BATCH_SIZE):
            chunk = ids[start : start + BATCH_SIZE]
            res = await self.ctx.http.request(
                "POST", f"{API}/author/batch", params={"fields": AUTHOR_FIELDS}, json={"ids": chunk}, headers=self._headers()
            )
            data = res.json()
            if not isinstance(data, list):
                raise ConnectorError("Unexpected author batch payload", ErrorClass.INVALID)
            records: list[RawRecord] = []
            snapshots: list[Snapshot] = []
            for requested, author in zip(chunk, data):
                if not author:  # unknown id: S2 returns null in that slot
                    logger.info("scholar: author %s not found", requested)
                    continue
                aid = str(author.get("authorId") or requested)
                watched = {f: author.get(f) for f in WATCHED}
                watched_hash = stable_hash(watched)
                previous = await self.ctx.snapshots.get(stream, aid)
                if previous is None:
                    records.append(RawRecord(stream, aid, {"kind": "scholar_author", "author": author}))
                elif previous.get("watched_hash") != watched_hash:
                    before = previous.get("author") or {}
                    changes = {
                        f: {"before": before.get(f), "after": author.get(f)}
                        for f in WATCHED
                        if stable_hash(before.get(f)) != stable_hash(author.get(f))
                    }
                    records.append(
                        RawRecord(
                            stream,
                            f"{aid}:{watched_hash[:12]}",
                            {
                                "kind": "profile_change",
                                "author": author,
                                "changes": changes,
                                "detected_at": self.ctx.now.isoformat(),
                            },
                        )
                    )
                snapshots.append(Snapshot(key=aid, content={"author": author, "watched_hash": watched_hash}, stream=stream))
            yield ChangeBatch(records=records, cursor={"checked_at": self.ctx.now.isoformat()}, snapshots=snapshots)

    # -- papers -----------------------------------------------------------------
    async def _papers(self, stream: str, since: datetime | None, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        lookback = int(self.config.get("lookback_days") or 120)
        floor = (self.ctx.now - timedelta(days=lookback)).date()
        if since is not None and since.date() < floor:
            floor = since.date()  # backfill asks for a longer window
        max_pages = int(self.config.get("max_pages_per_author") or 3)
        for aid in _author_ids(self.config.get("author_ids")):
            records: list[RawRecord] = []
            offset = 0
            for _ in range(max_pages):
                res = await self.ctx.http.get(
                    f"{API}/author/{aid}/papers",
                    params={"fields": PAPER_FIELDS, "limit": PAGE_SIZE, "offset": offset},
                    headers=self._headers(),
                )
                body = res.json() or {}
                papers = body.get("data") or []
                for paper in papers:
                    published = _paper_date(paper)
                    if published is None or published < floor or not paper.get("paperId"):
                        continue
                    records.append(RawRecord(stream, str(paper["paperId"]), {"author_id": aid, "paper": paper}))
                nxt = body.get("next")
                if nxt is None or not papers:
                    break
                offset = int(nxt)
            yield ChangeBatch(records=records, cursor={"checked_at": self.ctx.now.isoformat()})

    # -- search -----------------------------------------------------------------
    async def _search(self, stream: str, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        done: list[str] = list(cursor.get("searched") or [])
        done_set = set(done)
        limit = int(self.config.get("max_candidates") or 5)
        for name in dict.fromkeys(n.strip() for n in as_list(self.config.get("search_names")) if n.strip()):
            key = name.lower()
            if key in done_set:
                continue
            res = await self.ctx.http.get(
                f"{API}/author/search", params={"query": name, "fields": SEARCH_FIELDS, "limit": limit}, headers=self._headers()
            )
            candidates = (res.json() or {}).get("data") or []
            records = [
                RawRecord(
                    stream,
                    f"{key}:{c.get('authorId')}",
                    {"query": name, "rank": i, "candidates_total": len(candidates), "author": c},
                )
                for i, c in enumerate(candidates)
                if c.get("authorId")
            ]
            done.append(key)
            done_set.add(key)
            yield ChangeBatch(records=records, cursor={"searched": list(done)})

    # -- normalize --------------------------------------------------------------
    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        if record.stream == "papers":
            paper = p.get("paper") or {}
            ext = paper.get("externalIds") or {}
            arxiv = ext.get("ArXiv")
            pdf = (paper.get("openAccessPdf") or {}).get("url")
            return [
                Item(
                    kind="paper",
                    external_id=record.external_id,
                    title=paper.get("title"),
                    url=f"https://arxiv.org/abs/{arxiv}" if arxiv else paper.get("url"),
                    text=paper.get("abstract"),
                    authors=[a.get("name") for a in paper.get("authors") or [] if a.get("name")],
                    published_at=parse_datetime(paper.get("publicationDate")) or parse_datetime(f"{paper.get('year')}-01-01"),
                    meta={
                        "s2_paper_id": paper.get("paperId"),
                        "s2_url": paper.get("url"),
                        "external_ids": ext,
                        "arxiv_id": arxiv,
                        "doi": ext.get("DOI"),
                        "venue": paper.get("venue"),
                        "year": paper.get("year"),
                        "citation_count": paper.get("citationCount"),
                        "influential_citation_count": paper.get("influentialCitationCount"),
                        "fields_of_study": paper.get("fieldsOfStudy") or [],
                        "pdf_url": pdf,
                        "author_ids": [a.get("authorId") for a in paper.get("authors") or []],
                        "tracked_author_id": p.get("author_id"),
                    },
                )
            ]
        author = p.get("author") or {}
        meta = _author_meta(author)
        if record.stream == "author_search":
            return [
                Item(
                    kind="author_candidate",
                    external_id=record.external_id,
                    title=f"{p.get('query')} → {author.get('name')} ({author.get('authorId')})",
                    url=author.get("url") or f"https://www.semanticscholar.org/author/{author.get('authorId')}",
                    text=", ".join(author.get("affiliations") or []) or None,
                    authors=[author.get("name")] if author.get("name") else [],
                    meta={**meta, "query": p.get("query"), "rank": p.get("rank"), "candidates_total": p.get("candidates_total")},
                )
            ]
        if p.get("kind") == "profile_change":
            changed = sorted((p.get("changes") or {}).keys())
            return [
                Item(
                    kind="profile_change",
                    external_id=record.external_id,
                    title=f"Semantic Scholar: {author.get('name')} changed {', '.join(changed)}",
                    url=author.get("url"),
                    text="\n".join(f"{f}: {v.get('before')!r} -> {v.get('after')!r}" for f, v in (p.get("changes") or {}).items()),
                    authors=[author.get("name")] if author.get("name") else [],
                    published_at=parse_datetime(p.get("detected_at")),
                    meta={**meta, "platform": "semantic_scholar", "changed_fields": changed, "changes": p.get("changes")},
                )
            ]
        return [
            Item(
                kind="scholar_author",
                external_id=record.external_id,
                title=f"{author.get('name')} (S2 {author.get('authorId')})",
                url=author.get("url"),
                text=", ".join(author.get("affiliations") or []) or None,
                authors=[author.get("name")] if author.get("name") else [],
                meta={**meta, "platform": "semantic_scholar"},
            )
        ]


def _author_meta(author: dict[str, Any]) -> dict[str, Any]:
    ext = author.get("externalIds") or {}
    return {
        "s2_author_id": author.get("authorId"),
        "name": author.get("name"),
        "aliases": author.get("aliases") or [],
        "affiliations": author.get("affiliations") or [],
        "homepage": author.get("homepage"),
        "external_ids": ext,
        "orcid": ext.get("ORCID"),
        "dblp": ext.get("DBLP"),
        "paper_count": author.get("paperCount"),
        "citation_count": author.get("citationCount"),
        "h_index": author.get("hIndex"),
    }


def _paper_date(paper: dict[str, Any]) -> date | None:
    dt = parse_datetime(paper.get("publicationDate"))
    if dt:
        return dt.date()
    year = paper.get("year")
    # Year-only papers count as 1 Jan, so they only enter a window that reaches back that far.
    return date(int(year), 1, 1) if isinstance(year, int) else None
