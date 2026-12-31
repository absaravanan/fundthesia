"""T2c dates and tickers.

* Dates in a claim must be ≤ ``as_of``; a claimed event date must not precede its cited source's publish
  order the wrong way round ("cause before move": a price move cited as caused by a later item fails).
* Tickers named in a claim must sit on an exposure path (or be a held name): the model cannot invent a link.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime, timezone

_MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATE = re.compile(
    r"(?<!\w)(?:(?P<iso>\d{4}-\d{2}-\d{2}(?:(?:T| )\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
    r"(?:Z|[+\-]\d{2}:?\d{2})?|T[^\s,;!?)]*)?)(?![\w:+\-])|"
    rf"(?P<dayfirst>\d{{1,2}}\s+{_MONTH}\.?\s+\d{{4}})|"
    rf"(?P<monthfirst>{_MONTH}\.?\s+\d{{1,2}},?\s+\d{{4}})|"
    r"(?P<numeric>\d{1,2}(?P<separator>[/.])\d{1,2}(?P=separator)\d{4}))(?!\w)", re.IGNORECASE)
_MONTHS = {name: index for index, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
TICKER = re.compile(r"(?<![A-Za-z0-9$])\$?([A-Z]{2,5}(?:\.[A-Z]{1,2})?|\d{3,6}\.(?:KS|HK|T|SS|SZ))(?![A-Za-z])")
NOT_TICKERS = {"AI", "CEO", "CFO", "CTO", "API", "GPU", "TPU", "LLM", "USD", "EUR", "ARR", "IPO", "SEC", "US", "UK",
               "EU", "AGI", "SDK", "HBM", "RPO", "SPV", "QOQ", "YOY", "MW", "GW", "PDF", "FAQ", "R&D", "OK", "AWS",
               "GCP", "DPU", "CPU", "RL", "RLHF", "NAND", "DRAM", "SSD", "IT", "TV", "PM", "PMS", "OSS", "MCP", "IR",
               # licences and common AI / research acronyms
               "MIT", "BSD", "GPL", "LGPL", "AGPL", "CC", "HF", "ML", "NLP", "RAG", "MOE", "SOTA", "LLMS", "VLM",
               "ASIC", "FPGA", "KV", "TTS", "ASR", "OCR", "TW", "EV", "ESG", "FT", "WSJ", "CNBC", "NYT", "UAE"}


def _instant(value):
    return value if isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None else None


def _parse_match(match):
    try:
        iso = match.group("iso")
        if iso:
            if len(iso) == 10:
                return datetime.combine(date.fromisoformat(iso), datetime.min.time(), tzinfo=timezone.utc)
            fraction = re.search(r"\.(\d+)", iso)
            if fraction is not None and len(fraction.group(1)) > 6:
                return None  # never round a later instant backward into cutoff eligibility
            # No permissive prefix/date fallback; an unzoned timestamp is unclassified.
            return _instant(datetime.fromisoformat(iso.replace("Z", "+00:00").replace("z", "+00:00")))
        if match.group("numeric"):
            first, second, year = (int(value) for value in re.split(r"[/.]", match.group("numeric")))
            if first == second:
                day, month = first, second
            elif first > 12 >= second:
                day, month = first, second
            elif second > 12 >= first:
                day, month = second, first
            else:
                return None  # neither locale nor a day/month preference is inferred
        else:
            fields = (match.group("dayfirst") or match.group("monthfirst")).replace(".", "").replace(",", "").split()
            day, month, year = ((int(fields[0]), _MONTHS[fields[1][:3].lower()], int(fields[2]))
                                if match.group("dayfirst") else (int(fields[1]), _MONTHS[fields[0][:3].lower()], int(fields[2])))
        return datetime(year, month, day, tzinfo=timezone.utc)
    except (ValueError, KeyError, OverflowError):
        return None


def dates_in(text: str) -> list[datetime]:
    return [value for match in DATE.finditer(text or "") if (value := _parse_match(match)) is not None]


def invalid_dates(text: str) -> list[str]:
    """Malformed or locale/timezone-ambiguous recognized date tokens cannot pass silently."""
    return [match.group(0) for match in DATE.finditer(text or "") if _parse_match(match) is None]


def future_dates(text: str, as_of: datetime) -> list[datetime]:
    if _instant(as_of) is None:
        raise ValueError("date verification requires an explicit aware cutoff")
    return [value for value in dates_in(text) if value > as_of]


def cause_before_move(cause_available_at: datetime | None, move_at: datetime | None) -> bool:
    """Missing/ambiguous instants cannot establish that a public cause preceded a move."""
    cause, move = _instant(cause_available_at), _instant(move_at)
    return cause is not None and move is not None and cause <= move


def tickers_in(text: str) -> list[str]:
    return [t for t in dict.fromkeys(m.group(1) for m in TICKER.finditer(text or "")) if t not in NOT_TICKERS]


def off_map_tickers(text: str, allowed: Iterable[str], explicit: Iterable[str] = ()) -> list[str]:
    allowed_u = {a.upper() for a in allowed}
    named = set(tickers_in(text)) | {t.upper() for t in explicit}
    return sorted(t for t in named if t.upper() not in allowed_u)
