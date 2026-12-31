"""H16 ``computed`` / ``quoted`` number badges (RC17, FinRobot). Every number in a claim or citation is labelled by
code: ``quoted`` when it matches (≤ 1 %) a number in a verbatim source quote, ``computed`` when it matches a value the
harness computed (feature store, tool results, exposure weights, forecast p), ``review`` when it sits in the 1–10 %
band of either, ``unsupported`` otherwise (T2 normally redacts those before they get here)."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from services.verify import numbers


def _best(n: numbers.Number, pool: list[tuple[str | None, numbers.Number]]) -> tuple[float | None, str | None]:
    cands = [(ev, p) for ev, p in pool if p.comparable(n)]
    if not cands:
        return None, None
    ev, best = min(cands, key=lambda t: abs(t[1].value - n.value) / max(abs(t[1].value), 1e-12))
    return abs(best.value - n.value) / max(abs(best.value), 1e-12), ev


def badges(text: str, *, quotes: Iterable[tuple[str | None, str]] = (), computed: Iterable[Any] = (),
           ok: float = 0.01, review: float = 0.10) -> list[dict[str, Any]]:
    numbers.validate_thresholds(ok, review)
    q_pool = [(ev, n) for ev, t in quotes for n in numbers.parse(t or "")]
    c_pool = [(None, n) for n in numbers.evidence_numbers(list(computed))]
    out = []
    for n in numbers.parse(text or ""):
        dq, evq = _best(n, q_pool)
        dc, _ = _best(n, c_pool)
        if dq is not None and dq <= ok:
            b = {"badge": "quoted", "ev": evq}
        elif dc is not None and dc <= ok:
            b = {"badge": "computed"}
        elif min(x for x in (dq, dc, 1e9) if x is not None) <= review:
            b = {"badge": "review"}
        else:
            b = {"badge": "unsupported"}
        out.append({"text": n.text.strip(), "value": n.value if math.isfinite(n.value) else None, "family": n.family, **b})
    return out
