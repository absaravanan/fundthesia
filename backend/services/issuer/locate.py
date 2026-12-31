"""Deterministic passage locator: cut a long filing down to the windows that can carry funding, dilution, delay and
contract facts, before any model reads it.

Why code, not a model: a 10-K is ~800k characters. Sending it whole costs ~200k tokens per filing; the facts we need
sit in a few dozen passages that share a stable vocabulary (SEC disclosure language). Keyword windows keep recall high
for that vocabulary and cut the text by 90%+. The lexicon is issuer-agnostic; nothing here names a company.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LEXICON: dict[str, tuple[str, ...]] = {
    "funding": (
        "convertible", "senior notes", "senior secured", "notes due", "indenture", "credit facility", "term loan",
        "loan facility", "delayed draw", "financing", "prepayment", "capital expenditure", "capex", "liquidity",
        "cash and cash equivalents", "going concern", "contractual obligations", "purchase obligations",
        "commitments", "lease", "net proceeds", "offering", "borrow", "drawn", "undrawn", "interest rate",
        "maturity", "covenant", "collateral", "raise", "fund our", "sufficient to"),
    "dilution": (
        "at-the-market", "at the market", "sales agreement", "equity distribution", "shares outstanding",
        "ordinary shares", "common stock outstanding", "conversion rate", "conversion price", "capped call",
        "dilution", "dilutive", "share-based", "restricted stock unit", "restricted share unit", "rsu", "options",
        "warrant", "registered direct", "shelf registration", "prospectus supplement", "repurchase", "buyback",
        "aggregate offering price", "exchangeable"),
    "delay": (
        "expected to be", "expected completion", "target", "timeline", "energiz", "energis", "commission",
        "construction", "completion", "delay", "behind schedule", "on track", "phase", "megawatt", " mw",
        "delivery", "deploy", "ramp", "first half", "second half", "calendar year", "by the end of", "anticipate",
        "interconnect", "power capacity", "gpus", "installed", "milestone", "schedule"),
    "contract": (
        "contract", "customer", "counterparty", "multi-year", "annualized", "annual recurring", "arr",
        "total contract value", "term of", "take-or-pay", "offtake", "agreement with", "concentration"),
}
_NUMBER = re.compile(r"(\$\s?\d|\d[\d,]*(\.\d+)?\s?(million|billion|thousand|mw|%|gw))", re.I)


@dataclass(frozen=True)
class Window:
    start: int
    end: int
    score: float
    topics: tuple[str, ...]


def _hits(text_lower: str) -> list[tuple[int, str, str]]:
    out = []
    for topic, terms in LEXICON.items():
        for term in terms:
            for m in re.finditer(re.escape(term), text_lower):
                out.append((m.start(), topic, term))
    return sorted(out)


def windows(text: str, *, radius: int = 900, budget_chars: int = 30_000) -> list[Window]:
    """Highest-value windows (merged, in document order) whose total length fits ``budget_chars``.

    Score = distinct terms in the window + 2 per distinct topic + 1 if it contains amounts. Short documents are
    returned whole (one window) because selection would only lose context."""
    if len(text) <= budget_chars:
        return [Window(0, len(text), 0.0, tuple(LEXICON))]
    lower = text.lower()
    raw: list[Window] = []
    hits = _hits(lower)
    for pos, _topic, _term in hits:
        s, e = max(0, pos - radius), min(len(text), pos + radius)
        raw.append(Window(s, e, 0.0, ()))
    # merge overlaps
    merged: list[list[int]] = []
    for w in sorted(raw, key=lambda w: w.start):
        if merged and w.start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], w.end)
        else:
            merged.append([w.start, w.end])
    scored: list[Window] = []
    for s, e in merged:
        # split very long merged regions so one dense section cannot eat the whole budget
        for cs in range(s, e, radius * 4):
            ce = min(e, cs + radius * 4)
            chunk = lower[cs:ce]
            inside = [(t, term) for p, t, term in hits if cs <= p < ce]
            terms = {term for _, term in inside}
            topics = tuple(sorted({t for t, _ in inside}))
            score = len(terms) + 2 * len(topics) + (1 if _NUMBER.search(chunk) else 0)
            scored.append(Window(cs, ce, float(score), topics))
    chosen, used = [], 0
    for w in sorted(scored, key=lambda w: (-w.score, w.start)):
        if used + (w.end - w.start) > budget_chars:
            continue
        chosen.append(w)
        used += w.end - w.start
    return sorted(chosen, key=lambda w: w.start)


def chunks(text: str, ws: list[Window], *, max_chars: int = 14_000) -> list[tuple[int, str]]:
    """Group windows into model-sized chunks; each chunk keeps ``[offset N]`` markers so quotes stay traceable."""
    out: list[tuple[int, str]] = []
    buf, first = "", None
    for w in ws:
        piece = f"\n[offset {w.start}]\n" + text[w.start:w.end]
        if buf and len(buf) + len(piece) > max_chars:
            out.append((first or 0, buf))
            buf, first = "", None
        first = w.start if first is None else first
        buf += piece
    if buf:
        out.append((first or 0, buf))
    return out
