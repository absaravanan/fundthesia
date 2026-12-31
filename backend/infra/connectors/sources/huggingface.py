"""Hugging Face Hub: new models / datasets / spaces per author, and Daily Papers.

Streams:

* ``models`` / ``datasets`` / ``spaces``  ``/api/{models|datasets|spaces}?author=X
  &sort=createdAt&direction=-1``; cursor per author = newest ``createdAt``
  plus the ids seen at or after it.
* ``daily_papers``  ``/api/daily_papers?date=YYYY-MM-DD`` for today and the
  previous day; cursor = recently seen paper ids. ``external_id`` is the
  arXiv id, so papers merge with the arXiv connector's items.

Downloads and likes are recorded in ``meta`` at first sight (they are not
re-polled per item).
"""

from __future__ import annotations

import re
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
    RateLimit,
    RawRecord,
    SourceConnector,
    StreamSpec,
    WindowCoverage,
    as_list,
    parse_datetime,
)
from infra.connectors.registry import register

API = "https://huggingface.co/api"
SITE = "https://huggingface.co"
SEEN_PER_AUTHOR = 300
SEEN_PAPERS = 500
MAX_DAILY_PAPER_DAYS = 92  # cap on days walked back for Daily Papers during a backfill (about a quarter)

# stream -> (API path, item kind, URL prefix on the site, config toggle)
REPO_STREAMS: dict[str, tuple[str, str, str, str | None]] = {
    "models": ("models", "model", "", None),
    "datasets": ("datasets", "dataset", "datasets/", "include_datasets"),
    "spaces": ("spaces", "space", "spaces/", "include_spaces"),
}


@register
class HuggingFaceConnector(SourceConnector):
    spec = ConnectorSpec(
        type="huggingface",
        name="Hugging Face Hub",
        category=Category.SOURCE,
        description="New models, datasets and spaces from chosen orgs/users, plus Hugging Face Daily Papers.",
        config_schema={
            "type": "object",
            "properties": {
                "authors": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Authors",
                    "description": "Hub organizations or users (e.g. meta-llama, deepseek-ai, Qwen).",
                    "default": [],
                },
                "include_datasets": {
                    "type": "boolean",
                    "title": "Include datasets",
                    "description": "Also ingest new datasets from these authors.",
                    "default": True,
                },
                "include_spaces": {
                    "type": "boolean",
                    "title": "Include spaces",
                    "description": "Also ingest new Spaces (demos) from these authors.",
                    "default": False,
                },
                "include_daily_papers": {
                    "type": "boolean",
                    "title": "Include Daily Papers",
                    "description": (
                        "Ingest the curated Daily Papers list (today and yesterday; during a backfill, every day "
                        f"back to the window start, up to {MAX_DAILY_PAPER_DAYS} days). The list is global, not "
                        "per author, so it defaults to on only for a connection without authors; enable it on one "
                        "connection per workspace to avoid storing the same papers once per lab."
                    ),
                },
                "limit_per_author": {
                    "type": "integer",
                    "title": "Limit per author",
                    "description": (
                        "Newest repos fetched per author and type on each run (one page). During a backfill, "
                        "repos created before the window are dropped and an author whose full page is still "
                        "newer than the window start is reported as window_covered: false."
                    ),
                    "default": 50,
                    "minimum": 1,
                    "maximum": 1000,
                },
                "history_max_pages": {"type": "integer", "minimum": 1, "maximum": 100, "default": 10,
                    "description": "Pages per author per historical run; the next run resumes remaining pages."},
                "history_fetch_cards": {"type": "boolean", "default": True},
                "history_max_cards": {"type": "integer", "minimum": 0, "maximum": 500, "default": 20},
                "token": {
                    "type": "string",
                    "title": "Access token",
                    "description": "Optional read token (higher rate limits, gated/private repos you can see).",
                    "default": "",
                    "secret": True,
                },
                "webhook_secret": {
                    "type": "string", "title": "Webhook secret", "default": "", "secret": True,
                    "description": "Secret for this connection's workspace-qualified Hugging Face webhook URL.",
                },
            },
        },
        streams=(
            StreamSpec(name="models", description="New models per author", cursor_field="createdAt", item_kind="model"),
            StreamSpec(name="datasets", description="New datasets per author", cursor_field="createdAt", item_kind="dataset"),
            StreamSpec(name="spaces", description="New Spaces per author", cursor_field="createdAt", item_kind="space"),
            StreamSpec(name="daily_papers", description="Hugging Face Daily Papers", cursor_field="publishedAt", item_kind="paper"),
        ),
        auth="bearer",
        cursor="timestamp",
        default_cron="0 */6 * * *",
        rate_limit=RateLimit(5, 1, "A", "No per-endpoint limit published for the Hub API; polite default"),
        docs_url="https://huggingface.co/docs/hub/api",
        status="stable",
        supports_backfill=True,
        icon="huggingface",
    )

    def _headers(self) -> dict[str, str]:
        token = (self.secrets.get("token") or "").strip()
        return {"Authorization": f"Bearer {token}"} if token else {}

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        if stream in REPO_STREAMS:
            toggle = REPO_STREAMS[stream][3]
            default = toggle == "include_datasets"
            if toggle and not self.config.get(toggle, default):
                if self.ctx.historical_scope:
                    yield ChangeBatch(records=[], cursor=cursor, stats={"not_applicable": True, "reason": "stream disabled by configuration"})
                return
            async for batch in self._repos(stream, since, cursor):
                yield batch
        elif stream == "daily_papers":
            # Daily Papers is one global list: per-author connections skip it unless explicitly enabled.
            if not self.config.get("include_daily_papers", not as_list(self.config.get("authors"))):
                if self.ctx.historical_scope:
                    yield ChangeBatch(records=[], cursor=cursor, stats={"not_applicable": True, "reason": "global papers stream disabled on this author connection"})
                return
            async for batch in self._daily_papers(stream, since, cursor):
                yield batch
        else:
            raise ConnectorError(f"Unknown stream '{stream}'", ErrorClass.INVALID)

    # -- models / datasets / spaces --------------------------------------
    async def _repos(self, stream: str, since: datetime | None, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        if self.ctx.historical_scope:
            async for batch in self._history_repos(stream, since=since, cursor=cursor):
                yield batch
            return
        path, _kind, _prefix, _toggle = REPO_STREAMS[stream]
        limit = int(self.config.get("limit_per_author") or 50)
        authors_state: dict[str, Any] = {k: dict(v) for k, v in (cursor.get("authors") or {}).items()}
        cov = WindowCoverage(since)
        for author in as_list(self.config.get("authors")):
            astate = authors_state.get(author) or {}
            last = parse_datetime(astate.get("last_created"))
            bound = last or since
            seen = list(astate.get("seen") or [])
            seen_set = set(seen)
            data = await self.ctx.http.get_json(
                f"{API}/{path}",
                params={"author": author, "sort": "createdAt", "direction": -1, "limit": limit, "full": "false"},
                headers=self._headers(),
            )
            if not isinstance(data, list):
                raise ConnectorError(f"Unexpected payload for {path} of {author}", ErrorClass.INVALID)
            records: list[RawRecord] = []
            newest = last
            cov.observe(author, (parse_datetime(r.get("createdAt")) for r in data), more=len(data) >= limit)
            for repo in data:
                repo_id = repo.get("id") or repo.get("modelId")
                if not repo_id:
                    continue
                created = parse_datetime(repo.get("createdAt"))
                if not cov.in_window(created):
                    continue
                if bound and created and created < bound:
                    continue
                if repo_id in seen_set:
                    continue
                seen_set.add(repo_id)
                seen.append(repo_id)
                if created and (newest is None or created > newest):
                    newest = created
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=repo_id,
                        payload={
                            "id": repo_id,
                            "author": repo.get("author") or author,
                            "createdAt": repo.get("createdAt"),
                            "lastModified": repo.get("lastModified"),
                            "downloads": repo.get("downloads"),
                            "likes": repo.get("likes"),
                            "pipeline_tag": repo.get("pipeline_tag"),
                            "library_name": repo.get("library_name"),
                            "tags": repo.get("tags") or [],
                            "sdk": repo.get("sdk"),
                            "gated": repo.get("gated"),
                            "description": repo.get("description"),
                        },
                    )
                )
            authors_state[author] = {
                "last_created": newest.isoformat() if newest else None,
                "seen": seen[-SEEN_PER_AUTHOR:],
            }
            yield ChangeBatch(
                records=records,
                cursor={"authors": {k: dict(v) for k, v in authors_state.items()}},
                stats=cov.stats(),
            )

    # -- daily papers -----------------------------------------------------
    async def _daily_papers(
        self, stream: str, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        seen = list(cursor.get("seen") or [])
        seen_set = set(seen)
        today = ((self.ctx.window_end - timedelta(microseconds=1)) if self.ctx.window_end else self.ctx.now).date()
        cov = WindowCoverage(since)
        span = 2
        if since is not None:
            # One request per featured day back to the window start (bounded).
            wanted = (today - since.date()).days + 1
            span = max(2, min(wanted, MAX_DAILY_PAPER_DAYS))
            if wanted > MAX_DAILY_PAPER_DAYS:
                cov.mark_uncovered(f"daily_papers>{MAX_DAILY_PAPER_DAYS}d")
            cov.oldest_seen_at = datetime.combine(
                today - timedelta(days=span - 1), datetime.min.time(), tzinfo=since.tzinfo
            )
        completed_days = set(cursor.get("completed_days") or []) if self.ctx.historical_scope else set()
        # Today first: a paper featured on several days keeps its freshest counts.
        for day in (today - timedelta(days=n) for n in range(span)):
            if day.isoformat() in completed_days:
                continue
            data = await self.ctx.http.get_json(
                f"{API}/daily_papers", params={"date": day.isoformat()}, headers=self._headers()
            )
            records: list[RawRecord] = []
            for entry in data or []:
                paper = entry.get("paper") or {}
                pid = paper.get("id")
                if not pid or pid in seen_set:
                    continue
                seen_set.add(pid)
                seen.append(pid)
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=str(pid),
                        payload={
                            "id": pid,
                            "title": paper.get("title") or entry.get("title"),
                            "summary": paper.get("summary"),
                            "authors": [a.get("name") for a in paper.get("authors") or [] if a.get("name")],
                            "publishedAt": paper.get("publishedAt"),
                            "featuredAt": entry.get("publishedAt"),
                            "upvotes": paper.get("upvotes"),
                            "numComments": entry.get("numComments"),
                            "ai_keywords": paper.get("ai_keywords") or [],
                            "github_repo": paper.get("githubRepo"),
                            "daily_date": day.isoformat(),
                        },
                    )
                )
            completed_days.add(day.isoformat())
            extra = {"completed_days": sorted(completed_days)} if self.ctx.historical_scope else {}
            stats = cov.stats()
            if self.ctx.historical_scope:
                stats.update({"window_covered": len(completed_days) >= span and cov.covered,
                              "completed_days": len(completed_days), "requested_days": span})
            yield ChangeBatch(records=records, cursor={"seen": seen[-SEEN_PAPERS:], **extra}, stats=stats)
        if self.ctx.historical_scope:
            yield ChangeBatch(records=[], cursor={"seen": seen[-SEEN_PAPERS:], "completed_days": sorted(completed_days)},
                stats={**cov.stats(), "window_covered": len(completed_days) >= span and cov.covered,
                       "completed_days": len(completed_days), "requested_days": span})

    async def _history_repos(self, stream: str, *, since: datetime, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        path, _kind, prefix, _toggle = REPO_STREAMS[stream]
        authors = list(dict.fromkeys(as_list(self.config.get("authors"))))
        history = {k: dict(v) for k, v in (cursor.get("history") or {}).items()}
        limit = max(1, min(100, int(self.config.get("limit_per_author") or 50)))
        pages = max(1, min(100, int(self.config.get("history_max_pages") or 10)))
        max_cards = max(0, min(500, int(self.config.get("history_max_cards", 20))))
        cards = 0
        def stats():
            return {"window_since": since.isoformat(), "window_end": self.ctx.window_end.isoformat(),
                    "window_covered": all(history.get(a, {}).get("complete") for a in authors),
                    "window_uncovered": [a for a in authors if not history.get(a, {}).get("complete")],
                    "subjects": history, "content_limit": "Cards and metrics are current captured versions, not historical snapshots"}
        for author in authors:
            state = history.get(author, {})
            if state.get("complete"):
                continue
            for _ in range(pages):
                url = state.get("next_url") or f"{API}/{path}"
                if not url.startswith(f"{API}/{path}?") and url != f"{API}/{path}":
                    raise ValueError("Unexpected Hugging Face pagination origin")
                params = None if state.get("next_url") else {"author": author, "sort": "createdAt", "direction": -1,
                                                            "limit": limit, "full": "true"}
                res = await self.ctx.http.get(url, params=params, headers=self._headers())
                data = res.json()
                if not isinstance(data, list):
                    raise ConnectorError("Unexpected Hugging Face history response", ErrorClass.INVALID)
                match = re.search(r'<([^>]+)>;\s*rel="next"', res.headers.get("link", ""))
                next_url = match.group(1) if match else None
                reached = any((date := parse_datetime(r.get("createdAt"))) is not None and date < since for r in data)
                records = []
                for repo in data:
                    rid = repo.get("id") or repo.get("modelId")
                    created = parse_datetime(repo.get("createdAt"))
                    if not rid or not created or not since <= created < self.ctx.window_end:
                        continue
                    description = repo.get("description")
                    card_status = "metadata_only"
                    if self.config.get("history_fetch_cards", True) and cards < max_cards:
                        try:
                            card = await self.ctx.http.get(f"{SITE}/{prefix}{rid}/raw/main/README.md", headers=self._headers())
                            description = card.text[:40000]
                            card_status = "captured_current"
                        except Exception:
                            card_status = "unavailable"
                        cards += 1
                    records.append(RawRecord(stream=stream, external_id=rid, payload={**repo, "id": rid,
                        "author": repo.get("author") or author, "description": description, "card_status": card_status}))
                state = {"next_url": next_url, "complete": reached or not next_url,
                         "pages": int(state.get("pages", 0)) + 1, "count": int(state.get("count", 0)) + len(data)}
                history[author] = state
                yield ChangeBatch(records=records, cursor={"history": history}, stats=stats())
                if state["complete"]:
                    break
        yield ChangeBatch(records=[], cursor={"history": history}, stats=stats())

    # -- normalize --------------------------------------------------------
    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        if record.stream == "daily_papers":
            return [
                Item(
                    kind="paper",
                    external_id=record.external_id,
                    title=p.get("title"),
                    url=f"{SITE}/papers/{p.get('id')}",
                    text=p.get("summary"),
                    authors=p.get("authors") or [],
                    published_at=parse_datetime(p.get("publishedAt")),
                    meta={
                        "arxiv_id": p.get("id"),
                        "arxiv_url": f"https://arxiv.org/abs/{p.get('id')}",
                        "upvotes": p.get("upvotes"),
                        "num_comments": p.get("numComments"),
                        "featured_at": p.get("featuredAt"),
                        "daily_date": p.get("daily_date"),
                        "keywords": p.get("ai_keywords") or [],
                        "github_repo": p.get("github_repo"),
                        "source": "hf_daily_papers",
                    },
                )
            ]
        _path, kind, prefix, _toggle = REPO_STREAMS.get(record.stream or "models", REPO_STREAMS["models"])
        return [
            Item(
                kind=kind,
                external_id=record.external_id,
                title=p.get("id"),
                url=f"{SITE}/{prefix}{p.get('id')}",
                text=p.get("description"),
                authors=[p["author"]] if p.get("author") else [],
                published_at=parse_datetime(p.get("createdAt")),
                meta={
                    "author": p.get("author"),
                    "downloads": p.get("downloads"),
                    "likes": p.get("likes"),
                    "pipeline_tag": p.get("pipeline_tag"),
                    "library_name": p.get("library_name"),
                    "tags": p.get("tags") or [],
                    "last_modified": p.get("lastModified"),
                    "card_status": p.get("card_status"),
                    "sdk": p.get("sdk"),
                    "gated": p.get("gated"),
                },
            )
        ]
