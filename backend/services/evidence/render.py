"""Footnote renderer: writers cite ``[ev-xxxxxxxx]``; code turns citations into numbered, dated footnotes
(BIT's house format: every claim carries a dated source). Unknown IDs are stripped (T1)."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from services.evidence.store import get_many

CITE = re.compile(r"\[(ev-(?:[0-9a-f]{64}|[0-9a-f]{8})(?![0-9a-f]))\]")


def cited_ids(text: str) -> list[str]:
    return list(dict.fromkeys(CITE.findall(text or "")))


def _summary(value: dict[str, Any]) -> str:
    """Readable label for a structured (code-computed) evidence value: its title, or its scalar fields."""
    for key in ("title", "name", "claim", "summary"):
        if isinstance(value.get(key), str) and value[key].strip():
            return value[key].strip()[:140]
    parts = [f"{k}={v}" for k, v in value.items()
             if isinstance(v, (str, int, float)) and not isinstance(v, bool) and k not in ("as_of",)]
    return ", ".join(parts)[:140] or "computed record"


def render_footnotes(db: Session, text: str, *, lang: str = "en") -> dict[str, Any]:
    ids = cited_ids(text)
    evs = get_many(db, ids)
    numbers: dict[str, int] = {}
    notes: list[str] = []
    stripped: list[str] = []

    def sub(m: re.Match) -> str:
        eid = m.group(1)
        ev = evs.get(eid)
        if ev is None:
            stripped.append(eid)
            return ""
        if eid not in numbers:
            numbers[eid] = len(numbers) + 1
            date = (ev.published_at or ev.available_at)
            ds = date.strftime("%d.%m.%Y" if lang == "de" else "%Y-%m-%d") if date else "n.d."
            label = ev.url or ev.producer
            val = ev.value if isinstance(ev.value, str) else ev.value.get("text") if isinstance(ev.value, dict) else ev.value
            if val is None and isinstance(ev.value, dict):
                val = _summary(ev.value)
            snippet = str(val)[:140] if ev.kind == "quote" else f"{val} {ev.unit or ''}".strip()
            notes.append(f"[{numbers[eid]}] {snippet} — {label} ({ds}) {{{eid}}}")
        return f"[{numbers[eid]}]"

    from services.verify.citations import strip_unknown

    cleaned, invalid = strip_unknown(text, evs)
    stripped.extend(invalid)
    body = CITE.sub(sub, cleaned)
    return {"text": body.rstrip() + ("\n\n" + "\n".join(notes) if notes else ""), "footnotes": notes,
            "stripped": stripped, "cited": list(numbers)}
