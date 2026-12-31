"""Deterministic risk calculators over verified issuer facts: funding gap, dilution waterfall, milestone drift.

Every output number lists the fact evidence ids it came from, and every missing input is reported as missing rather
than treated as zero. The rubric thresholds are deliberately few and stated, so a PM can disagree with a threshold
instead of with a black box.
"""

from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any

RUBRIC = {
    "funding": "gap ÷ (cash + undrawn committed financing): ≤0 → low (funded); ≤0.5 → medium; >0.5 → high; "
               "unknown when no capex figure was extracted",
    "dilution": "potential new shares ÷ basic shares at the middle price of the grid: <5% low; 5–15% medium; >15% high",
    "delay": "largest target-date slip for one project across filings: none → low; ≤90 days → medium; >90 days → high; "
             "an explicit delay statement raises low to medium",
}


# ---------------------------------------------------------------- helpers
def _key(subject: str) -> tuple[frozenset[str], frozenset[str]]:
    s = (subject or "").lower()
    years = frozenset(re.findall(r"20\d\d", s))
    words = frozenset(w for w in re.findall(r"[a-z]{3,}", s)
                      if w not in {"the", "and", "due", "senior", "notes", "note", "our", "for", "with"})
    return years, words


def same_subject(a: str, b: str) -> bool:
    (ya, wa), (yb, wb) = _key(a), _key(b)
    if ya or yb:
        return ya == yb and (not wa or not wb or bool(wa & wb))
    if not wa or not wb:
        return False
    return len(wa & wb) / len(wa | wb) >= 0.5


def parse_when(value: str | None) -> date | None:
    """End of the stated period: 2026-11-05 → that day; 2026-11 → 30 Nov; 2026-Q2 → 30 Jun; 2026-H1 → 30 Jun;
    2026 → 31 Dec."""
    if not value:
        return None
    v = value.strip().upper()
    v = v[2:] if v.startswith("FY") else v  # fiscal codes compare only with each other (same issuer, same FYE)
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            return date.fromisoformat(v)
        if m := re.fullmatch(r"(\d{4})-(\d{2})", v):
            y, mo = int(m[1]), int(m[2])
            return date(y, mo, calendar.monthrange(y, mo)[1])
        if m := re.fullmatch(r"(\d{4})-Q([1-4])", v):
            y, q = int(m[1]), int(m[2])
            return date(y, q * 3, calendar.monthrange(y, q * 3)[1])
        if m := re.fullmatch(r"(\d{4})-H([12])", v):
            return date(int(m[1]), 6, 30) if m[2] == "1" else date(int(m[1]), 12, 31)
        if re.fullmatch(r"\d{4}", v):
            return date(int(v), 12, 31)
    except ValueError:
        return None
    return None


def _when(f: dict[str, Any]) -> date:
    return parse_when(f.get("as_of")) or parse_when(f.get("filing_date")) or date.min


def latest_by_subject(facts: list[dict[str, Any]], role: str) -> list[dict[str, Any]]:
    """One fact per subject for ``role``: the one with the latest as_of (then filing date)."""
    groups: list[list[dict[str, Any]]] = []
    for f in facts:
        if f.get("calc_role") != role or f.get("scaled_amount") is None and role not in ("conversion_terms", "milestone", "delay"):
            continue
        for g in groups:
            if same_subject(g[0].get("subject", ""), f.get("subject", "")):
                g.append(f)
                break
        else:
            groups.append([f])
    return [max(g, key=lambda f: (_when(f), parse_when(f.get("filing_date")) or date.min)) for g in groups]


def snapshot(facts: list[dict[str, Any]], role: str, *, window_days: int = 100) -> list[dict[str, Any]]:
    """Point-in-time view of a stock quantity: facts of ``role`` dated within ``window_days`` of the newest one,
    one per distinct amount (the same balance restated in several documents counts once)."""
    rows = [f for f in facts if f.get("calc_role") == role and f.get("scaled_amount") is not None]
    if not rows:
        return []
    newest = max(_when(f) for f in rows)
    recent = [f for f in rows if (newest - _when(f)).days <= window_days]
    by_amount: dict[float, dict[str, Any]] = {}
    for f in sorted(recent, key=lambda f: parse_when(f.get("filing_date")) or date.min):
        by_amount[round(f["scaled_amount"], -3)] = f
    return list(by_amount.values())


def _pick_total(rows: list[dict[str, Any]]) -> tuple[float, list[dict[str, Any]], str]:
    """Totals win over items (never add a total to its own parts); without a total, distinct items are summed."""
    totals = [r for r in rows if r.get("is_total")]
    if totals:
        best = max(totals, key=lambda r: r["scaled_amount"])
        return best["scaled_amount"], [best], "stated total"
    if len(rows) > 1:
        return _sum(rows), rows, "sum of distinct items (may overlap)"
    return _sum(rows), rows, "single item"


def _sum(rows: list[dict[str, Any]]) -> float:
    return float(sum(r["scaled_amount"] for r in rows if r.get("scaled_amount") is not None))


def _ids(rows: list[dict[str, Any]]) -> list[str]:
    return [r["evidence_id"] for r in rows if r.get("evidence_id")]


def _cite(rows):
    return [{"subject": r.get("subject"), "amount": r.get("scaled_amount"), "as_of": r.get("as_of"),
             "filing_date": r.get("filing_date"), "evidence_id": r.get("evidence_id")} for r in rows]


# ---------------------------------------------------------------- funding
def funding_gap(facts: list[dict[str, Any]]) -> dict[str, Any]:
    cash = snapshot(facts, "cash", window_days=0)
    cash = [max(cash, key=lambda f: f["scaled_amount"])] if cash else []
    # Availability changes every quarter (draws, escrow releases): only undrawn amounts stated as of the latest cash
    # balance date count; older ones are reported as stale instead of silently treated as still available.
    cash_date = _when(cash[0]) if cash else None
    undrawn_all = snapshot(facts, "undrawn_financing")
    undrawn = [u for u in undrawn_all if cash_date is None or _when(u) >= cash_date]
    stale_undrawn = [u for u in undrawn_all if u not in undrawn]
    # Deferred revenue / contract liabilities are prepayments already received: the cash is in the cash balance.
    prepay = [p for p in snapshot(facts, "prepayment", window_days=0)
              if not re.search(r"deferred revenue|contract liabilit|unearned", p.get("subject", ""), re.I)]
    company_total = snapshot(facts, "funding_total", window_days=0)
    committed_rows = snapshot(facts, "capex_committed")
    guided_rows = snapshot(facts, "capex_guided")
    committed, committed_used, committed_basis = _pick_total(committed_rows) if committed_rows else (0.0, [], "missing")
    guided = max((r["scaled_amount"] for r in guided_rows), default=0.0)
    guided_used = [max(guided_rows, key=lambda r: r["scaled_amount"])] if guided_rows else []
    sources = _sum(cash) + _sum(undrawn) + _sum(prepay)
    uses = max(committed, guided)
    gap = uses - sources
    ratio = gap / sources if sources else None
    missing = [name for name, rows in (("cash", cash), ("capex_committed", committed_rows), ("capex_guided", guided_rows),
                                       ("undrawn_financing", undrawn)) if not rows]
    if stale_undrawn and not undrawn:
        missing.append("current undrawn financing (only older balances found)")
    if not committed_rows and not guided_rows:
        level = "unknown"
    elif ratio is None or ratio > 0.5:
        level = "high"
    elif ratio > 0:
        level = "medium"
    else:
        level = "low"
    company_view = None
    if company_total:
        ct = max(company_total, key=lambda f: f["scaled_amount"])
        company_view = {"stated_funded": ct["scaled_amount"], "as_of": ct.get("as_of"), "evidence_id": ct.get("evidence_id"),
                        "gap_vs_guided": guided - ct["scaled_amount"] if guided else None}
    return {"sources": {"cash": _cite(cash), "undrawn_financing": _cite(undrawn), "prepayments": _cite(prepay),
                        "total": sources, "stale_undrawn_not_counted": _cite(stale_undrawn)},
            "uses": {"capex_committed": committed, "capex_committed_basis": committed_basis,
                     "capex_committed_facts": _cite(committed_used), "capex_committed_other_items": _cite(
                         [r for r in committed_rows if r not in committed_used]),
                     "capex_guided": guided, "capex_guided_facts": _cite(guided_used),
                     "uses_used": uses},
            "gap": gap, "gap_ratio": ratio, "company_view": company_view,
            "level": level, "missing_inputs": missing, "rule": RUBRIC["funding"],
            "evidence_ids": _ids(cash + undrawn + prepay + committed_used + guided_used + company_total),
            "caveat": "Point-in-time: only facts dated within ~one quarter of the newest are used. Committed "
                      "obligations and guided capex overlap, so uses = the larger, never the sum. Operating cash "
                      "flow and future customer prepayments are not netted in; the company's own funded-position "
                      "figure is shown separately when stated."}


# ---------------------------------------------------------------- dilution
_NOT_LIVE = re.compile(r"repurchas|induc|exchang|option|redeem|settled|extinguish", re.I)


def _year(subject: str) -> str | None:
    years = re.findall(r"20\d\d", subject or "")
    return years[-1] if years else None


def dilution(facts: list[dict[str, Any]], price_grid: list[float] | None = None) -> dict[str, Any]:
    basic = snapshot(facts, "basic_shares", window_days=0)
    basic_row = max(basic, key=lambda f: f["scaled_amount"]) if basic else None
    basic_n = basic_row["scaled_amount"] if basic_row else None
    # convertible series: one per maturity year, newest statement wins (a later 10-Q already nets repurchases)
    series: dict[str, dict[str, Any]] = {}
    for f in facts:
        if f.get("calc_role") != "convertible_principal" or f.get("scaled_amount") is None or f.get("is_total"):
            continue
        y = _year(f.get("subject", ""))
        if not y or _NOT_LIVE.search(f.get("subject", "")):
            continue
        cur = series.get(y)
        if cur is None or (_when(f), parse_when(f.get("filing_date")) or date.min) > (_when(cur), parse_when(cur.get("filing_date")) or date.min):
            series[y] = f
    stated_total = snapshot([f for f in facts if f.get("is_total")], "convertible_principal", window_days=0)
    terms = [f for f in facts if f.get("calc_role") == "conversion_terms" and (f.get("conversion_rate") or f.get("conversion_price"))]
    capped = [f for f in facts if f.get("calc_role") == "capped_call"]
    converts, unknown = [], []
    for y, p in sorted(series.items()):
        match = [t for t in terms if _year(t.get("subject", "")) == y]
        if not match:
            unknown.append(p)
            continue
        t = max(match, key=lambda f: parse_when(f.get("filing_date")) or date.min)
        shares = (p["scaled_amount"] / 1000.0 * t["conversion_rate"] if t.get("conversion_rate")
                  else p["scaled_amount"] / t["conversion_price"])
        price = t.get("conversion_price") or (1000.0 / t["conversion_rate"])
        cap = next((c for c in capped if _year(c.get("subject", "")) == y), None)
        converts.append({"series": y, "subject": p.get("subject"), "principal": p["scaled_amount"],
                         "principal_as_of": p.get("as_of") or p.get("filing_date"), "shares": shares,
                         "conversion_price": round(price, 2), "capped_call": bool(cap),
                         "evidence_ids": _ids([p, t] + ([cap] if cap else []))})
    # ATM: the newest programme; cumulative usage reported after it was filed
    # A repurchase authorisation retires shares; if the reader still labels one an ATM, code refuses it.
    caps = [f for f in facts if f.get("calc_role") == "atm_capacity" and f.get("scaled_amount")
            and not re.search(r"repurchas|buyback|buy-back", f.get("subject", "") + " " + (f.get("quote") or ""), re.I)]
    atm = []
    if caps:
        prog = max(caps, key=lambda f: (parse_when(f.get("filing_date")) or date.min, f["scaled_amount"]))
        start = parse_when(prog.get("filing_date")) or date.min
        used_rows = [u for u in facts if u.get("calc_role") == "atm_used" and u.get("scaled_amount") is not None
                     and (parse_when(u.get("filing_date")) or date.min) >= start and u["scaled_amount"] <= prog["scaled_amount"]]
        used = max(used_rows, key=lambda u: (_when(u), u["scaled_amount"])) if used_rows else None
        atm.append({"subject": prog.get("subject"), "capacity": prog["scaled_amount"], "programme_filed": prog.get("filing_date"),
                    "used": used["scaled_amount"] if used else None, "used_as_of": (used or {}).get("as_of"),
                    "remaining": prog["scaled_amount"] - (used["scaled_amount"] if used else 0.0),
                    "usage_known": used is not None, "evidence_ids": _ids([prog] + ([used] if used else []))})
    awards = snapshot(facts, "award_shares")
    award_by_subject: dict[tuple, dict[str, Any]] = {}
    for a in sorted(awards, key=_when):
        award_by_subject[_key(a.get("subject", ""))[1]] = a
    awards = list(award_by_subject.values())
    award_n = _sum(awards)
    issuable = snapshot(facts, "shares_issuable")
    conv_reserve = [r for r in issuable if re.search(r"conver", r.get("subject", ""), re.I)]
    # Shares already issued (acquisition consideration now outstanding, resale registrations) are in the basic count.
    other_issuable = [r for r in issuable if r not in conv_reserve
                      and not re.search(r"\bissued\b|resale|outstanding|consideration", r.get("subject", ""), re.I)]
    other_n = _sum(other_issuable)
    if not price_grid:
        anchors = sorted({c["conversion_price"] for c in converts}) or [10.0, 25.0, 50.0]
        price_grid = sorted({round(anchors[0] * 0.5, 2), *anchors, round(anchors[-1] * 1.5, 2)})
    rows = []
    for price in price_grid:
        conv_n = sum(c["shares"] for c in converts if price >= c["conversion_price"])
        atm_n = sum(a["remaining"] / price for a in atm)
        new = conv_n + atm_n + award_n + other_n
        rows.append({"price": price, "convert_shares": conv_n, "atm_shares": atm_n, "award_shares": award_n,
                     "other_issuable": other_n, "new_shares": new,
                     "dilution_pct": (100.0 * new / basic_n) if basic_n else None})
    mid = rows[len(rows) // 2]["dilution_pct"] if rows else None
    level = "unknown" if mid is None else "low" if mid < 5 else "medium" if mid <= 15 else "high"
    series_sum = sum(p["scaled_amount"] for p in series.values())
    stated = max(stated_total, key=lambda f: f["scaled_amount"]) if stated_total else None
    reconciliation = None
    if stated:
        reconciliation = {"stated_total": stated["scaled_amount"], "stated_as_of": stated.get("as_of"),
                          "sum_of_series_found": series_sum, "unexplained": stated["scaled_amount"] - series_sum,
                          "series_dates": {y: p.get("as_of") or p.get("filing_date") for y, p in series.items()},
                          "note": "A non-zero difference means some series are missing or stated at an older date "
                                  "(repurchases, exchanges, add-on issues); convert shares are then not reliable."}
    return {"basic_shares": basic_n, "basic_shares_as_of": basic_row.get("as_of") if basic_row else None,
            "convertible_reconciliation": reconciliation,
            "basic_evidence": basic_row.get("evidence_id") if basic_row else None,
            "converts": converts, "converts_missing_terms": _cite(unknown),
            "convertible_total_stated": _cite(stated_total),
            "conversion_share_reserve_stated": _cite(conv_reserve),
            "convert_shares_if_all_convert": sum(c["shares"] for c in converts),
            "atm": atm, "awards": _cite(awards), "other_issuable": _cite(other_issuable),
            "grid": rows, "level": level, "rule": RUBRIC["dilution"],
            "caveat": "Converts count only at or above their conversion price; capped calls (flagged) and net-share "
                      "settlement would reduce this. ATM shares assume the whole remaining programme is sold at each "
                      "grid price. Compare convert shares with the stated conversion share reserve as a check."}


# ---------------------------------------------------------------- delay
def milestone_drift(facts: list[dict[str, Any]]) -> dict[str, Any]:
    ms = [f for f in facts if f.get("calc_role") == "milestone" and parse_when(f.get("target_date"))
          and not re.search(r"maturity|settlement|closing|due 20", f.get("subject", ""), re.I)]
    groups: list[list[dict[str, Any]]] = []

    def same_project(a: dict[str, Any], b: dict[str, Any]) -> bool:
        wa, wb = _key(re.sub(r"20\d\d", "", a.get("subject", "")))[1], _key(re.sub(r"20\d\d", "", b.get("subject", "")))[1]
        if not wa or not wb or len(wa & wb) / len(wa | wb) < 0.5:
            return False
        ca, cb = a.get("capacity"), b.get("capacity")
        return ca is None or cb is None or abs(ca - cb) <= 0.05 * max(ca, cb)

    for f in ms:
        for g in groups:
            if same_project(g[0], f):
                g.append(f)
                break
        else:
            groups.append([f])
    projects = []
    for g in groups:
        g = sorted(g, key=lambda f: (parse_when(f.get("filing_date")) or date.min))
        first, last = g[0], g[-1]
        d0, d1 = parse_when(first.get("target_date")), parse_when(last.get("target_date"))
        drift = (d1 - d0).days if d0 and d1 else 0
        projects.append({"subject": last.get("subject"), "first_target": first.get("target_date"),
                         "first_seen": first.get("filing_date"), "latest_target": last.get("target_date"),
                         "latest_seen": last.get("filing_date"), "drift_days": drift,
                         "capacity": last.get("capacity"), "capacity_unit": last.get("capacity_unit"),
                         "observations": len(g), "evidence_ids": _ids(g)})
    stated = [f for f in facts if f.get("calc_role") == "delay"]
    worst = max([p["drift_days"] for p in projects] or [0])
    level = "high" if worst > 90 else "medium" if worst > 0 else "low"
    if stated and level == "low":
        level = "medium"
    return {"projects": sorted(projects, key=lambda p: -p["drift_days"]), "stated_delays": _cite(stated),
            "max_drift_days": worst, "level": level, "rule": RUBRIC["delay"],
            "caveat": "Drift needs the same project in at least two filings; single observations show the current "
                      "target only. Subjects are matched by name tokens and years."}


def assess(facts: list[dict[str, Any]], price_grid: list[float] | None = None) -> dict[str, Any]:
    return {"funding": funding_gap(facts), "dilution": dilution(facts, price_grid), "delay": milestone_drift(facts),
            "fact_count": len(facts)}
