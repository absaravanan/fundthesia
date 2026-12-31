"""T2a: quotes must be exact substrings of the stored raw text (after whitespace and typographic-quote
normalisation only — Anthropic's character allow-list would mangle verbatim quotes, RC10)."""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")
_TYPO = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                       " ": " ", "…": "..."})


def normalise(s: str) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFKC", s or "").translate(_TYPO)).strip()


def is_verbatim(quote: str, source_text: str, *, min_len: int = 12) -> bool:
    q = normalise(quote)
    if len(q) < min_len:
        return False
    return q in normalise(source_text)


def locate(quote: str, source_text: str) -> tuple[int, int] | None:
    """Span in the original text, when the quote is an exact (un-normalised) substring."""
    i = (source_text or "").find(quote)
    return (i, i + len(quote)) if i >= 0 else None


def rate(results: list[bool]) -> float:
    return round(sum(results) / len(results), 4) if results else 1.0


def pinned_valid(evidence) -> bool:
    from db.types import sha256

    snapshot = (evidence.meta or {}).get("quote_snapshot")
    if not isinstance(snapshot, dict):
        return False
    text, start, end = snapshot.get("text"), snapshot.get("start"), snapshot.get("end")
    if (not isinstance(text, str) or type(start) is not int or type(end) is not int
            or not 0 <= start < end <= len(text)):
        return False
    return (sha256(text) == snapshot.get("digest") and text[start:end] == normalise(evidence.value))
