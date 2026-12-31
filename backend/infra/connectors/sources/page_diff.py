"""Watch pages and JSON endpoints for changes (pricing pages, changelogs, model lists).

* text mode: extracts the main text, diffs it against the previous snapshot
  and emits one ``page_change`` record with a unified diff. PDFs (e.g. a
  system card that is re-issued at the same URL) are detected and extracted
  with pdfminer.
* csv mode: like json mode, rows keyed by ``csv_id_field`` (e.g. Epoch AI's
  model CSVs).
* json mode: reads a list of entities (``json_items_path``) keyed by
  ``json_id_field`` and emits ``entity_added`` / ``entity_removed`` /
  ``entity_changed`` records.

First run: the snapshot is stored and nothing is emitted (silent baseline),
so a new watch never floods the feed with "everything changed".
"""

from __future__ import annotations

import asyncio
import csv
import difflib
import io
import logging
import re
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
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.pdf import extract_pdf, is_pdf
from infra.connectors.registry import register

logger = logging.getLogger(__name__)

MAX_DIFF_CHARS = 4000


def extract_text(html: str | bytes) -> str:
    """Main text via trafilatura (tables kept); falls back to lxml text_content."""
    text_html = html.decode("utf-8", errors="replace") if isinstance(html, (bytes, bytearray)) else html
    text: str | None = None
    try:
        import trafilatura

        text = trafilatura.extract(text_html, include_comments=False, include_tables=True, deduplicate=False)
    except Exception as exc:
        logger.debug("trafilatura failed: %s", exc)
    if not text:
        try:
            import lxml.html

            doc = lxml.html.fromstring(text_html)
            for bad in doc.xpath("//script|//style|//noscript"):
                bad.drop_tree()
            text = doc.text_content()
        except Exception:
            text = text_html
    lines = [" ".join(line.split()) for line in (text or "").splitlines()]
    return "\n".join(line for line in lines if line)


def text_diff(old: str, new: str) -> tuple[str, int, int]:
    """Unified diff (truncated) plus added / removed line counts."""
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), "before", "after", lineterm="", n=2))
    added = sum(1 for l in lines if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in lines if l.startswith("-") and not l.startswith("---"))
    diff = "\n".join(lines)
    if len(diff) > MAX_DIFF_CHARS:
        diff = diff[:MAX_DIFF_CHARS] + "\n... (diff truncated)"
    return diff, added, removed


SEEN_CAP = 5000
_TRIVIAL = re.compile(r"^[\s\d.,:;/%$€£()+\-–—]*(?:am|pm|utc|gmt|ago|updated|last updated|copyright|©)?[\s\d.,:;/%$€£()+\-–—]*$",
                      re.IGNORECASE)


def apply_ignore(text: str, patterns: list[str]) -> str:
    if not patterns:
        return text
    rx = [re.compile(p, re.IGNORECASE) for p in patterns]
    return "\n".join(ln for ln in text.splitlines() if not any(r.search(ln) for r in rx))


def _lh(line: str) -> str:
    return stable_hash(" ".join(line.split()).lower())[:12]


def line_hashes(text: str) -> list[str]:
    return list(dict.fromkeys(_lh(ln) for ln in text.splitlines() if ln.strip()))


def never_seen_lines(old: str, new: str, seen: set[str]) -> list[str]:
    """Added lines whose normalised hash never appeared before (stops rotating banners re-alerting)."""
    old_set = {_lh(ln) for ln in old.splitlines()}
    return [ln for ln in new.splitlines() if ln.strip() and _lh(ln) not in old_set and _lh(ln) not in seen]


def removed_lines(old: str, new: str) -> list[str]:
    new_set = {_lh(ln) for ln in new.splitlines()}
    return [ln for ln in old.splitlines() if ln.strip() and _lh(ln) not in new_set]


def is_trivial(added: list[str], removed: list[str]) -> bool:
    """Only dates, counters, timestamps or boilerplate changed → shown with a `~` and never alerted."""
    lines = added + removed
    if not lines:
        return True
    return all(_TRIVIAL.match(ln.strip()) or len(ln.strip()) <= 3 for ln in lines)


def resolve_path(data: Any, path: str | None) -> Any:
    """Dot path lookup (``data`` / ``result.items``); empty path returns ``data``."""
    for part in [p for p in (path or "").split(".") if p]:
        if isinstance(data, dict):
            data = data.get(part)
        elif isinstance(data, list) and part.isdigit() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


def _entity_name(entry: Any) -> str | None:
    if isinstance(entry, dict):
        for key in ("name", "title", "display_name", "label", "Model", "Name", "System", "id"):
            if entry.get(key):
                return str(entry[key])
    return None


def parse_csv_rows(body: bytes | str, id_field: str, columns: list[str]) -> dict[str, dict[str, Any]]:
    """CSV -> ``{row id: row}``; id is one column or several joined with ``+``.

    Rows without an id fall back to a hash of the row. Empty cells are dropped
    so a column that gains a value reads as a change, not as noise.
    """
    text = body.decode("utf-8-sig", errors="replace") if isinstance(body, (bytes, bytearray)) else body
    reader = csv.DictReader(io.StringIO(text))
    id_cols = [c.strip() for c in id_field.split("+") if c.strip()]
    if id_cols and reader.fieldnames and any(c not in reader.fieldnames for c in id_cols):
        raise ValueError(f"CSV id column(s) {id_cols} not in header {reader.fieldnames[:20]}")
    keep = set(columns or [])
    rows: dict[str, dict[str, Any]] = {}
    for row in reader:
        clean = {k: v for k, v in row.items() if k and v not in (None, "") and (not keep or k in keep or k in id_cols)}
        key = " | ".join(str(row.get(c) or "").strip() for c in id_cols) if id_cols else ""
        rows[key or stable_hash(clean)[:16]] = clean
    return rows


@register
class PageDiffConnector(SourceConnector):
    spec = ConnectorSpec(
        type="page_diff",
        name="Page / JSON diff watcher",
        category=Category.WEB,
        description=(
            "Watches pricing pages, changelogs and JSON endpoints (e.g. OpenRouter /models) "
            "and emits a record whenever the content changes."
        ),
        config_schema={
            "type": "object",
            "properties": {
                "pages": {
                    "type": "array",
                    "title": "Pages",
                    "description": "Pages or JSON endpoints to watch.",
                    "items": {
                        "type": "object",
                        "required": ["url"],
                        "properties": {
                            "url": {"type": "string", "format": "uri", "title": "URL"},
                            "mode": {
                                "type": "string",
                                "title": "Mode",
                                "enum": ["text", "json", "csv"],
                                "default": "text",
                                "description": (
                                    "text: diff the main page text (HTML or PDF). json: diff a list of entities. "
                                    "csv: diff rows keyed by an id column."
                                ),
                            },
                            "json_items_path": {
                                "type": "string",
                                "title": "JSON items path",
                                "description": "Dot path to the list of entities, e.g. data. Empty = the root is the list.",
                                "default": "",
                            },
                            "json_id_field": {
                                "type": "string",
                                "title": "JSON id field",
                                "description": "Field that identifies an entity, e.g. id.",
                                "default": "id",
                            },
                            "csv_id_field": {
                                "type": "string",
                                "title": "CSV id column",
                                "description": "Column (or columns joined with +) that identifies a row, e.g. Model.",
                                "default": "",
                            },
                            "csv_columns": {
                                "type": "array",
                                "items": {"type": "string"},
                                "title": "CSV columns to keep",
                                "description": "Only these columns are stored and diffed. Empty keeps all.",
                                "default": [],
                            },
                            "label": {"type": "string", "title": "Label", "description": "Display name, e.g. OpenRouter models."},
                        },
                    },
                },
                "urls": {
                    "type": "array",
                    "items": {"type": "string", "format": "uri"},
                    "title": "Simple URLs (text mode)",
                    "description": "Shortcut: one URL per line, watched in text mode.",
                    "default": [],
                },
            },
        },
        streams=(
            StreamSpec(
                name="changes",
                description="Detected page and entity changes",
                sync_mode="snapshot_diff",
                item_kind="page_change",
            ),
        ),
        cursor="snapshot",
        default_cron="0 */6 * * *",
        rate_limit=RateLimit(1, 1, "A", "Polite default; ETag/Last-Modified avoid refetching unchanged pages"),
        status="stable",
        supports_backfill=False,
        icon="diff",
    )

    def __init__(self, config, secrets, ctx):
        super().__init__(config, secrets, ctx)
        if getattr(ctx.http, 'respect_robots', None) is not None:
            ctx.http.respect_robots = True

    def _pages(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in self.config.get("pages") or []:
            if isinstance(page, str):
                page = {"url": page}
            if not isinstance(page, dict) or not page.get("url") or page["url"] in seen:
                continue
            seen.add(page["url"])
            out.append(
                {
                    "url": page["url"],
                    "mode": page.get("mode") or "text",
                    "json_items_path": page.get("json_items_path") or "",
                    "json_id_field": page.get("json_id_field") or "id",
                    "csv_id_field": page.get("csv_id_field") or "",
                    "csv_columns": list(page.get("csv_columns") or []),
                    "label": page.get("label") or page["url"],
                    "ignore": list(page.get("ignore") or []),
                    "trigger": list(page.get("trigger") or []),
                }
            )
        for url in as_list(self.config.get("urls")):
            if url not in seen:
                seen.add(url)
                out.append({"url": url, "mode": "text", "json_items_path": "", "json_id_field": "id", "label": url,
                            "ignore": [], "trigger": []})
        return out

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        pages_state: dict[str, Any] = dict(cursor.get("pages") or {})
        for page in self._pages():
            url = page["url"]
            state = dict(pages_state.get(url) or {})
            res = await self.ctx.http.get(url, etag=state.get("etag"), last_modified=state.get("last_modified"))
            if res.not_modified:
                continue
            previous = await self.ctx.snapshots.get(stream, url)
            if page["mode"] == "json":
                records, content = self._diff_json(stream, page, res.json(), previous)
            elif page["mode"] == "csv":
                rows = parse_csv_rows(res.content, page["csv_id_field"], page["csv_columns"])
                records, content = self._diff_entities(stream, page, rows, previous)
            else:
                if is_pdf(res.content, res.headers.get("content-type"), res.url or url):
                    text = (await asyncio.to_thread(extract_pdf, res.content))["text"] or ""
                else:
                    text = extract_text(res.content)
                records, content = self._diff_text(stream, page, text, previous)
            pages_state[url] = {
                "etag": res.etag,
                "last_modified": res.last_modified,
                "hash": stable_hash(content),
                "checked_at": self.ctx.now.isoformat(),
            }
            yield ChangeBatch(
                records=records,
                cursor={"pages": dict(pages_state)},
                snapshots=[Snapshot(key=url, content=content, stream=stream)],
            )

    # -- text ------------------------------------------------------------------
    def _diff_text(
        self, stream: str, page: dict[str, Any], text: str, previous: Any
    ) -> tuple[list[RawRecord], dict[str, Any]]:
        """Checksum short-circuit → ignore rules → never-seen lines → trigger rules → trivial (`~`) flag."""
        text = apply_ignore(text, page.get("ignore") or [])
        h = stable_hash(text)
        prev_seen = list(previous.get("seen") or []) if isinstance(previous, dict) else []
        content = {"mode": "text", "text": text, "hash": h}
        if not isinstance(previous, dict) or "text" not in previous:
            content["seen"] = line_hashes(text)[:SEEN_CAP]
            return [], content
        if previous.get("hash") == h:  # checksum short-circuit
            content["seen"] = prev_seen
            return [], content
        diff, added, removed = text_diff(previous["text"], text)
        new_lines = never_seen_lines(previous["text"], text, set(prev_seen))
        content["seen"] = (prev_seen + line_hashes(text))[-SEEN_CAP:]
        if not diff:
            return [], content
        triggers = page.get("trigger") or []
        changed = new_lines + removed_lines(previous["text"], text)
        if triggers and not any(re.search(t, ln, re.IGNORECASE) for t in triggers for ln in changed):
            return [], content
        url = page["url"]
        record = RawRecord(
            stream=stream,
            external_id=f"{url}:{content['hash'][:16]}",
            payload={
                "change": "page_change",
                "url": url,
                "label": page["label"],
                "diff": diff,
                "added_lines": added,
                "removed_lines": removed,
                "never_seen": new_lines[:50],
                "trivial": is_trivial(new_lines, removed_lines(previous["text"], text)),
                "hash": content["hash"],
                "previous_hash": previous.get("hash"),
                "detected_at": self.ctx.now.isoformat(),
            },
        )
        return [record], content

    # -- json ------------------------------------------------------------------
    def _diff_json(
        self, stream: str, page: dict[str, Any], data: Any, previous: Any
    ) -> tuple[list[RawRecord], dict[str, Any]]:
        id_field = page["json_id_field"]
        entries = resolve_path(data, page["json_items_path"])
        if not isinstance(entries, list):
            raise ValueError(f"{page['url']}: '{page['json_items_path']}' is not a list")
        current: dict[str, Any] = {}
        for entry in entries:
            if isinstance(entry, dict) and entry.get(id_field) is not None:
                current[str(entry[id_field])] = entry
            else:
                current[stable_hash(entry)[:16]] = entry
        return self._diff_entities(stream, page, current, previous, mode="json")

    def _diff_entities(
        self, stream: str, page: dict[str, Any], current: dict[str, Any], previous: Any, *, mode: str = "csv"
    ) -> tuple[list[RawRecord], dict[str, Any]]:
        content = {"mode": mode, "items": current}
        if not isinstance(previous, dict) or "items" not in previous:
            return [], content
        old: dict[str, Any] = previous["items"] or {}
        url = page["url"]
        now = self.ctx.now
        base = {"url": url, "label": page["label"], "detected_at": now.isoformat()}
        records: list[RawRecord] = []
        for key in [k for k in current if k not in old]:
            entry = current[key]
            records.append(
                RawRecord(
                    stream=stream,
                    external_id=f"{url}:{key}:added:{stable_hash(entry)[:12]}",
                    payload={**base, "change": "entity_added", "entity_id": key, "name": _entity_name(entry), "entity": entry},
                )
            )
        for key in [k for k in old if k not in current]:
            entry = old[key]
            records.append(
                RawRecord(
                    stream=stream,
                    external_id=f"{url}:{key}:removed:{now.date().isoformat()}",
                    payload={**base, "change": "entity_removed", "entity_id": key, "name": _entity_name(entry), "entity": entry},
                )
            )
        for key in [k for k in current if k in old]:
            new_e, old_e = current[key], old[key]
            if stable_hash(new_e) == stable_hash(old_e):
                continue
            if isinstance(new_e, dict) and isinstance(old_e, dict):
                fields = sorted(
                    f for f in set(new_e) | set(old_e) if stable_hash(new_e.get(f)) != stable_hash(old_e.get(f))
                )
                changes = {f: {"before": old_e.get(f), "after": new_e.get(f)} for f in fields}
            else:
                fields, changes = [], {"value": {"before": old_e, "after": new_e}}
            records.append(
                RawRecord(
                    stream=stream,
                    external_id=f"{url}:{key}:changed:{stable_hash(new_e)[:12]}",
                    payload={
                        **base,
                        "change": "entity_changed",
                        "entity_id": key,
                        "name": _entity_name(new_e),
                        "changed_fields": fields,
                        "changes": changes,
                        "entity": new_e,
                    },
                )
            )
        return records, content

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        change = p.get("change") or "page_change"
        meta: dict[str, Any] = {"page_url": p.get("url"), "label": p.get("label"), "change": change}
        if change == "page_change":
            prefix = "~ " if p.get("trivial") else ""
            title = f"{prefix}{p.get('label')} changed (+{p.get('added_lines', 0)} / -{p.get('removed_lines', 0)} lines)"
            text = p.get("diff")
            meta.update(added_lines=p.get("added_lines"), removed_lines=p.get("removed_lines"), hash=p.get("hash"),
                        trivial=bool(p.get("trivial")), never_seen=p.get("never_seen") or [],
                        added=p.get("never_seen") or [])
        else:
            verb = {"entity_added": "added", "entity_removed": "removed", "entity_changed": "changed"}[change]
            name = p.get("name") or p.get("entity_id")
            title = f"{p.get('label')}: {name} {verb}"
            if change == "entity_changed":
                title += f" ({', '.join(p.get('changed_fields') or [])})"
                text = "\n".join(
                    f"{f}: {v['before']!r} -> {v['after']!r}"[:500] for f, v in (p.get("changes") or {}).items()
                )
            else:
                entity = p.get("entity")
                text = (entity.get("description") if isinstance(entity, dict) else None) or None
            meta.update(entity_id=p.get("entity_id"), changed_fields=p.get("changed_fields") or [])
        return [
            Item(
                kind=change,
                external_id=record.external_id,
                title=title,
                url=p.get("url"),
                text=text,
                published_at=parse_datetime(p.get("detected_at")),
                meta=meta,
            )
        ]
