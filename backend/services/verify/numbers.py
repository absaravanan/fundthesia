"""T2b: number drift (FinRobot ``report_drift`` RC12). Each number in prose is compared with the nearest
quoted or computed value in the evidence pack: ≤ 1 % passes, ≤ 10 % is flagged for review, beyond that the
sentence is redacted as fabricated.

The parser understands comma or apostrophe thousands grouping, bps, %, $ / € with k / m / bn / tn suffixes,
GW / MW, and ``x`` multiples, and keeps
the unit family so 150 bps is 1.5 % (not 1.5e11, the bug in Anthropic's ``extract_numbers.py``).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9,
         "t": 1e12, "tn": 1e12, "trillion": 1e12}
NUM = re.compile(
    # The sign must touch the number (or currency): "- 9984.T" is a list bullet, not minus 9984. A trailing
    # exchange suffix (".T", ".HK") marks a ticker, not an amount.
    r"(?<![A-Za-z0-9_.'’])(?<![A-Za-z]-)(?P<sign>[+\-−])?(?P<cur>[$€£])?\s?(?P<postsign>[+\-−])?"
    r"(?P<num>(?:\d{1,3}(?:[,'’]\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?P<exp>[eE][+\-−]?\d+)?(?!-[A-Za-z])(?!\.[A-Za-z])\s?"
    r"(?P<suf>bps|bp|\\%|%|percent|trillion|billion|million|thousand|tn|bn|mn|k|m|b|t|gw|mw|kw|x)?(?![A-Za-z0-9_]|[.,'’]\d)",
    re.IGNORECASE)
YEARLIKE = re.compile(r"^(19|20)\d{2}$")
_QUARTERS = re.compile(r"\bQ[1-4]\s?\d{4}\b", re.IGNORECASE)


@dataclass(frozen=True)
class Number:
    value: float
    family: str  # pct | money | power | multiple | count
    text: str

    currency: str | None = None

    def comparable(self, other: Number) -> bool:
        return (_amount(self.value) is not None and _amount(other.value) is not None
                and (self.value < 0) == (other.value < 0)
                # A bare ratio in a structured record ("ratio": 5.88) supports "5.88x", as it already does "5.88×".
                and (self.family == other.family or {self.family, other.family} == {"multiple", "count"})
                and (self.family != "money" or self.currency == other.currency))


def parse(text: str) -> list[Number]:
    """Numbers with unit families. Dates are removed first (they are T2c's job, not amounts)."""
    out = []
    from services.verify.dates import DATE
    for m in NUM.finditer(_QUARTERS.sub(" ", DATE.sub(" ", text or ""))):
        raw, suf, cur = m.group("num"), (m.group("suf") or "").lower(), m.group("cur")
        # Interpret only the exact LaTeX percent suffix. Match the original bytes
        # directly so quote text and match offsets are never rewritten.
        if suf == r"\%":
            suf = "%"
        sign = m.group("sign") or m.group("postsign")
        v = float(raw.translate(str.maketrans('', '', ",'’")) + (m.group("exp") or "").replace("−", "-"))
        if sign in ("-", "−"):
            v = -v
        if m.group("sign") and m.group("postsign"):
            v = float("nan")  # conflicting sign notation cannot support a numeric assertion
        if not suf and not cur and not sign and not m.group("exp") and YEARLIKE.match(raw):
            continue  # years are dates, checked by T2c
        if cur and suf and suf not in SCALE:
            out.append(Number(float("nan"), "invalid", m.group(0)))
            continue
        if suf in ("bps", "bp"):
            out.append(Number(v / 100.0, "pct", m.group(0)))
        elif suf in ("%", "percent"):
            out.append(Number(v, "pct", m.group(0)))
        elif suf in ("gw", "mw", "kw"):
            out.append(Number(v * {"gw": 1e3, "mw": 1.0, "kw": 1e-3}[suf], "power", m.group(0)))
        elif suf == "x":
            out.append(Number(v, "multiple", m.group(0)))
        elif cur or suf in SCALE:
            out.append(Number(v * SCALE.get(suf, 1.0), "money" if cur else "count", m.group(0), {"$": "USD", "€": "EUR", "£": "GBP"}.get(cur)))
        else:
            out.append(Number(v, "count", m.group(0)))
    return out


def _amount(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        result = float(value)
    except (ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _typed(value):
    amount, unit = _amount(value.get("value")), value.get("unit")
    if amount is None or not isinstance(unit, str):
        return []
    unit = unit.upper()
    currency = value.get("currency")
    if unit in ("USD", "EUR", "GBP"):
        if currency not in (None, unit):
            return []
        return [Number(amount, "money", str(amount), unit)]
    if unit == "MONEY":
        return [Number(amount, "money", str(amount), currency)] if currency in ("USD", "EUR", "GBP") else []
    if currency is not None:
        return []
    known = {"PCT": ("pct", 1), "%": ("pct", 1), "PERCENT": ("pct", 1), "BPS": ("pct", .01), "BP": ("pct", .01),
             "MW": ("power", 1), "GW": ("power", 1000), "KW": ("power", .001),
             "COUNT": ("count", 1), "NUMBER": ("count", 1), "X": ("multiple", 1), "MULTIPLE": ("multiple", 1),
             "FRACTION": ("pct", 100)}
    if unit not in known:
        return []
    family, scale = known[unit]
    converted = amount * scale
    return [Number(converted, family, str(amount))] if math.isfinite(converted) else []


def evidence_numbers(values: Iterable[Any]) -> list[Number]:
    """Typed quantities retain units/currency; unrecognized units never become untyped counts."""
    out, visited = [], 0

    def walk(v, depth):
        nonlocal visited
        visited += 1
        if depth > 20 or visited > 20000:
            raise ValueError("numeric evidence exceeds its traversal bounds")
        if isinstance(v, str):
            out.extend(number for number in parse(v) if _amount(number.value) is not None)
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            amount = _amount(v)
            if amount is not None:
                out.append(Number(amount, "count", str(v)))
        elif isinstance(v, dict):
            if "value" in v and "unit" in v:
                out.extend(_typed(v))
            else:
                for key, amount in v.items():
                    if key in ("book_return", "active_return", "return", "contribution"):
                        finite = _amount(amount)
                        if finite is not None:
                            out.extend(_typed({"value": finite, "unit": "fraction"}))
                    else:
                        walk(amount, depth + 1)
        elif isinstance(v, list):
            for amount in v:
                walk(amount, depth + 1)
    for value in values:
        walk(value, 0)
    return out


@dataclass
class DriftResult:
    number: Number
    nearest: Number | None
    drift: float | None
    verdict: str  # pass | review | redact


def validate_thresholds(ok, review):
    low, high = _amount(ok), _amount(review)
    if low is None or high is None or not 0 <= low <= high < 1:
        raise ValueError("numeric drift thresholds must be finite ordered fractions below one")


def check_text(text: str, pack_values: Iterable[Any], *, ok: float = 0.01, review: float = 0.10) -> list[DriftResult]:
    validate_thresholds(ok, review)
    pool = evidence_numbers(pack_values)
    out = []
    for n in parse(text):
        cands = [p for p in pool if p.comparable(n)]
        if not cands:
            out.append(DriftResult(n, None, None, "redact"))
            continue
        best = min(cands, key=lambda p: abs(p.value - n.value) / max(abs(p.value), 1e-12))
        drift = abs(best.value - n.value) / max(abs(best.value), 1e-12)
        out.append(DriftResult(n, best, round(drift, 4) if math.isfinite(drift) else None, "pass" if drift <= ok else "review" if drift <= review
                               else "redact"))
    return out


def redact_sentences(text: str, results: list[DriftResult]) -> tuple[str, int]:
    bad = [r.number.text for r in results if r.verdict == "redact"]
    if not bad:
        return text, 0
    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept = [s for s in sentences if not any(b in s for b in bad)]
    return " ".join(kept), len(sentences) - len(kept)


def check_binding(claim: dict, evidence: dict) -> bool:
    """Typed numeric assertions must bind subject, metric, period, unit and currency exactly.

    Values may be rounded by <=1%, but a matching amount for another company/period is not evidence.
    """
    fields = ("subject", "metric", "period", "unit", "currency")
    if any(claim.get(field) != evidence.get(field) for field in fields):
        return False
    if any(not isinstance(claim.get(field), str) or not claim[field].strip() for field in ("subject", "metric", "period", "unit")):
        return False
    a, b = _amount(claim.get("value")), _amount(evidence.get("value"))
    if a is None or b is None or (a < 0) != (b < 0):
        return False
    if not _typed(claim) or not _typed(evidence):
        return False
    return abs(a - b) <= max(abs(b) * 0.01, 1e-12)
