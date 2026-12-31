"""YouTube channels via the public channel RSS (Atom) feed, optional transcripts.

The feed needs no API key and lists a channel's latest ~15 videos. Transcripts
come from the optional ``youtube_transcript_api`` package when it is installed
and ``fetch_transcripts`` is on; otherwise items carry
``meta.transcript = "unavailable"`` (or ``"off"`` when not requested).
"""

from __future__ import annotations

import asyncio
import logging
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
)
from infra.connectors.registry import register

logger = logging.getLogger(__name__)

FEED = "https://www.youtube.com/feeds/videos.xml"
SEEN_LIMIT = 200
TRANSCRIPT_MAX_CHARS = 50_000


def fetch_transcript(video_id: str) -> str | None:
    """Blocking transcript fetch; ``None`` when the package or transcript is missing."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        if hasattr(YouTubeTranscriptApi, "get_transcript"):  # < 1.0
            parts = [s.get("text", "") for s in YouTubeTranscriptApi.get_transcript(video_id)]
        else:  # >= 1.0: instance API returning snippets
            parts = [getattr(s, "text", "") for s in YouTubeTranscriptApi().fetch(video_id)]
    except Exception as exc:  # disabled transcripts, no captions, blocked IP...
        logger.info("No transcript for %s: %s", video_id, exc)
        return None
    text = " ".join(p.strip() for p in parts if p and p.strip())
    return text[:TRANSCRIPT_MAX_CHARS] or None


@register
class YouTubeConnector(SourceConnector):
    spec = ConnectorSpec(
        type="youtube",
        name="YouTube channels",
        category=Category.SOURCE,
        description="New videos from YouTube channels via channel RSS (no API key). Optional transcripts.",
        config_schema={
            "type": "object",
            "required": ["channel_ids"],
            "properties": {
                "channel_ids": {
                    "type": "array",
                    "items": {"type": "string", "pattern": "^UC[0-9A-Za-z_-]{22}$"},
                    "title": "Channel IDs",
                    "description": "Channel ids starting with UC (from the channel page source or About > Share).",
                    "default": [],
                },
                "fetch_transcripts": {
                    "type": "boolean",
                    "title": "Fetch transcripts",
                    "description": (
                        "Attach auto/manual captions as item text (up to 50k chars). Needs the optional "
                        "youtube_transcript_api package; skipped silently when it is missing."
                    ),
                    "default": False,
                },
            },
        },
        streams=(StreamSpec(name="videos", description="Channel uploads", cursor_field="published", item_kind="video"),),
        cursor="etag",
        default_cron="0 */6 * * *",
        rate_limit=RateLimit(1, 1, "A", "No published limit for channel feeds; polite default"),
        cost="free",
        docs_url="https://www.youtube.com/feeds/videos.xml?channel_id=UC_x5XG1OV2P6uZZ5FSM9Ttw",
        status="stretch",
        supports_backfill=False,
        icon="video",
    )

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        channels_state: dict[str, Any] = dict(cursor.get("channels") or {})
        want_transcripts = bool(self.config.get("fetch_transcripts"))
        for channel_id in as_list(self.config.get("channel_ids")):
            state = dict(channels_state.get(channel_id) or {})
            res = await self.ctx.http.get(FEED, params={"channel_id": channel_id}, etag=state.get("etag"))
            if res.not_modified:
                continue
            parsed = feedparser.parse(res.content)
            cov = WindowCoverage(since)
            cov.observe(channel_id, (parse_datetime(e.get("published")) for e in parsed.entries), more=bool(parsed.entries))
            seen = list(state.get("seen") or [])
            seen_set = set(seen)
            records: list[RawRecord] = []
            for entry in parsed.entries:
                video_id = entry.get("yt_videoid") or str(entry.get("id", "")).rsplit(":", 1)[-1]
                if not video_id or video_id in seen_set:
                    continue
                published = parse_datetime(entry.get("published"))
                if not cov.in_window(published) or (self.ctx.window_end and published and published >= self.ctx.window_end):
                    continue
                transcript = None
                transcript_status = "off"
                if want_transcripts:
                    transcript = await asyncio.to_thread(fetch_transcript, video_id)
                    transcript_status = "ok" if transcript else "unavailable"
                thumbs = entry.get("media_thumbnail") or []
                stats = entry.get("media_statistics") or {}
                rating = entry.get("media_starrating") or {}
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=video_id,
                        payload={
                            "video_id": video_id,
                            "channel_id": entry.get("yt_channelid") or channel_id,
                            "channel_title": parsed.feed.get("title"),
                            "title": entry.get("title"),
                            "link": entry.get("link") or f"https://www.youtube.com/watch?v={video_id}",
                            "author": entry.get("author"),
                            "published": entry.get("published"),
                            "updated": entry.get("updated"),
                            "description": entry.get("summary"),
                            "thumbnail": thumbs[0].get("url") if thumbs else None,
                            "views": stats.get("views"),
                            "rating_count": rating.get("count"),
                            "transcript": transcript,
                            "transcript_status": transcript_status,
                        },
                    )
                )
                seen_set.add(video_id)
                seen.insert(0, video_id)
            channels_state[channel_id] = {"etag": res.etag, "seen": seen[:SEEN_LIMIT]}
            yield ChangeBatch(records=records, cursor={"channels": channels_state}, stats={**cov.stats(),
                "coverage_limit": "Public channel RSS exposes recent uploads only; no complete historical archive is claimed"})

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        views = p.get("views")
        return [
            Item(
                kind="video",
                external_id=record.external_id,
                title=p.get("title"),
                url=p.get("link"),
                text=p.get("transcript") or p.get("description"),
                authors=[p["author"]] if p.get("author") else [],
                published_at=parse_datetime(p.get("published")),
                meta={
                    "channel_id": p.get("channel_id"),
                    "channel_title": p.get("channel_title"),
                    "description": p.get("description"),
                    "thumbnail": p.get("thumbnail"),
                    "views": int(views) if str(views or "").isdigit() else None,
                    "transcript": p.get("transcript_status") or "off",
                },
            )
        ]
