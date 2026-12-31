"""Sample market + lab signal data: price bars, as-filed fundamentals, lab KPIs (``lab_kpis`` + feature-store mirror),
the compute-contract ledger, model benchmarks (Radar frontier), talent moves (affiliations of fictional sample
researchers plus a few historical moves of registered people) and contributor scores.

Everything is deterministic (seeded ``random``) and placed relative to ``now``. Keys:

* PKs start with ``smp`` (``smp_kpi_…``, ``smp_cc_…``, ``smp_aff_…``, ``smp_person_…``, ``smp_fu_…``, ``smp_mb_…``).
* Natural-key rows carry ``source``/``producer`` = ``"sample"`` (``price_bars``, ``features``, ``model_benchmarks``).
* ``contributor_scores`` has a natural (person, lab) key and no source column: rows for ``smp_person_*`` are
  deleted by prefix, rows for registered people by the explicit pair list in ``REAL_SCORES``.

Fictional researchers are ``kg_nodes`` of kind ``person`` with ``attrs.sample = true``; real people only get
moves that are a matter of public record (dates approximate).
"""

from __future__ import annotations

import math
import random
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import delete, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert

from db.data_models import Feature, Fundamental, LabComputeContract, LabKpi, ModelBenchmark, PriceBar
from db.insight_models import Insight
from db.kg_models import Affiliation, ContributorScore, Node

SRC = "sample"

# ---- prices ----------------------------------------------------------------------------------------------------

# ticker: (last close in local currency, annual drift, annual vol, typical daily volume)
PRICES: dict[str, tuple[float, float, float, float]] = {
    "IREN": (46.0, 0.9, 0.95, 38e6), "AMZN": (238.0, 0.12, 0.32, 42e6), "MU": (214.0, 0.6, 0.55, 24e6),
    "000660.KS": (528000.0, 0.7, 0.5, 4.2e6), "SIMO": (112.0, 0.35, 0.5, 1.1e6), "SNDK": (176.0, 0.8, 0.7, 6e6),
    "MSFT": (512.0, 0.14, 0.24, 21e6), "NVDA": (194.0, 0.3, 0.45, 180e6), "LITE": (262.0, 0.9, 0.6, 3.4e6),
    "HNGE": (44.0, -0.1, 0.55, 2.3e6), "NAVN": (21.5, -0.2, 0.6, 1.8e6), "MRVL": (88.0, 0.05, 0.6, 14e6),
    "GOOGL": (284.0, 0.35, 0.3, 30e6), "BIDU": (121.0, 0.2, 0.45, 4e6), "AVGO": (362.0, 0.4, 0.45, 22e6),
    "TSM": (298.0, 0.35, 0.35, 13e6), "003550.KS": (81200.0, 0.1, 0.35, 3e5), "META": (702.0, 0.1, 0.35, 14e6),
    "ASML": (1012.0, 0.2, 0.38, 1.5e6), "SAP": (258.0, -0.05, 0.28, 1.3e6), "BABA": (163.0, 0.3, 0.48, 16e6),
    "0700.HK": (642.0, 0.25, 0.32, 18e6), "035420.KS": (231000.0, 0.15, 0.4, 7e5), "ORCL": (236.0, 0.25, 0.55, 15e6),
    "AMD": (244.0, 0.5, 0.55, 48e6), "9984.T": (4180.0, 0.6, 0.65, 2.6e7), "CRWV": (108.0, 0.1, 0.95, 25e6),
    "DELL": (139.0, 0.1, 0.42, 6e6), "SMCI": (44.5, -0.15, 0.75, 28e6), "NBIS": (104.0, 0.9, 0.9, 12e6),
    "SPY": (672.0, 0.12, 0.17, 70e6), "QQQ": (604.0, 0.16, 0.22, 45e6),
}
CLOSE_UTC = {".HK": time(8, 0), ".T": time(6, 0), ".KS": time(6, 30)}


def _close_at(ticker: str, d: date) -> datetime:
    t = next((v for k, v in CLOSE_UTC.items() if ticker.endswith(k)), time(21, 0))
    return datetime.combine(d, t, tzinfo=timezone.utc)


def _price_bars(rng: random.Random, now: datetime, register: set[str]) -> list[dict]:
    out = []
    for ticker, (last, drift, vol, volume) in PRICES.items():
        if ticker not in register and ticker not in ("SPY", "QQQ"):
            continue
        days = [d for d in (now.date() - timedelta(days=i) for i in range(372, -1, -1))
                if d.weekday() < 5 and _close_at(ticker, d) <= now]
        mu, sigma = drift / 252, vol / math.sqrt(252)
        logs = [0.0]
        for _i in range(1, len(days)):
            shock = rng.gauss(0, sigma)
            if rng.random() < 0.02:  # earnings / news gaps
                shock += rng.choice((-1, 1)) * rng.uniform(2, 5) * sigma
            logs.append(logs[-1] + mu - sigma * sigma / 2 + shock)
        scale = last / math.exp(logs[-1])
        prev = None
        for d, lg in zip(days, logs):
            close = scale * math.exp(lg)
            op = prev * math.exp(rng.gauss(0, sigma / 3)) if prev else close * (1 + rng.gauss(0, sigma / 3))
            hi = max(op, close) * (1 + abs(rng.gauss(0, sigma / 2)))
            lo = min(op, close) * (1 - abs(rng.gauss(0, sigma / 2)))
            r = 0 if close >= 1000 else 2
            out.append({"ticker": ticker, "date": d, "open": round(op, r), "high": round(hi, r), "low": round(lo, r),
                        "close": round(close, r), "adj_close": round(close, r),
                        "volume": float(int(volume * math.exp(rng.gauss(0, 0.35)))), "source": SRC,
                        "available_at": _close_at(ticker, d)})
            prev = close
    return out


# ---- fundamentals (as filed) ----------------------------------------------------------------------------------

# ticker: (cik, latest quarterly revenue USD bn, qoq growth, net margin, capex share of revenue, R&D share)
FUNDAMENTALS: dict[str, tuple[str, float, float, float, float, float]] = {
    "NVDA": ("1045810", 57.0, 0.12, 0.55, 0.03, 0.08), "MSFT": ("789019", 78.0, 0.04, 0.35, 0.45, 0.11),
    "AMZN": ("1018724", 182.0, 0.03, 0.11, 0.2, 0.0), "GOOGL": ("1652044", 102.0, 0.04, 0.32, 0.27, 0.13),
    "META": ("1326801", 51.0, 0.05, 0.37, 0.4, 0.27), "ORCL": ("1341439", 16.0, 0.05, 0.2, 0.55, 0.16),
    "AMD": ("2488", 9.2, 0.08, 0.13, 0.03, 0.22), "AVGO": ("1730168", 17.5, 0.07, 0.4, 0.01, 0.15),
    "MU": ("723125", 11.3, 0.1, 0.28, 0.4, 0.09), "DELL": ("1571996", 29.0, 0.05, 0.05, 0.01, 0.01),
    "SMCI": ("1375365", 5.8, 0.03, 0.04, 0.01, 0.03), "CRWV": ("1769628", 1.4, 0.12, -0.08, 2.0, 0.0),
    "IREN": ("1878848", 0.29, 0.25, 0.3, 1.5, 0.0),
}


def _fundamentals(rng: random.Random, now: datetime) -> list[Fundamental]:
    rows = []
    # last 6 calendar quarter ends that have been filed (~35 days after period end)
    q_ends: list[date] = []
    y, q = now.year, (now.month - 1) // 3
    while len(q_ends) < 7:
        if q == 0:
            y, q = y - 1, 4
        m = q * 3
        end = date(y, m, 30 if m in (6, 9) else 31)
        if datetime.combine(end, time(), tzinfo=timezone.utc) + timedelta(days=35) <= now:
            q_ends.append(end)
        q -= 1
    q_ends = sorted(q_ends)[-6:]
    n = 0
    for ticker, (cik, rev, g, margin, capex, rnd) in FUNDAMENTALS.items():
        for i, end in enumerate(q_ends):
            back = len(q_ends) - 1 - i
            r = rev / ((1 + g) ** back) * (1 + rng.gauss(0, 0.015))
            filed = datetime.combine(end + timedelta(days=rng.randint(24, 40)), time(21, 5), tzinfo=timezone.utc)
            start = (end.replace(day=1) - timedelta(days=62)).replace(day=1)
            acc = f"sample-{cik.zfill(10)}-{str(end.year)[2:]}-{i + 1:06d}"
            vals = {"Revenues": r * 1e9, "NetIncomeLoss": r * margin * (1 + rng.gauss(0, 0.08)) * 1e9,
                    "PaymentsToAcquirePropertyPlantAndEquipment": r * capex * (1 + rng.gauss(0, 0.1)) * 1e9}
            if rnd:
                vals["ResearchAndDevelopmentExpense"] = r * rnd * (1 + rng.gauss(0, 0.04)) * 1e9
            for concept, v in vals.items():
                n += 1
                rows.append(Fundamental(id=f"smp_fu_{n:04d}", cik=cik, ticker=ticker, concept=concept,
                                        period_end=end, period_start=start, value=round(v, -5), unit="USD",
                                        form="10-Q", accession=acc, filed_at=filed))
        # one restatement: the second-latest quarter's revenue re-filed with the latest 10-Q
        prev = next(x for x in reversed(rows) if x.ticker == ticker and x.concept == "Revenues"
                    and x.period_end == q_ends[-2])
        latest_acc = f"sample-{cik.zfill(10)}-{str(q_ends[-1].year)[2:]}-{len(q_ends):06d}"
        n += 1
        rows.append(Fundamental(id=f"smp_fu_{n:04d}", cik=cik, ticker=ticker, concept="Revenues",
                                period_end=prev.period_end, period_start=prev.period_start,
                                value=round(prev.value * (1 + rng.uniform(-0.012, 0.004)), -5), unit="USD",
                                form="10-Q", accession=latest_acc,
                                filed_at=next(x.filed_at for x in rows if x.accession == latest_acc),
                                restated=prev.accession))
    return rows


# ---- lab KPIs ---------------------------------------------------------------------------------------------------

UNITS = {"arr_usd_bn": "USD bn", "cash_usd_bn": "USD bn", "funding_usd_bn": "USD bn", "qoq_growth_pct": "pct",
         "headcount": "count", "open_roles": "count", "releases_90d": "count", "usd_per_mtok": "USD/Mtok",
         "contracted_compute_gw": "GW"}

# lab: {metric: (value 12 months ago, value now)}; monthly metrics are interpolated geometrically with noise.
MONTHLY: dict[str, dict[str, tuple[float, float]]] = {
    "lab:openai": {"arr_usd_bn": (13.0, 29.0), "open_roles": (360, 470), "contracted_compute_gw": (11.0, 31.0),
                   "usd_per_mtok": (3.44, 2.81), "releases_90d": (5, 7)},
    "lab:anthropic": {"arr_usd_bn": (7.0, 26.0), "open_roles": (240, 410), "contracted_compute_gw": (2.0, 5.6),
                      "usd_per_mtok": (6.0, 6.0), "releases_90d": (3, 5)},
    "lab:google_deepmind": {"open_roles": (230, 260), "usd_per_mtok": (3.44, 3.0), "releases_90d": (6, 9)},
    "lab:meta_ai": {"open_roles": (380, 210), "contracted_compute_gw": (2.5, 6.0), "releases_90d": (2, 2)},
    "lab:xai": {"arr_usd_bn": (0.5, 2.6), "open_roles": (150, 240), "contracted_compute_gw": (0.3, 1.2),
                "usd_per_mtok": (6.0, 4.5), "releases_90d": (2, 4)},
    "lab:deepseek": {"open_roles": (12, 28), "usd_per_mtok": (0.55, 0.42), "releases_90d": (2, 3)},
    "lab:mistral": {"arr_usd_bn": (0.28, 0.85), "open_roles": (85, 140), "contracted_compute_gw": (0.04, 0.3),
                    "usd_per_mtok": (1.0, 0.8), "releases_90d": (4, 5)},
    "lab:qwen": {"open_roles": (60, 95), "usd_per_mtok": (0.7, 0.55), "releases_90d": (6, 10)},
    "lab:moonshot": {"arr_usd_bn": (0.06, 0.3), "open_roles": (35, 70), "usd_per_mtok": (1.1, 0.95),
                     "releases_90d": (1, 3)},
    "lab:zhipu": {"arr_usd_bn": (0.1, 0.24), "open_roles": (40, 55), "usd_per_mtok": (0.9, 0.7), "releases_90d": (2, 4)},
    "lab:minimax": {"arr_usd_bn": (0.08, 0.31), "open_roles": (30, 50), "releases_90d": (2, 3)},
    "lab:thinking_machines": {"open_roles": (18, 64), "releases_90d": (0, 2)},
    "lab:ssi": {"open_roles": (6, 14)},
    "lab:reflection_ai": {"open_roles": (10, 45), "releases_90d": (0, 1)},
    "lab:hugging_face": {"arr_usd_bn": (0.13, 0.19), "open_roles": (25, 30), "releases_90d": (3, 4)},
    "lab:poolside": {"open_roles": (20, 48), "contracted_compute_gw": (0.0, 2.0)},
}
# lab: {metric: (12 months ago, now)} sampled quarterly
QUARTERLY: dict[str, dict[str, tuple[float, float]]] = {
    "lab:openai": {"cash_usd_bn": (42.0, 51.0), "headcount": (4600, 6900)},
    "lab:anthropic": {"cash_usd_bn": (24.0, 38.0), "headcount": (2300, 4600)},
    "lab:xai": {"cash_usd_bn": (9.0, 14.0), "headcount": (1200, 2100)},
    "lab:mistral": {"cash_usd_bn": (2.1, 2.8), "headcount": (650, 1050)},
    "lab:deepseek": {"headcount": (160, 230)},
    "lab:thinking_machines": {"cash_usd_bn": (1.9, 1.6), "headcount": (45, 120)},
    "lab:ssi": {"cash_usd_bn": (2.8, 2.5), "headcount": (30, 58)},
    "lab:moonshot": {"headcount": (290, 420)},
}
# funding rounds: (lab, days ago, USD bn, basis)
ROUNDS = [("lab:openai", 330, 40.0, "reported"), ("lab:openai", 16, 20.0, "reported"),
          ("lab:anthropic", 300, 13.0, "reported"), ("lab:anthropic", 140, 30.0, "reported"),
          ("lab:xai", 280, 20.0, "estimate"), ("lab:xai", 60, 15.0, "estimate"),
          ("lab:mistral", 250, 2.0, "reported"), ("lab:thinking_machines", 120, 5.0, "estimate"),
          ("lab:ssi", 210, 2.0, "reported"), ("lab:reflection_ai", 280, 2.0, "reported"),
          ("lab:moonshot", 190, 0.6, "estimate"), ("lab:poolside", 260, 1.0, "estimate"),
          ("lab:zhipu", 90, 0.4, "estimate"), ("lab:minimax", 75, 0.6, "reported")]
REPORTED_MONTHLY = {"lab:openai": {"arr_usd_bn"}, "lab:anthropic": {"arr_usd_bn"}}


def _month_starts(now: datetime, n: int) -> list[datetime]:
    out, y, m = [], now.year, now.month
    for _ in range(n):
        out.append(datetime(y, m, 1, tzinfo=timezone.utc))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return sorted(out)


def _interp(a: float, b: float, f: float) -> float:
    if a > 0 and b > 0:
        return a * (b / a) ** f
    return a + (b - a) * f


def _kpi_points(rng: random.Random, now: datetime) -> list[dict[str, Any]]:
    pts: list[dict[str, Any]] = []
    months = _month_starts(now, 13)

    def add(lab: str, metric: str, value: float, as_of: datetime, basis: str) -> None:
        avail = min(as_of + timedelta(days=rng.randint(2, 9)), now - timedelta(hours=2))
        pts.append({"lab": lab, "metric": metric, "value": value, "as_of": as_of, "available_at": avail,
                    "basis": basis})

    for lab, metrics in MONTHLY.items():
        for metric, (a, b) in metrics.items():
            last = None
            for i, m in enumerate(months):
                f = i / (len(months) - 1)
                v = _interp(a, b, f)
                if metric in ("open_roles", "releases_90d"):
                    v = max(0, round(v * (1 + rng.gauss(0, 0.08)) + (rng.choice((-1, 0, 1)) if metric ==
                                                                        "releases_90d" else 0)))
                elif metric == "usd_per_mtok":
                    v = round(v, 2) if last is None or abs(v - last) > 0.12 else last  # price changes are steps
                elif metric == "contracted_compute_gw":
                    v = round(v, 2) if last is None or v - last > 0.08 * v or i == len(months) - 1 else last
                else:
                    v = round(v * (1 + rng.gauss(0, 0.02)), 3)
                basis = "reported" if metric in REPORTED_MONTHLY.get(lab, set()) and m.month in (1, 4, 7, 10) \
                    else "estimate"
                add(lab, metric, float(v), m, basis)
                last = v
    for lab, metrics in QUARTERLY.items():
        qs = [m for m in months if m.month in (1, 4, 7, 10)]
        for metric, (a, b) in metrics.items():
            for i, m in enumerate(qs):
                v = _interp(a, b, i / max(1, len(qs) - 1)) * (1 + rng.gauss(0, 0.02))
                add(lab, metric, float(round(v) if metric == "headcount" else round(v, 2)), m,
                    "reported" if i == len(qs) - 1 and lab in ("lab:openai", "lab:anthropic") else "estimate")
    # quarter-on-quarter ARR growth from the monthly ARR series
    for lab, metrics in MONTHLY.items():
        if "arr_usd_bn" not in metrics:
            continue
        arr = {p["as_of"]: p["value"] for p in pts if p["lab"] == lab and p["metric"] == "arr_usd_bn"}
        for m in months[3:]:
            prev = datetime(m.year if m.month > 3 else m.year - 1, (m.month - 4) % 12 + 1, 1, tzinfo=timezone.utc)
            if prev in arr and m.month in (1, 4, 7, 10):
                add(lab, "qoq_growth_pct", round((arr[m] / arr[prev] - 1) * 100, 1), m, "estimate")
    for lab, days, v, basis in ROUNDS:
        at = (now - timedelta(days=days)).replace(hour=14, minute=0, second=0, microsecond=0)
        add(lab, "funding_usd_bn", v, at, basis)
    return pts


# ---- compute-contract ledger ------------------------------------------------------------------------------------

# (lab, counterparty, days ago, status, fields, changes, basis)
CONTRACTS: list[tuple[str, str, int, str, dict[str, Any], dict[str, Any], str]] = [
    ("lab:openai", "ORCL", 480, "new", dict(capacity_mw=4500, usd=300e9, term_years=5, site="Abilene, TX + 5 US sites",
                                            power_status="under construction", start="2027-01-01"), {}, "reported"),
    ("lab:openai", "ORCL", 75, "delayed", dict(start="2027-07-01", power_status="grid interconnect pending"),
     {"start_date": {"before": "2027-01-01", "after": "2027-07-01"}}, "estimate"),
    ("lab:openai", "CRWV", 600, "new", dict(capacity_mw=None, usd=11.9e9, term_years=5, start="2025-04-01"), {},
     "reported"),
    ("lab:openai", "CRWV", 420, "changed", dict(usd=22.4e9), {"usd": {"before": 15.9e9, "after": 22.4e9}}, "reported"),
    ("lab:openai", "MSFT", 385, "new", dict(usd=250e9, term_years=6), {}, "reported"),
    ("lab:openai", "AMZN", 377, "new", dict(usd=38e9, term_years=7, site="AWS US regions", power_status="energized",
                                            start="2025-11-15"), {}, "reported"),
    ("lab:openai", "AMD", 400, "new", dict(capacity_mw=6000, term_years=5, start="2026-10-01"), {}, "reported"),
    ("lab:openai", "AMD", 34, "delayed", dict(start="2027-01-15"),
     {"start_date": {"before": "2026-10-01", "after": "2027-01-15"}}, "estimate"),
    ("lab:openai", "AVGO", 395, "new", dict(capacity_mw=10000, term_years=4, start="2026-07-01"), {}, "reported"),
    ("lab:anthropic", "GOOGL", 388, "new", dict(capacity_mw=1000, usd=None, term_years=None, start="2026-01-01",
                                                power_status="energized"), {}, "reported"),
    ("lab:anthropic", "MSFT", 362, "new", dict(capacity_mw=1000, usd=30e9, term_years=None), {}, "reported"),
    ("lab:anthropic", "AMZN", 420, "new", dict(capacity_mw=2200, site="New Carlisle, IN (Project Rainier)",
                                               power_status="energized", start="2025-10-01"), {}, "reported"),
    ("lab:anthropic", "AMZN", 150, "completed", dict(power_status="energized"), {}, "reported"),
    ("lab:anthropic", "IREN", 140, "new", dict(capacity_mw=200, usd_per_mw=22e6, term_years=5, prepaid_share=0.9,
                                               site="Childress, TX", power_status="energized", start="2026-09-01"),
     {}, "reported"),
    ("lab:anthropic", "IREN", 11, "changed", dict(capacity_mw=400, usd_per_mw=22e6),
     {"capacity_mw": {"before": 200, "after": 400}}, "reported"),
    ("lab:anthropic", "Fluidstack", 360, "new", dict(capacity_mw=1000, usd=50e9, site="TX + NY",
                                                     power_status="under construction", start="2026-12-01"), {},
     "reported"),
    ("lab:anthropic", "Fluidstack", 22, "delayed", dict(start="2027-03-01"),
     {"start_date": {"before": "2026-12-01", "after": "2027-03-01"}}, "estimate"),
    ("lab:microsoft_ai", "NBIS", 430, "new", dict(capacity_mw=300, usd=17.4e9, term_years=5, site="Vineland, NJ",
                                                  power_status="energized", start="2025-11-01"), {}, "reported"),
    ("lab:microsoft_ai", "NBIS", 48, "changed", dict(usd=19.4e9), {"usd": {"before": 17.4e9, "after": 19.4e9}},
     "estimate"),
    ("lab:microsoft_ai", "IREN", 376, "new", dict(capacity_mw=200, usd=9.7e9, term_years=5, prepaid_share=0.2,
                                                  site="Childress, TX", power_status="energized", start="2026-06-01"),
     {}, "reported"),
    ("lab:meta_ai", "CRWV", 420, "new", dict(usd=14.2e9, term_years=6), {}, "reported"),
    ("lab:meta_ai", "NBIS", 373, "new", dict(usd=3e9, term_years=5), {}, "reported"),
    ("lab:meta_ai", "GOOGL", 450, "new", dict(usd=10e9, term_years=6), {}, "estimate"),
    ("lab:meta_ai", "ORCL", 410, "new", dict(usd=20e9, term_years=None), {}, "estimate"),
    ("lab:meta_ai", "ORCL", 62, "cancelled", dict(), {}, "estimate"),
    ("lab:xai", "ORCL", 540, "completed", dict(capacity_mw=None, usd=None), {}, "reported"),
    ("lab:xai", "DELL", 300, "new", dict(capacity_mw=300, usd=5e9, site="Memphis, TN (Colossus 2)",
                                         power_status="turbines + grid", start="2026-03-01"), {}, "estimate"),
    ("lab:xai", "DELL", 41, "changed", dict(capacity_mw=550), {"capacity_mw": {"before": 300, "after": 550}},
     "estimate"),
    ("lab:mistral", "NVDA", 520, "new", dict(capacity_mw=40, site="Essonne, France (Mistral Compute)",
                                             power_status="energized", start="2026-01-01"), {}, "reported"),
    ("lab:mistral", "NVDA", 27, "changed", dict(capacity_mw=100), {"capacity_mw": {"before": 40, "after": 100}},
     "estimate"),
    ("lab:poolside", "CRWV", 400, "new", dict(capacity_mw=2000, site="Project Horizon, TX",
                                              power_status="under construction", start="2026-12-01"), {}, "estimate"),
    ("lab:poolside", "CRWV", 9, "delayed", dict(start="2027-04-01"),
     {"start_date": {"before": "2026-12-01", "after": "2027-04-01"}}, "estimate"),
]


def _contracts(db, now: datetime) -> list[LabComputeContract]:
    state: dict[tuple[str, str], dict[str, Any]] = {}
    rows = []
    ordered = sorted(CONTRACTS, key=lambda c: -c[2])
    for i, (lab, cp, days, status, f, changes, basis) in enumerate(ordered, 1):
        prev = state.setdefault((lab, cp), {})
        cur = {**prev, **{k: v for k, v in f.items() if v is not None}}
        state[(lab, cp)] = cur
        mw, per, usd = cur.get("capacity_mw"), cur.get("usd_per_mw"), f.get("usd")
        if usd is None and per and mw and ("capacity_mw" in f or "usd_per_mw" in f):
            usd = per * mw
        if per is None and usd and mw:
            per = round(usd / mw, 2)
        insight_id = f"smp_ins_cc_{i:03d}"
        match = db.get(Insight, insight_id)
        if match is None or match.type != "compute_deal" or lab not in match.entities:
            raise ValueError("Seed intel before signals: missing contract insight " + insight_id)
        at = (now - timedelta(days=days)).replace(hour=13, minute=30, second=0, microsecond=0)
        rows.append(LabComputeContract(
            id=f"smp_cc_{i:03d}", lab=lab, counterparty=cp, capacity_mw=f.get("capacity_mw"), usd=usd,
            usd_per_mw=per if ("usd_per_mw" in f or usd) else None, term_years=f.get("term_years"),
            prepaid_share=f.get("prepaid_share"), site=f.get("site"), power_status=f.get("power_status"),
            start_date=date.fromisoformat(f["start"]) if f.get("start") else None, status=status, changes=changes,
            basis=basis, insight_id=match.id, evidence=list(match.evidence_ids),
            available_at=at))
    return rows


# ---- model benchmarks (Radar price-performance frontier) --------------------------------------------------------

# (model, lab, swe_bench_verified, usd_in, usd_out, licence, days ago)
MODELS = [
    ("openai/gpt-5.5", "lab:openai", 80.5, 1.25, 10.0, "proprietary", 40),
    ("openai/gpt-5.5-mini", "lab:openai", 68.0, 0.25, 2.0, "proprietary", 40),
    ("anthropic/claude-opus-5", "lab:anthropic", 83.0, 5.0, 25.0, "proprietary", 25),
    ("anthropic/claude-haiku-5", "lab:anthropic", 70.5, 1.0, 5.0, "proprietary", 60),
    ("google/gemini-3-pro", "lab:google_deepmind", 79.0, 1.25, 10.0, "proprietary", 30),
    ("google/gemini-3-flash", "lab:google_deepmind", 71.0, 0.3, 2.5, "proprietary", 18),
    ("x-ai/grok-5", "lab:xai", 76.0, 3.0, 15.0, "proprietary", 50),
    ("deepseek/deepseek-v4", "lab:deepseek", 74.0, 0.28, 1.1, "MIT", 10),
    ("qwen/qwen3.5-coder-480b", "lab:qwen", 72.5, 0.4, 1.6, "Apache-2.0", 35),
    ("moonshotai/kimi-k3", "lab:moonshot", 73.0, 0.6, 2.5, "modified MIT", 22),
    ("z-ai/glm-5", "lab:zhipu", 70.0, 0.6, 2.2, "MIT", 45),
    ("mistralai/devstral-2", "lab:mistral", 68.5, 0.4, 2.0, "Apache-2.0", 55),
    ("meta-llama/llama-5-maverick", "lab:meta_ai", 63.0, 0.2, 0.6, "Llama community", 80),
    ("minimax/minimax-m3", "lab:minimax", 69.0, 0.3, 1.2, "MIT", 14),
]


# one shared comparison protocol so the frontier treats the sample models as comparable
PROTOCOL = {"benchmark_version": "swe-bench-verified (500 tasks)", "evaluation_protocol": "vendor-reported pass@1",
            "context_tokens": 200000, "score_unit": "pct_resolved", "price_basis": "list price, blended 3:1 in:out"}


def _benchmarks(now: datetime) -> list[dict[str, Any]]:
    out = []
    for i, (model, lab, score, usd_in, usd_out, lic, days) in enumerate(MODELS, 1):
        at = (now - timedelta(days=days)).replace(hour=17, minute=0, second=0, microsecond=0)
        out.append(dict(id=f"smp_mb_{i:03d}", model=model, lab=lab, benchmark="swe_bench_verified", score=score,
                        usd_in=usd_in, usd_out=usd_out, usd_per_mtok=round((3 * usd_in + usd_out) / 4, 4),
                        licence=lic, source=SRC, available_at=at, protocol=PROTOCOL))
    return out


# ---- people: fictional researchers, moves, contributor scores ---------------------------------------------------

FIRST = ["Aiko", "Bastien", "Chiara", "Dev", "Elif", "Farid", "Greta", "Hyun", "Ines", "Jonas", "Kavya", "Lukas",
         "Mei", "Nikhil", "Olga", "Pablo", "Quinn", "Rania", "Soren", "Tamsin", "Uma", "Viktor", "Wen", "Ximena",
         "Yusuf", "Zara", "Anouk", "Bodhi", "Callum", "Dalia", "Emeka", "Freya", "Gideon", "Hana", "Ivo", "Jiya",
         "Kenji", "Leonie", "Mateo", "Noor", "Oren", "Priya", "Rafael", "Sanne", "Tobias", "Yara", "Ziad", "Linnea",
         "Arjun", "Beatriz", "Cyrus", "Dina", "Eitan", "Fumiko", "Goran", "Hugo"]
LAST = ["Okafor", "Lindqvist", "Marchetti", "Raman", "Kaya", "Haddad", "Vogel", "Seo", "Duarte", "Brandt", "Iyer",
        "Hofmann", "Zhao", "Banerjee", "Petrova", "Ibarra", "Calloway", "Mansour", "Dahl", "Whitlock", "Natarajan",
        "Novak", "Liang", "Cordero", "Demir", "Achebe", "Visser", "Kapoor", "MacLeod", "Farouk", "Eze", "Holm",
        "Strand", "Kimura", "Pavlic", "Mehta", "Takeda", "Fischer", "Rojas", "Qureshi", "Adler", "Subramanian",
        "Moreau", "Bakker", "Engel", "Nasser", "Halabi", "Sundberg", "Pillai", "Fonseca", "Rahimi", "Levin",
        "Shapiro", "Sato", "Jovanovic", "Laurent"]

# movers: (from lab, to lab or None = stealth/unknown, days ago they left, role at destination, card at origin)
MOVERS: list[tuple[str, str | None, int, str, str | None]] = [
    ("lab:openai", "lab:meta_ai", 12, "Research Scientist, MSL", "lab:openai/gpt-5-system-card"),
    ("lab:openai", "lab:meta_ai", 25, "Member of Technical Staff, MSL", "lab:openai/gpt-5-system-card"),
    ("lab:openai", "lab:thinking_machines", 40, "Founding Researcher", None),
    ("lab:openai", "lab:periodic_labs", 55, "Research Scientist", "lab:openai/o3-system-card"),
    ("lab:openai", "lab:periodic_labs", 58, "Research Engineer", "lab:openai/o3-system-card"),
    ("lab:openai", "lab:periodic_labs", 63, "Research Scientist", "lab:openai/o3-system-card"),
    ("lab:google_deepmind", "lab:meta_ai", 18, "Research Lead, MSL", "lab:google_deepmind/gemini-3-model-card"),
    ("lab:google_deepmind", "lab:anthropic", 33, "Member of Technical Staff", "lab:google_deepmind/gemini-3-model-card"),
    ("lab:google_deepmind", "lab:reflection_ai", 70, "Research Scientist", None),
    ("lab:anthropic", None, 8, "–", "lab:anthropic/claude-5-system-card"),
    ("lab:anthropic", "lab:ssi", 66, "Researcher", None),
    ("lab:meta_ai", "lab:thinking_machines", 47, "Research Engineer", "lab:meta_ai/llama-4-model-card"),
    ("lab:meta_ai", "lab:ami_labs", 21, "Research Scientist", "lab:meta_ai/llama-4-model-card"),
    ("lab:meta_ai", "lab:ami_labs", 29, "Research Scientist", None),
    ("lab:xai", "lab:openai", 36, "Member of Technical Staff", None),
    ("lab:deepseek", "lab:moonshot", 52, "Researcher", "lab:deepseek/v3-technical-report"),
    ("lab:qwen", "lab:bytedance_seed", 77, "Research Scientist", "lab:qwen/qwen3-technical-report"),
    ("lab:mistral", "lab:h_company", 84, "Research Engineer", None),
    ("lab:openai", "lab:anthropic", 110, "Member of Technical Staff", "lab:openai/gpt-5-system-card"),
    ("lab:openai", "lab:anthropic", 145, "Research Engineer", None),
    ("lab:google_deepmind", "lab:openai", 130, "Research Scientist", None),
    ("lab:google_deepmind", "lab:microsoft_ai", 160, "Principal Researcher", None),
    ("lab:meta_ai", "lab:openai", 175, "Member of Technical Staff", "lab:meta_ai/llama-4-model-card"),
    ("lab:meta_ai", "lab:anthropic", 200, "Research Scientist", None),
    ("lab:xai", None, 190, "–", None),
    ("lab:openai", "lab:xai", 220, "Member of Technical Staff", None),
    ("lab:anthropic", "lab:openai", 240, "Research Engineer", None),
    ("lab:qwen", "lab:deepseek", 260, "Researcher", "lab:qwen/qwen3-technical-report"),
    ("lab:zhipu", "lab:moonshot", 280, "Researcher", None),
    ("lab:deepseek", None, 300, "–", "lab:deepseek/v3-technical-report"),
    ("lab:nvidia_research", "lab:poolside", 150, "Research Scientist", None),
    ("lab:hugging_face", "lab:mistral", 230, "ML Engineer", None),
    ("lab:meta_ai", "lab:periodic_labs", 320, "Research Scientist", None),
    ("lab:google_deepmind", "lab:ssi", 340, "Researcher", None),
    ("lab:openai", "lab:meta_ai", 120, "Research Scientist, MSL", "lab:openai/gpt-5-system-card"),
    ("lab:openai", "lab:meta_ai", 135, "Research Scientist, MSL", None),
    ("lab:google_deepmind", "lab:meta_ai", 140, "Research Scientist, MSL", None),
]
# stayers: (lab, role, card)
STAYERS: list[tuple[str, str, str | None]] = [
    ("lab:openai", "Research Lead, post-training", "lab:openai/gpt-5-system-card"),
    ("lab:openai", "Member of Technical Staff", "lab:openai/gpt-5-system-card"),
    ("lab:openai", "Research Scientist, reasoning", "lab:openai/o3-system-card"),
    ("lab:openai", "Research Engineer, infra", "lab:openai/o3-system-card"),
    ("lab:anthropic", "Research Lead, RL", "lab:anthropic/claude-5-system-card"),
    ("lab:anthropic", "Member of Technical Staff", "lab:anthropic/claude-5-system-card"),
    ("lab:anthropic", "Interpretability Researcher", "lab:anthropic/claude-5-system-card"),
    ("lab:google_deepmind", "Staff Research Scientist", "lab:google_deepmind/gemini-3-model-card"),
    ("lab:google_deepmind", "Research Engineer", "lab:google_deepmind/gemini-3-model-card"),
    ("lab:google_deepmind", "Principal Scientist", None),
    ("lab:meta_ai", "Research Scientist, MSL", "lab:meta_ai/llama-4-model-card"),
    ("lab:meta_ai", "Research Engineer, FAIR", None),
    ("lab:xai", "Member of Technical Staff", None),
    ("lab:xai", "Research Engineer", None),
    ("lab:deepseek", "Researcher", "lab:deepseek/v3-technical-report"),
    ("lab:deepseek", "Researcher", "lab:deepseek/v3-technical-report"),
    ("lab:qwen", "Research Lead", "lab:qwen/qwen3-technical-report"),
    ("lab:mistral", "Research Scientist", None),
    ("lab:thinking_machines", "Founding Researcher", None),
]

# Registered people: moves of public record (approximate dates) and contributor scores. (person, lab, from, to, role)
REAL_PAST = [
    ("person:yann_lecun", "lab:meta_ai", "2013-12-09", "2025-12-31", "Chief AI Scientist"),
    ("person:mira_murati", "lab:openai", "2018-06-01", "2024-09-25", "CTO"),
    ("person:ilya_sutskever", "lab:openai", "2015-12-11", "2024-05-14", "Chief Scientist"),
    ("person:jan_leike", "lab:openai", "2021-01-15", "2024-05-17", "Head of Alignment"),
    ("person:jan_leike", "lab:google_deepmind", "2017-01-01", "2021-01-08", "Research Scientist"),
    ("person:liam_fedus", "lab:openai", "2022-03-01", "2025-03-31", "VP Post-training"),
    ("person:misha_laskin", "lab:google_deepmind", "2022-02-01", "2024-03-01", "Research Scientist"),
    ("person:mustafa_suleyman", "lab:google_deepmind", "2010-09-01", "2022-01-15", "Co-founder"),
    ("person:andrej_karpathy", "lab:openai", "2023-02-08", "2024-02-13", "Member of Technical Staff"),
]
# (person, lab, founder_or_lead, card_contributor, output_share, alumni_12m)
REAL_SCORES = [
    ("person:sam_altman", "lab:openai", True, False, 0.0, False),
    ("person:jakub_pachocki", "lab:openai", True, True, 0.031, False),
    ("person:mark_chen", "lab:openai", True, True, 0.024, False),
    ("person:dario_amodei", "lab:anthropic", True, False, 0.004, False),
    ("person:daniela_amodei", "lab:anthropic", True, False, 0.0, False),
    ("person:jared_kaplan", "lab:anthropic", True, True, 0.022, False),
    ("person:chris_olah", "lab:anthropic", True, True, 0.038, False),
    ("person:jan_leike", "lab:anthropic", True, True, 0.019, False),
    ("person:demis_hassabis", "lab:google_deepmind", True, False, 0.006, False),
    ("person:koray_kavukcuoglu", "lab:google_deepmind", True, True, 0.012, False),
    ("person:alexandr_wang", "lab:meta_ai", True, False, 0.0, False),
    ("person:yann_lecun", "lab:meta_ai", False, False, 0.044, True),
    ("person:yann_lecun", "lab:ami_labs", True, False, 0.3, False),
    ("person:elon_musk", "lab:xai", True, False, 0.0, False),
    ("person:liang_wenfeng", "lab:deepseek", True, True, 0.027, False),
    ("person:arthur_mensch", "lab:mistral", True, True, 0.035, False),
    ("person:mira_murati", "lab:thinking_machines", True, False, 0.02, False),
    ("person:ilya_sutskever", "lab:ssi", True, False, 0.12, False),
    ("person:liam_fedus", "lab:periodic_labs", True, False, 0.18, False),
    ("person:misha_laskin", "lab:reflection_ai", True, False, 0.14, False),
    ("person:mustafa_suleyman", "lab:microsoft_ai", True, False, 0.0, False),
    ("person:yang_zhilin", "lab:moonshot", True, True, 0.051, False),
    ("person:clement_delangue", "lab:hugging_face", True, False, 0.0, False),
    ("person:bryan_catanzaro", "lab:nvidia_research", True, True, 0.04, False),
]


def _ts(d: str) -> datetime:
    return datetime.fromisoformat(d).replace(hour=12, tzinfo=timezone.utc)


def _people(rng: random.Random, now: datetime, labs: set[str], persons: set[str]) -> dict[str, list]:
    nodes, affs, scores = [], [], []
    names = [(f, l) for f, l in zip(FIRST, LAST)]
    ai = 0

    def aff(person: str, org: str, role: str, start: datetime, end: datetime | None, recorded: datetime,
            conf: int = 85) -> None:
        nonlocal ai
        ai += 1
        affs.append(Affiliation(id=f"smp_aff_{ai:03d}", person_id=person, org_id=org, role=role,
                                source="sample", confidence=conf, valid_from=start, valid_to=end,
                                recorded_at=min(recorded, now)))

    k = 0
    for frm, to, days, role, card in MOVERS:
        if frm not in labs or (to and to not in labs):
            continue
        first, last = names[k]
        k += 1
        pid = f"smp_person_{first.lower()}_{last.lower()}"
        nodes.append(Node(id=pid, kind="person", name=f"{first} {last}", pack="frontier", tier=3,
                          attrs={"sample": True, "card_contributor_of": [card] if card else [],
                                 "note": "fictional researcher (sample data)"}))
        left = (now - timedelta(days=days)).replace(hour=12, minute=0, second=0, microsecond=0)
        start = left - timedelta(days=rng.randint(500, 2200))
        aff(pid, frm, rng.choice(("Research Scientist", "Member of Technical Staff", "Research Engineer")), start,
            left, left + timedelta(days=rng.randint(1, 6)), conf=rng.randint(75, 95))
        if to:
            joined = min(left + timedelta(days=rng.randint(3, 28)), now - timedelta(days=1))
            aff(pid, to, role, joined, None, joined + timedelta(days=rng.randint(0, 4)), conf=rng.randint(70, 95))
        share = round(rng.uniform(0.004, 0.03), 4)
        within_12m = days <= 365
        scores.append(ContributorScore(person_id=pid, lab_id=frm, founder_or_lead=False, card_contributor=bool(card),
                                       output_share=share, output_rank_pct=round(rng.uniform(0.03, 0.4), 3),
                                       alumni_12m=within_12m, key=bool(card) or within_12m, computed_at=now))
        if to:
            scores.append(ContributorScore(person_id=pid, lab_id=to, founder_or_lead=False, card_contributor=False,
                                           output_share=round(rng.uniform(0.0, 0.01), 4),
                                           output_rank_pct=round(rng.uniform(0.2, 0.8), 3), alumni_12m=False,
                                           key=False, computed_at=now))
    for lab, role, card in STAYERS:
        if lab not in labs:
            continue
        first, last = names[k]
        k += 1
        pid = f"smp_person_{first.lower()}_{last.lower()}"
        nodes.append(Node(id=pid, kind="person", name=f"{first} {last}", pack="frontier", tier=3,
                          attrs={"sample": True, "card_contributor_of": [card] if card else [],
                                 "note": "fictional researcher (sample data)"}))
        start = now - timedelta(days=rng.randint(400, 2600))
        aff(pid, lab, role, start, None, start + timedelta(days=rng.randint(1, 10)), conf=rng.randint(80, 98))
        rank = round(rng.uniform(0.01, 0.35), 3)
        scores.append(ContributorScore(person_id=pid, lab_id=lab, founder_or_lead="Lead" in role,
                                       card_contributor=bool(card), output_share=round(rng.uniform(0.01, 0.065), 4),
                                       output_rank_pct=rank, alumni_12m=False,
                                       key="Lead" in role or bool(card) or rank <= 0.1, computed_at=now))
    for person, org, frm, to, role in REAL_PAST:
        if person in persons and org in labs:
            aff(person, org, role, _ts(frm), _ts(to), _ts(to) + timedelta(days=2), conf=95)
    for person, lab, lead, card, share, alumni in REAL_SCORES:
        if person in persons and lab in labs:
            scores.append(ContributorScore(person_id=person, lab_id=lab, founder_or_lead=lead, card_contributor=card,
                                           output_share=share, output_rank_pct=0.05 if share >= 0.02 else 0.3,
                                           alumni_12m=alumni, key=True, computed_at=now))
    return {"nodes": nodes, "affiliations": affs, "scores": scores}


# ---- entry points -----------------------------------------------------------------------------------------------


def clear(db) -> None:
    db.execute(delete(ContributorScore).where(or_(
        ContributorScore.person_id.like("smp%"),
        tuple_(ContributorScore.person_id, ContributorScore.lab_id).in_([(p, l) for p, l, *_ in REAL_SCORES]))))
    db.execute(delete(Affiliation).where(Affiliation.id.like("smp%")))
    db.execute(delete(Node).where(Node.id.like("smp_person_%")))
    db.execute(delete(LabKpi).where(or_(LabKpi.id.like("smp%"), LabKpi.producer == SRC)))
    db.execute(delete(Feature).where(or_(Feature.id.like("smp%"), Feature.producer == SRC)))
    db.execute(delete(LabComputeContract).where(LabComputeContract.id.like("smp%")))
    db.execute(delete(ModelBenchmark).where(or_(ModelBenchmark.id.like("smp%"), ModelBenchmark.source == SRC)))
    db.execute(delete(PriceBar).where(PriceBar.source == SRC))
    db.execute(delete(Fundamental).where(Fundamental.id.like("smp%")))
    db.flush()


def seed(db, now: datetime) -> dict:
    rng = random.Random(20261115)
    nodes = {n.id: n.kind for n in db.execute(select(Node).where(Node.kind.in_(("lab", "person", "instrument"))))
             .scalars()}
    labs = {i for i, k in nodes.items() if k == "lab"}
    persons = {i for i, k in nodes.items() if k == "person"}
    tickers = {i.split(":", 1)[1] for i, k in nodes.items() if k == "instrument"}
    counts: dict[str, int] = {}

    bars = _price_bars(rng, now, tickers)
    for i in range(0, len(bars), 2000):
        db.execute(insert(PriceBar).values(bars[i:i + 2000]).on_conflict_do_nothing(index_elements=["ticker", "date"]))
    counts["price_bars"] = len(bars)

    funds = _fundamentals(rng, now)
    db.add_all(funds)
    counts["fundamentals"] = len(funds)

    pts = [p for p in _kpi_points(rng, now) if p["lab"] in labs]
    for i, p in enumerate(pts, 1):
        unit = UNITS.get(p["metric"])
        db.add(Feature(id=f"smp_ft_{i:04d}", entity=p["lab"], name=p["metric"], value=p["value"],
                       value_json={"basis": p["basis"], "sample": True}, unit=unit, as_of=p["as_of"],
                       available_at=p["available_at"], producer=SRC))
        db.add(LabKpi(id=f"smp_kpi_{i:04d}", lab=p["lab"], metric=p["metric"], value=p["value"], unit=unit,
                      basis=p["basis"], as_of=p["as_of"], available_at=p["available_at"], producer=SRC))
    counts["lab_kpis"] = counts["features"] = len(pts)

    contracts = [c for c in _contracts(db, now) if c.lab in labs]
    db.add_all(contracts)
    counts["lab_compute_contracts"] = len(contracts)

    mbs = [m for m in _benchmarks(now) if m["lab"] in labs]
    db.execute(insert(ModelBenchmark).values(mbs).on_conflict_do_nothing(constraint="uq_model_benchmark"))
    counts["model_benchmarks"] = len(mbs)

    ppl = _people(rng, now, labs, persons)
    db.add_all(ppl["nodes"])
    db.flush()
    db.add_all(ppl["affiliations"])
    db.flush()
    existing = {(p, l) for p, l in db.execute(select(ContributorScore.person_id, ContributorScore.lab_id))}
    scores = [s for s in ppl["scores"] if (s.person_id, s.lab_id) not in existing]
    db.add_all(scores)
    db.flush()
    counts.update(kg_nodes_person=len(ppl["nodes"]), affiliations=len(ppl["affiliations"]),
                  contributor_scores=len(scores))
    return counts
