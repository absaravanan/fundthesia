"""Deterministic prose checks use only each claim's explicitly cited values."""
from __future__ import annotations

import re
from datetime import datetime

from db.types import canonical_json
from services.verify import dates, numbers
from services.verify import quotes as quote_checks
from services.verify.lint import BULLET

FORMAT = "source-bound-prose-checks/v1"


def _text(value):
    return value if isinstance(value, str) else canonical_json(value)


def check_claims(claims, groups, values, *, as_of):
    cutoff = as_of
    if not isinstance(cutoff, datetime) or cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("prose checks require their original aware cutoff")
    if (not isinstance(claims, list) or not 1 <= len(claims) <= 50 or not isinstance(groups, list)
            or len(groups) != len(claims) or any(not isinstance(claim, str) for claim in claims)
            or sum(map(len, claims)) > 100000 or any(not isinstance(group, list) or not group
            or any(not isinstance(eid, str) or eid not in values for eid in group) for group in groups)):
        raise ValueError("complete claim/source inventory exceeds its typed bounds")
    failures, reviews = [], []
    for index, (claim, ids) in enumerate(zip(claims, groups, strict=True)):
        cited = [values[eid] for eid in ids]
        prose = BULLET.sub(r"\1", claim)
        results = numbers.check_text(prose, cited)
        problems = []
        if any(result.verdict == "redact" for result in results):
            problems.append("number_not_supported_by_cited_sources")
        if any(result.verdict == "review" for result in results):
            reviews.append(index)
            problems.append("numeric_review_required")
        source_text = "\n".join(_text(value) for value in cited)
        if any(not quote_checks.is_verbatim(quote, source_text) for quote in re.findall(r'["“]([^"”]{12,})["”]', prose)):
            problems.append("quote_not_verbatim_in_cited_sources")
        if dates.invalid_dates(prose):
            problems.append("invalid_or_ambiguous_date")
        if dates.future_dates(prose, cutoff):
            problems.append("date_after_original_cutoff")
        if problems:
            failures.append({"claim_index": index, "checks": problems,
                "numeric_details": [{"expression": result.number.text, "verdict": result.verdict,
                    "nearest_cited_expression": result.nearest.text if result.nearest is not None else None}
                    for result in results if result.verdict in ("redact", "review")]})
    return {"format": FORMAT, "as_of": cutoff.isoformat(), "checked_claims": len(claims),
            "status": "passed" if not failures else "failed", "numeric_review_indices": reviews, "failures": failures}



