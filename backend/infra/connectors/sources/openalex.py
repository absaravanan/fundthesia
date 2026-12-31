"""OpenAlex: author institutions over time and recent works (paid beyond a free tier).

Since Feb 2026 every request needs an API key. A free key gives a small
daily allowance (about $1/day of usage); beyond that usage is billed. The
connector is therefore off by default (``monthly_request_cap`` = 0) and
meant as a fallback for institution ids and affiliation history when
Semantic Scholar has gaps.

Streams:

* ``authors``  ``/authors/{id}`` (OpenAlex id ``A…`` or ``orcid:…``). First
  sight emits an ``openalex_author`` item; a change in last known
  institutions or the affiliation list emits ``profile_change``.
* ``works``    ``/works?filter=author.id:…,from_publication_date:…`` with
  cursor paging, newest first.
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
    Snapshot,
    SourceConnector,
    StreamSpec,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.budget import BUDGET_SCHEMA, MonthlyBudget
from infra.connectors.registry import register

API = "https://api.openalex.org"
WATCHED = ("display_name", "last_known_institutions", "affiliations")


def _short_id(value: str | None) -> str | None:
    if not value:
        return None
    return str(value).rstrip("/").rsplit("/", 1)[-1]


def abstract_from_index(index: dict[str, list[int]] | None) -> str | None:
    """OpenAlex ships abstracts as an inverted index ``{word: [positions]}``."""
    if not index:
        return None
    slots: dict[int, str] = {}
    for word, positions in index.items():
        for pos in positions:
            slots[int(pos)] = word
    return " ".join(slots[i] for i in sorted(slots)) or None


def _institutions(author: dict[str, Any]) -> list[str]:
    return [i.get("display_name") for i in author.get("last_known_institutions") or [] if i.get("display_name")]


@register
class OpenAlexConnector(SourceConnector):
    spec = ConnectorSpec(
        type="openalex",
        name="OpenAlex",
        category=Category.SOURCE,
        description=(
            "Author institution history and recent works from OpenAlex. Requires an API key; "
            "usage beyond the free daily allowance is billed, so a monthly request cap applies."
        ),
        config_schema={
            "type": "object",
            "properties": {
                "author_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Author ids",
                    "description": "OpenAlex author ids (A5023888391), URLs, or orcid:0000-0002-….",
                    "default": [],
                },
                "lookback_days": {"type": "integer", "title": "Works window (days)", "default": 120, "minimum": 7},
                "max_pages_per_author": {"type": "integer", "title": "Pages per author", "default": 2, "minimum": 1},
                "api_key": {
                    "type": "string",
                    "title": "API key",
                    "description": "Required since Feb 2026 (free key from openalex.org).",
                    "default": "",
                    "secret": True,
                },
                **BUDGET_SCHEMA,
            },
        },
        streams=(
            StreamSpec(name="authors", description="Author record, then institution changes", sync_mode="snapshot_diff", item_kind="openalex_author"),
            StreamSpec(name="works", description="Recent works of tracked authors", cursor_field="publication_date", item_kind="paper"),
        ),
        auth="api_key",
        cursor="snapshot",
        default_cron="45 3 * * 1",
        rate_limit=RateLimit(10, 1, "S", "Polite pool ~10 req/s; the binding limit is the daily usage budget"),
        cost="paid",
        docs_url="https://developers.openalex.org/",
        status="beta",
        supports_backfill=True,
        icon="graduation-cap",
    )

    def _params(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        key = (self.secrets.get("api_key") or "").strip()
        if not key:
            raise NotConfigured("OpenAlex api_key is not set (required since Feb 2026)", field="api_key")
        return {**(extra or {}), "api_key": key}

    async def _get(self, url: str, budget: MonthlyBudget, params: dict[str, Any] | None = None) -> Any:
        budget.reserve(1)
        res = await self.ctx.http.get(url, params=self._params(params))
        budget.spend(1)
        return res.json()

    def _ids(self) -> list[str]:
        out = []
        for raw in as_list(self.config.get("author_ids")):
            text = str(raw).strip()
            if text.lower().startswith("orcid:"):
                out.append("orcid:" + text.split(":", 1)[1].strip())
            elif text:
                out.append(_short_id(text) or text)
        return list(dict.fromkeys(out))

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        budget = MonthlyBudget("OpenAlex", cursor, self.config, self.ctx.now)
        if stream == "authors":
            for aid in self._ids():
                author = await self._get(f"{API}/authors/{aid}", budget)
                key = _short_id(author.get("id")) or aid
                watched = {f: author.get(f) for f in WATCHED}
                h = stable_hash(watched)
                previous = await self.ctx.snapshots.get(stream, key)
                records: list[RawRecord] = []
                if previous is None:
                    records.append(RawRecord(stream, key, {"kind": "openalex_author", "author": author}))
                elif previous.get("watched_hash") != h:
                    before = previous.get("author") or {}
                    records.append(
                        RawRecord(
                            stream,
                            f"{key}:{h[:12]}",
                            {
                                "kind": "profile_change",
                                "author": author,
                                "before_institutions": _institutions(before),
                                "detected_at": self.ctx.now.isoformat(),
                            },
                        )
                    )
                slim = {f: author.get(f) for f in (*WATCHED, "id", "orcid")}
                yield ChangeBatch(
                    records=records,
                    cursor={"usage": budget.snapshot()},
                    snapshots=[Snapshot(key=key, content={"author": slim, "watched_hash": h}, stream=stream)],
                )
        elif stream == "works":
            floor = (self.ctx.now - timedelta(days=int(self.config.get("lookback_days") or 120))).date()
            if since is not None and since.date() < floor:
                floor = since.date()
            pages = int(self.config.get("max_pages_per_author") or 2)
            for aid in self._ids():
                author_filter = f"author.orcid:{aid.split(':', 1)[1]}" if aid.startswith("orcid:") else f"author.id:{aid}"
                page_cursor = "*"
                records = []
                for _ in range(pages):
                    body = await self._get(
                        f"{API}/works",
                        budget,
                        {
                            "filter": f"{author_filter},from_publication_date:{floor.isoformat()}",
                            "sort": "publication_date:desc",
                            "per_page": 100,
                            "cursor": page_cursor,
                        },
                    )
                    for work in body.get("results") or []:
                        wid = _short_id(work.get("id"))
                        if wid:
                            records.append(RawRecord(stream, wid, {"tracked_author": aid, "work": work}))
                    page_cursor = (body.get("meta") or {}).get("next_cursor")
                    if not page_cursor:
                        break
                yield ChangeBatch(records=records, cursor={"usage": budget.snapshot()})
        else:
            raise ConnectorError(f"Unknown stream '{stream}'", ErrorClass.INVALID)

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        if record.stream == "works":
            w = p.get("work") or {}
            ids = w.get("ids") or {}
            loc = w.get("primary_location") or {}
            authorships = w.get("authorships") or []
            return [
                Item(
                    kind="paper",
                    external_id=record.external_id,
                    title=w.get("title") or w.get("display_name"),
                    url=loc.get("landing_page_url") or w.get("doi") or w.get("id"),
                    text=abstract_from_index(w.get("abstract_inverted_index")),
                    authors=[(a.get("author") or {}).get("display_name") for a in authorships if (a.get("author") or {}).get("display_name")],
                    published_at=parse_datetime(w.get("publication_date")),
                    meta={
                        "openalex_id": record.external_id,
                        "doi": w.get("doi"),
                        "ids": ids,
                        "venue": (loc.get("source") or {}).get("display_name"),
                        "cited_by_count": w.get("cited_by_count"),
                        "type": w.get("type"),
                        "author_institutions": [
                            {
                                "author": (a.get("author") or {}).get("display_name"),
                                "openalex_author": _short_id((a.get("author") or {}).get("id")),
                                "institutions": [i.get("display_name") for i in a.get("institutions") or []],
                            }
                            for a in authorships
                        ],
                        "tracked_author": p.get("tracked_author"),
                    },
                )
            ]
        a = p.get("author") or {}
        meta = {
            "platform": "openalex",
            "openalex_id": _short_id(a.get("id")),
            "orcid": a.get("orcid"),
            "name": a.get("display_name"),
            "aliases": a.get("display_name_alternatives") or [],
            "institutions": _institutions(a),
            "affiliations": [
                {"institution": (x.get("institution") or {}).get("display_name"), "years": x.get("years")}
                for x in a.get("affiliations") or []
            ],
            "works_count": a.get("works_count"),
            "cited_by_count": a.get("cited_by_count"),
            "h_index": (a.get("summary_stats") or {}).get("h_index"),
        }
        if p.get("kind") == "profile_change":
            return [
                Item(
                    kind="profile_change",
                    external_id=record.external_id,
                    title=f"OpenAlex: {a.get('display_name')} institutions changed",
                    url=a.get("id"),
                    text=f"{p.get('before_institutions')} -> {meta['institutions']}",
                    authors=[a.get("display_name")] if a.get("display_name") else [],
                    published_at=parse_datetime(p.get("detected_at")),
                    meta={**meta, "before_institutions": p.get("before_institutions")},
                )
            ]
        return [
            Item(
                kind="openalex_author",
                external_id=record.external_id,
                title=f"{a.get('display_name')} (OpenAlex {meta['openalex_id']})",
                url=a.get("id"),
                text=", ".join(meta["institutions"]) or None,
                authors=[a.get("display_name")] if a.get("display_name") else [],
                meta=meta,
            )
        ]
