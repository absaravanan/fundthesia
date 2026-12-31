"""Daily snapshot diff of lab job boards (Greenhouse, Ashby, Lever).

Each board is fetched from its public JSON API, normalized to a common
posting dict and diffed against the previous snapshot. New ids become
``job_posted`` records, ids gone since the last run become ``job_removed``.
The first run emits ``job_posted`` for every open role with
``meta.baseline = true`` so downstream consumers can skip them while still
having the opening headcount.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorSpec,
    Item,
    RateLimit,
    RawRecord,
    Snapshot,
    SourceConnector,
    StreamSpec,
    parse_datetime,
)
from infra.connectors.registry import register

PROVIDERS = ("greenhouse", "ashby", "lever")


def board_url(provider: str, board: str) -> str:
    if provider == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=false"
    if provider == "ashby":
        return f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=false"
    if provider == "lever":
        return f"https://api.lever.co/v0/postings/{board}?mode=json"
    raise ValueError(f"Unknown job board provider '{provider}'")


def _iso(value: Any) -> str | None:
    dt = parse_datetime(value)
    return dt.isoformat() if dt else None


def _name(value: Any) -> str | None:
    if isinstance(value, dict):
        return value.get("name") or value.get("location")
    return str(value) if value else None


def normalize_postings(provider: str, data: Any) -> list[dict[str, Any]]:
    """Provider JSON -> [{id, title, url, location, department, team, posted_at}]."""
    out: list[dict[str, Any]] = []
    if provider == "greenhouse":
        for job in (data or {}).get("jobs") or []:
            depts = [d.get("name") for d in job.get("departments") or [] if d.get("name")]
            out.append(
                {
                    "id": str(job.get("id")),
                    "title": job.get("title"),
                    "url": job.get("absolute_url"),
                    "location": _name(job.get("location")),
                    "department": depts[0] if depts else None,
                    "team": depts[-1] if len(depts) > 1 else None,
                    "posted_at": _iso(job.get("first_published") or job.get("updated_at")),
                    "date_basis": "first_published" if job.get("first_published") else "updated_at",
                }
            )
    elif provider == "ashby":
        for job in (data or {}).get("jobs") or []:
            if job.get("isListed") is False:
                continue
            out.append(
                {
                    "id": str(job.get("id")),
                    "title": job.get("title"),
                    "url": job.get("jobUrl"),
                    "location": _name(job.get("location")),
                    "department": job.get("department"),
                    "team": job.get("team"),
                    "posted_at": _iso(job.get("publishedAt")),
                    "employment_type": job.get("employmentType"),
                }
            )
    elif provider == "lever":
        for job in data or []:
            cats = job.get("categories") or {}
            created = job.get("createdAt")
            out.append(
                {
                    "id": str(job.get("id")),
                    "title": job.get("text"),
                    "url": job.get("hostedUrl"),
                    "location": cats.get("location"),
                    "department": cats.get("department"),
                    "team": cats.get("team"),
                    "posted_at": _iso(created / 1000 if isinstance(created, (int, float)) else created),
                    "employment_type": cats.get("commitment"),
                }
            )
    else:
        raise ValueError(f"Unknown job board provider '{provider}'")
    return [p for p in out if p["id"] and p["id"] != "None"]


@register
class JobBoardConnector(SourceConnector):
    spec = ConnectorSpec(
        type="job_board",
        name="Job boards (Greenhouse / Ashby / Lever)",
        category=Category.WEB,
        description=(
            "Daily snapshot diff of public job boards: new and removed postings plus open-role "
            "counts per board, for hiring and headcount trends."
        ),
        config_schema={
            "type": "object",
            "required": ["boards"],
            "properties": {
                "boards": {
                    "type": "array",
                    "title": "Boards",
                    "description": "Job boards to track.",
                    "items": {
                        "type": "object",
                        "required": ["provider", "board"],
                        "properties": {
                            "provider": {
                                "type": "string",
                                "title": "Provider",
                                "enum": list(PROVIDERS),
                                "default": "greenhouse",
                            },
                            "board": {
                                "type": "string",
                                "title": "Board token",
                                "description": "Company slug in the board URL, e.g. anthropic (Greenhouse) or openai (Ashby).",
                            },
                            "label": {"type": "string", "title": "Label", "description": "Display name, e.g. Anthropic."},
                        },
                    },
                },
            },
        },
        streams=(
            StreamSpec(
                name="postings",
                description="Job postings added to or removed from each board",
                sync_mode="snapshot_diff",
                item_kind="job_posted",
            ),
        ),
        cursor="snapshot",
        default_cron="0 6 * * *",
        rate_limit=RateLimit(1, 1, "A", "Public board APIs publish no limit; one request per board per day"),
        status="stable",
        supports_backfill=False,
        icon="briefcase",
        docs_url="https://developers.greenhouse.io/job-board.html",
    )

    def _boards(self) -> list[dict[str, str]]:
        out = []
        for b in self.config.get("boards") or []:
            if not isinstance(b, dict) or not b.get("board"):
                continue
            provider = (b.get("provider") or "greenhouse").lower()
            out.append({"provider": provider, "board": b["board"], "label": b.get("label") or b["board"]})
        return out

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        boards_state: dict[str, Any] = dict(cursor.get("boards") or {})
        now = self.ctx.now
        day = now.date().isoformat()
        for b in self._boards():
            provider, board, label = b["provider"], b["board"], b["label"]
            key = f"{provider}:{board}"
            data = await self.ctx.http.get_json(board_url(provider, board))
            postings = normalize_postings(provider, data)
            current = {p["id"]: p for p in postings}
            if self.ctx.historical_scope:
                eligible = [p for p in postings if p.get("posted_at") and p.get("date_basis") != "updated_at"]
                yield ChangeBatch(records=[RawRecord(stream=stream, external_id=f"{key}:{p['id']}:posted",
                    payload={"provider": provider, "board": board, "label": label, "open_roles": len(current),
                        "event": "job_posted", "baseline": True, "historical_current_board": True,
                        "detected_at": now.isoformat(), "posting": p}) for p in eligible],
                    cursor={"boards": {**boards_state, key: {"checked_at": now.isoformat()}}},
                    stats={"window_covered": False, "current_open_roles": len(current),
                        "excluded_without_publication_date": len(postings) - len(eligible),
                        "coverage_limit": "Current open postings only; removed roles and historical headcount unavailable. Updated dates are not publication dates."})
                continue
            previous = await self.ctx.snapshots.get(stream, key)
            baseline = previous is None
            old: dict[str, Any] = previous or {}
            open_roles = len(current)
            common = {
                "provider": provider,
                "board": board,
                "label": label,
                "open_roles": open_roles,
                "previous_open_roles": None if baseline else len(old),
                "detected_at": now.isoformat(),
            }
            records: list[RawRecord] = []
            for job_id, posting in current.items():
                if job_id in old:
                    continue
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=f"{key}:{job_id}:posted",
                        payload={**common, "event": "job_posted", "baseline": baseline, "posting": posting},
                    )
                )
            for job_id, posting in old.items():
                if job_id in current:
                    continue
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=f"{key}:{job_id}:removed:{day}",
                        payload={**common, "event": "job_removed", "baseline": False, "posting": posting},
                    )
                )
            boards_state[key] = {"open_roles": open_roles, "checked_at": now.isoformat()}
            yield ChangeBatch(
                records=records,
                cursor={"boards": dict(boards_state)},
                snapshots=[Snapshot(key=key, content=current, stream=stream)],
            )

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        posting = p.get("posting") or {}
        event = p.get("event") or "job_posted"
        verb = "posted" if event == "job_posted" else "removed"
        return [
            Item(
                kind=event,
                external_id=record.external_id,
                title=f"{p.get('label')}: {posting.get('title')} ({verb})",
                url=posting.get("url"),
                text=" | ".join(str(v) for v in (posting.get("department"), posting.get("team"), posting.get("location")) if v)
                or None,
                published_at=(parse_datetime(posting.get("posted_at")) if event == "job_posted" else None)
                or parse_datetime(p.get("detected_at")),
                meta={
                    "provider": p.get("provider"),
                    "board": p.get("board"),
                    "label": p.get("label"),
                    "job_id": posting.get("id"),
                    "job_title": posting.get("title"),
                    "department": posting.get("department"),
                    "team": posting.get("team"),
                    "location": posting.get("location"),
                    "employment_type": posting.get("employment_type"),
                    "open_roles": p.get("open_roles"),
                    "previous_open_roles": p.get("previous_open_roles"),
                    "baseline": bool(p.get("baseline")),
                    "detected_at": p.get("detected_at"),
                    "date_basis": posting.get("date_basis", "publication_date"),
                    "historical_current_board": bool(p.get("historical_current_board")),
                },
            )
        ]
