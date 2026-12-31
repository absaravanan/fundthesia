"""T1: every claim cites ≥ 1 ``ev-`` ID from the evidence pack; unknown IDs are stripped; an empty pack is
refused without an LLM call (paper-qa RC11, RC34)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

EV = re.compile(r"ev-(?:[0-9a-f]{64}|[0-9a-f]{8})(?![0-9a-f])")


@dataclass
class CitationResult:
    ok: bool
    claims: list[dict[str, Any]] = field(default_factory=list)  # [{text, ev, status, reason}]
    stripped: list[str] = field(default_factory=list)
    refused: bool = False
    reason: str = ""


def refuse_if_empty(pack_ids: Iterable[str]) -> CitationResult | None:
    if not list(pack_ids):
        return CitationResult(ok=False, refused=True, reason="empty evidence pack: refused without an LLM call")
    return None


def check(claims: list[dict[str, Any]], pack_ids: Iterable[str]) -> CitationResult:
    pack = set(pack_ids)
    empty = refuse_if_empty(pack)
    if empty:
        return empty
    out, stripped = [], []
    for c in claims:
        cited = [e for e in (c.get("ev") or []) if isinstance(e, str)]
        cited += EV.findall(c.get("text", ""))
        known = [e for e in dict.fromkeys(cited) if e in pack]
        stripped += [e for e in cited if e not in pack]
        status = "ok" if known and all(e in pack for e in cited) else "struck"
        reason = None if status == "ok" else "unknown citation" if known else "no verified citation"
        out.append({**c, "ev": known, "status": status, "reason": reason})
    ok = any(c["status"] == "ok" for c in out)
    return CitationResult(ok=ok, claims=out, stripped=sorted(set(stripped)),
                          reason="" if ok else "no claim has a verified citation")


_BRACKETED = re.compile(r"\[?(ev-(?:[0-9a-f]{64}|[0-9a-f]{8})(?![0-9a-f]))\]?")


def _strip_json(value: Any, pack: set[str], removed: list[str]) -> Any:
    """Drop unknown ids from a JSON answer: a list item that is only an id goes, an id inside text is removed."""
    if isinstance(value, dict):
        return {k: _strip_json(v, pack, removed) for k, v in value.items()}
    if isinstance(value, list):
        out = []
        for v in value:
            m = _BRACKETED.fullmatch(v.strip()) if isinstance(v, str) else None
            if m and m.group(1) not in pack:
                removed.append(m.group(1))
                continue
            out.append(_strip_json(v, pack, removed))
        return out
    if isinstance(value, str):
        unknown = [m.group(1) for m in _BRACKETED.finditer(value) if m.group(1) not in pack]
        removed.extend(unknown)
        for u in unknown:
            value = re.sub(rf"\[?{u}\]?", "", value)
        return value
    return value


def _json_span(text: str) -> tuple[int, int, Any] | None:
    """The JSON object or array an answer ends with (after optional prose or a code fence): (start, end, value)."""
    body = text or ""
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = body.find(opener), body.rfind(closer)
        while 0 <= start < end:
            try:
                return start, end + 1, json.loads(body[start:end + 1])
            except ValueError:
                start = body.find(opener, start + 1)
    return None


def strip_unknown(text: str, pack_ids: Iterable[str]) -> tuple[str, list[str]]:
    """Remove citations (bracketed or bare) whose ID is not in the pack; returns (text, removed ids).

    A JSON answer (an agent's structured reply, re-checked by the calling code) keeps its structure: only the unknown
    ids are removed. Prose loses the whole sentence that cites an unknown id."""
    pack = set(pack_ids)
    removed: list[str] = []
    span = _json_span(text)
    if span is not None and isinstance(span[2], (dict, list)):
        start, end, parsed = span
        cleaned = _strip_json(parsed, pack, removed)
        prose, removed_prose = strip_unknown(text[:start], pack) if start else ("", [])
        if not removed and not removed_prose:
            return text, []
        return prose + json.dumps(cleaned, ensure_ascii=False) + text[end:], sorted(set(removed) | set(removed_prose))

    # A citation is part of its claim: dropping only the ID would leave unsupported prose.
    # Treat a line/sentence as the smallest safe unit; unknown references discard that whole unit.
    chunks = re.split(r"(?<=[.!?])(?=\s)|(?<=\n)", text or "")
    kept = []
    for chunk in chunks:
        unknown = [m.group(1) for m in _BRACKETED.finditer(chunk) if m.group(1) not in pack]
        if unknown:
            removed.extend(unknown)
        else:
            kept.append(chunk)
    return "".join(kept), sorted(set(removed))
