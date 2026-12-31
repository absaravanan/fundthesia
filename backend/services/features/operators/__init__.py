"""Compute operators: pure functions, no I/O (FinRobot rule). Tools and workflow steps fetch data and call these.

Returns, factors, statistics, trend z, novelty and the M6 signals (card-cohort attrition, silence, hiring-intent
themes, price–performance frontier, talent-flow matrix) live here so every caller gets identical numbers.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np


def returns(closes: Sequence[float]) -> np.ndarray:
    c = np.asarray(closes, dtype=float)
    return c[1:] / c[:-1] - 1 if len(c) > 1 else np.array([])


def align(a: list[tuple[date, float]], b: list[tuple[date, float]]) -> tuple[list[date], np.ndarray, np.ndarray]:
    db, da = dict(b), dict(a)
    days = [d for d, _ in a if d in db]
    return days, np.array([da[d] for d in days]), np.array([db[d] for d in days])


def abnormal_return(stock: list[tuple[date, float]], bench: list[tuple[date, float]], event_day: date,
                    window: tuple[int, int] = (0, 1), estimation: int = 120) -> dict[str, Any]:
    """Market-model AR: alpha/beta on the estimation window ending 10 sessions before day 0; CAR over the window."""
    days, s, b = align(stock, bench)
    if len(days) < 30:
        return {"abstain": "fewer than 30 aligned sessions"}
    if not (np.isfinite(s).all() and np.isfinite(b).all()) or (s <= 0).any() or (b <= 0).any():
        return {'abstain': 'nonpositive or nonfinite aligned price observations'}
    rs, rb = s[1:] / s[:-1] - 1, b[1:] / b[:-1] - 1
    rdays = days[1:]
    idx0 = next((i for i, d in enumerate(rdays) if d >= event_day), None)
    if idx0 is None:
        return {"abstain": "event day after the last visible session"}
    est_lo, est_hi = max(0, idx0 - estimation - 10), max(0, idx0 - 10)
    if est_hi - est_lo < 20:
        return {"abstain": "estimation window too short"}
    if np.ptp(rb[est_lo:est_hi]) < 1e-12:
        return {'abstain': 'benchmark estimation returns have no usable variation'}
    beta, alpha = np.polyfit(rb[est_lo:est_hi], rs[est_lo:est_hi], 1)
    resid = rs[est_lo:est_hi] - (alpha + beta * rb[est_lo:est_hi])
    sigma = float(np.std(resid, ddof=2))
    lo, hi = idx0 + window[0], idx0 + window[1]
    if hi >= len(rs):
        return {"abstain": "event window extends past the visible data"}
    ar = rs[lo:hi + 1] - (alpha + beta * rb[lo:hi + 1])
    car = float(ar.sum())
    n = hi - lo + 1
    return {"car": round(car, 6), "t_stat": round(car / (sigma * math.sqrt(n)), 3) if sigma else None,
            "alpha": round(float(alpha), 6), "beta": round(float(beta), 4), "sigma_daily": round(sigma, 6),
            "window": list(window), "day0": rdays[idx0].isoformat(), "n_estimation": est_hi - est_lo}


def volatility(closes: Sequence[float], window: int = 20, annualise: bool = True) -> float | None:
    r = returns(closes)[-window:]
    if len(r) < max(5, window // 2):
        return None
    v = float(np.std(r, ddof=1))
    return round(v * math.sqrt(252) if annualise else v, 6)


def scaled_forward_return(ar_h: float, sigma20: float) -> float | None:
    """Settlement label S_h = AR_h / σ20,t (strictly forward; σ from the 20 sessions before t)."""
    return round(ar_h / sigma20, 4) if sigma20 else None


def bucket(s: float | None, edges: Sequence[float] = (-1.0, -0.25, 0.25, 1.0)) -> str | None:
    if s is None:
        return None
    labels = ["strong_down", "down", "flat", "up", "strong_up"]
    for i, e in enumerate(edges):
        if s < e:
            return labels[i]
    return labels[-1]


def factor_exposure(y: Sequence[float], factors: dict[str, Sequence[float]]) -> dict[str, Any]:
    names = list(factors)
    Y = np.asarray(y, float)
    if len(Y) < len(names) + 10:
        return {"abstain": "too few observations"}
    X = np.column_stack([np.ones(len(Y))] + [np.asarray(factors[n], float) for n in names])
    coef, *_ = np.linalg.lstsq(X, Y, rcond=None)
    pred = X @ coef
    ss_res, ss_tot = float(((Y - pred) ** 2).sum()), float(((Y - Y.mean()) ** 2).sum())
    return {"alpha": round(float(coef[0]), 6), "betas": {n: round(float(c), 4) for n, c in zip(names, coef[1:])},
            "r2": round(1 - ss_res / ss_tot, 4) if ss_tot else None, "n": len(Y)}


def correlation(series: dict[str, Sequence[float]]) -> dict[str, dict[str, float]]:
    names = list(series)
    m = np.corrcoef(np.vstack([np.asarray(series[n], float) for n in names]))
    return {a: {b: round(float(m[i, j]), 4) for j, b in enumerate(names)} for i, a in enumerate(names)}


def book_attribution(weights: dict[str, float], period_returns: dict[str, float], bench_return: float | None) -> dict[str, Any]:
    contrib = {t: round(w * period_returns[t], 6) for t, w in weights.items() if t in period_returns}
    total = sum(contrib.values())
    covered = sum(w for t, w in weights.items() if t in period_returns)
    return {"contributions": dict(sorted(contrib.items(), key=lambda kv: -abs(kv[1]))), "book_return": round(total, 6),
            "active_return": round(total - bench_return * covered, 6) if bench_return is not None else None,
            "covered_weight": round(covered, 6), "method": "snapshot_weight_times_price_return",
            "missing_prices": sorted(set(weights) - set(period_returns))}


def exposure_by_theme(weights: dict[str, float], ticker_themes: dict[str, list[str]]) -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for t, w in weights.items():
        for th in ticker_themes.get(t, ["unmapped"]):
            out[th] += w
    return {k: round(v, 4) for k, v in sorted(out.items(), key=lambda kv: -kv[1])}


def kpi_delta(reported: float, estimate: float) -> dict[str, Any]:
    return {"delta": round(reported - estimate, 6),
            "delta_pct": round(100 * (reported / estimate - 1), 3) if estimate else None,
            "direction": "beat" if reported > estimate else "miss" if reported < estimate else "inline"}


def describe(values: Sequence[float]) -> dict[str, float]:
    v = np.asarray(values, float)
    return {"n": int(len(v)), "mean": round(float(v.mean()), 6),
            "std": round(float(v.std(ddof=1)), 6) if len(v) > 1 else 0.0, "min": float(v.min()),
            "median": float(np.median(v)), "max": float(v.max())}


def spearman(a: Sequence[float], b: Sequence[float]) -> float:
    ra = np.argsort(np.argsort(a)).astype(float)
    rb = np.argsort(np.argsort(b)).astype(float)
    return round(float(np.corrcoef(ra, rb)[0, 1]), 4)


def kendall_tau(rank_a: Sequence[Any], rank_b: Sequence[Any]) -> float:
    pos = {x: i for i, x in enumerate(rank_b)}
    items = [x for x in rank_a if x in pos]
    n, s = len(items), 0
    for i in range(n):
        for j in range(i + 1, n):
            s += 1 if pos[items[i]] < pos[items[j]] else -1
    return round(s / (n * (n - 1) / 2), 4) if n > 1 else 1.0


def permutation_test(a: Sequence[float], b: Sequence[float], n: int = 2000, seed: int = 7) -> dict[str, float]:
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, float), np.asarray(b, float)
    obs = float(a.mean() - b.mean())
    pool = np.concatenate([a, b])
    hits = 0
    for _ in range(n):
        rng.shuffle(pool)
        if abs(pool[: len(a)].mean() - pool[len(a):].mean()) >= abs(obs):
            hits += 1
    return {"diff": round(obs, 6), "p_value": round((hits + 1) / (n + 1), 4)}


def regress(y: Sequence[float], x: Sequence[float]) -> dict[str, float]:
    slope, intercept = np.polyfit(np.asarray(x, float), np.asarray(y, float), 1)
    return {"slope": round(float(slope), 6), "intercept": round(float(intercept), 6)}


def bootstrap_ci(values: Sequence[float], stat=np.mean, n: int = 2000, alpha: float = 0.05, seed: int = 11
                 ) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    v = np.asarray(values, float)
    boots = [float(stat(rng.choice(v, size=len(v), replace=True))) for _ in range(n)]
    return round(float(np.quantile(boots, alpha / 2)), 6), round(float(np.quantile(boots, 1 - alpha / 2)), 6)


def brier(probs: Sequence[float], outcomes: Sequence[int]) -> float:
    p, o = np.asarray(probs, float), np.asarray(outcomes, float)
    return round(float(((p - o) ** 2).mean()), 6)


def reliability(probs: Sequence[float], outcomes: Sequence[int], bins: int = 5) -> list[dict[str, float]]:
    p, o = np.asarray(probs, float), np.asarray(outcomes, float)
    out = []
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        m = (p >= lo) & ((p < hi) if i < bins - 1 else (p <= hi))
        if m.any():
            out.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": int(m.sum()), "mean_p": round(float(p[m].mean()), 4),
                        "hit_rate": round(float(o[m].mean()), 4)})
    return out


def reweight(t_stat: float, n: int, *, min_n: int = 20) -> float:
    """clamp(1 + 0.25·t, 0.25, 2.0); 1.0 below the minimum sample (plan M8)."""
    if n < min_n:
        return 1.0
    return round(min(2.0, max(0.25, 1 + 0.25 * t_stat)), 4)


def trend_z(weekly_counts: Sequence[float]) -> float | None:
    """z of the latest week against the previous ≤ 12 (radar: z ≥ 2 over 12 weeks)."""
    c = np.asarray(weekly_counts, float)
    if len(c) < 6:
        return None
    hist, last = c[:-1][-12:], c[-1]
    sd = float(hist.std(ddof=1)) if len(hist) > 1 else 0.0
    if sd == 0.0:
        return None if last == float(hist.mean()) else 9.99
    return round((last - float(hist.mean())) / sd, 3)


def corroboration(hosts: Iterable[str]) -> int:
    return len({h for h in hosts if h})


def card_cohort_attrition(card_contributors: dict[str, list[str]], still_at_lab: set[str]) -> dict[str, Any]:
    """Share of each card's contributor cohort who have since left the lab (AlphaFold2: 13 of 29)."""
    out = {}
    for card, people in card_contributors.items():
        left = [p for p in people if p not in still_at_lab]
        out[card] = {"cohort": len(people), "left": len(left),
                     "attrition": round(len(left) / len(people), 3) if people else None}
    return out


def silence(last_seen: dict[str, datetime], expected_days: dict[str, float], as_of: datetime,
            factor: float = 3.0) -> list[dict[str, Any]]:
    """Entities or channels quiet for more than factor × their usual cadence (a signal and an ops event)."""
    out = []
    for k, ts in last_seen.items():
        exp = expected_days.get(k, 14.0)
        gap = (as_of - ts).total_seconds() / 86400
        if gap > factor * exp:
            out.append({"key": k, "days_quiet": round(gap, 1), "expected_days": exp, "ratio": round(gap / exp, 2)})
    return sorted(out, key=lambda r: -r["ratio"])


THEME_WORDS = {
    "inference": ["inference", "serving", "latency"], "chips": ["asic", "silicon", "chip", "tpu", "kernel"],
    "datacenter": ["data center", "datacenter", "facilities", "power", "energy"],
    "agents": ["agent", "agentic", "computer use", "tool use"], "safety": ["safety", "alignment", "red team", "policy"],
    "enterprise": ["enterprise", "go-to-market", "account executive", "solutions"],
    "robotics": ["robot", "embodied"], "finance": ["finance", "accounting", "treasury", "ipo", "investor relations"],
    "on_device": ["on-device", "on device", "edge ai", "mobile ml", "npu"],
}


def hiring_intent(titles: Iterable[str]) -> dict[str, int]:
    c: Counter[str] = Counter()
    for t in titles:
        low = (t or "").lower()
        for theme, words in THEME_WORDS.items():
            if any(w in low for w in words):
                c[theme] += 1
    return dict(c.most_common())


def price_performance_frontier(models: list[dict[str, Any]], *, quality: str = "score",
                               cost: str = "usd_per_mtok") -> list[dict[str, Any]]:
    """Pareto frontier: a model is on it when no other model is both at least as good and at most as expensive."""
    pts = [m for m in models if m.get(quality) is not None and m.get(cost) is not None]
    out = []
    for m in pts:
        dominated = any(o[quality] >= m[quality] and o[cost] <= m[cost] and (o[quality] > m[quality] or o[cost] < m[cost])
                        for o in pts if o is not m)
        out.append({**m, "on_frontier": not dominated})
    return sorted(out, key=lambda m: m[cost])


def talent_flow(moves: Iterable[tuple[str, str]]) -> dict[str, dict[str, int]]:
    mat: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for a, b in moves:
        mat[a][b] += 1
    return {a: dict(v) for a, v in mat.items()}


def model_compare(a: dict[str, Any], b: dict[str, Any], metrics: Sequence[str]) -> dict[str, Any]:
    rows = {}
    for m in metrics:
        va, vb = a.get(m), b.get(m)
        num = isinstance(va, (int, float)) and isinstance(vb, (int, float))
        rows[m] = {"a": va, "b": vb, "delta": round(vb - va, 6) if num else None}
    return rows


def weekly_windows(as_of: datetime, n: int) -> list[tuple[datetime, datetime]]:
    return [(as_of - timedelta(weeks=i + 1), as_of - timedelta(weeks=i)) for i in reversed(range(n))]


# ---- plane-6 signal operators (C9, C10b, I2–I5, I7, I14) ----------------------------------------------------


def window_trend_z(weekly: Sequence[float], *, recent: int = 4, baseline: int = 12) -> float | None:
    """z of the latest ``recent``-week sum against the ``baseline`` weeks before it (ARCHITECTURE §4.8).

    The baseline sd is floored at the Poisson sd of its mean, so a theme that was silent and then fires
    gets a large finite z rather than infinity, and one stray item over a zero baseline does not fire."""
    w = np.asarray(weekly, float)
    if len(w) < recent + max(4, baseline // 2):
        return None
    last, hist = w[-recent:], w[:-recent][-baseline:]
    mu = float(hist.mean())
    sd = max(float(hist.std(ddof=1)) if len(hist) > 1 else 0.0, math.sqrt(max(mu, 0.25)))
    return round((float(last.sum()) - recent * mu) / (sd * math.sqrt(recent)), 3)


def gap_silence(timestamps: Sequence[datetime], as_of: datetime, *, k: float = 3.0, min_events: int = 5
                ) -> dict[str, Any] | None:
    """Quiet for more than k × the entity's own median gap (REVIEW I3). None when not silent or too few events."""
    ts = sorted(t for t in timestamps if t <= as_of)
    if len(ts) < min_events:
        return None
    gaps = [(b - a).total_seconds() / 86400 for a, b in zip(ts, ts[1:])]
    med = max(float(np.median(gaps)), 0.5)
    quiet = (as_of - ts[-1]).total_seconds() / 86400
    if quiet <= k * med:
        return None
    return {"median_gap_days": round(med, 2), "days_quiet": round(quiet, 1), "ratio": round(quiet / med, 2),
            "events": len(ts), "last_seen": ts[-1].isoformat()}


def hiring_shift(n_recent: int, n_prior: int, *, recent_days: int = 30, prior_days: int = 90, min_count: int = 3,
                 min_ratio: float = 2.0) -> dict[str, Any]:
    """30-day theme count against the 90-day baseline before it (REVIEW I4), Laplace-smoothed ratio."""
    base = n_prior * recent_days / prior_days
    ratio = (n_recent + 1) / (base + 1)
    return {"recent": n_recent, "baseline_per_window": round(base, 2), "ratio": round(ratio, 2),
            "rising": n_recent >= min_count and ratio >= min_ratio}


def event_return(stock: list[tuple[date, float]], bench: list[tuple[date, float]] | None, day0: date,
                 horizon: int) -> dict[str, Any]:
    """Abnormal return over ``horizon`` sessions from day 0: market model when ≥ 30 aligned sessions, else
    market-adjusted (stock − bench), else raw. Abstains when the window is not fully visible."""
    if bench:
        try:
            with np.errstate(all="ignore"):
                mm = abnormal_return(stock, bench, day0, window=(0, horizon - 1))
        except (np.linalg.LinAlgError, ValueError, FloatingPointError):
            mm = {"abstain": "market model did not fit"}
        if "car" in mm and math.isfinite(mm["car"]):
            return {"ar": mm["car"], "method": "market_model", "t_stat": mm["t_stat"]}
    days = [d for d, _ in stock]
    i0 = next((i for i, d in enumerate(days) if d >= day0), None)
    if i0 is None or i0 == 0 or i0 + horizon - 1 >= len(stock):
        return {"abstain": "window not visible"}
    s0, s1 = stock[i0 - 1][1], stock[i0 + horizon - 1][1]
    r = s1 / s0 - 1
    if bench:
        b = dict(bench)
        d0, d1 = days[i0 - 1], days[i0 + horizon - 1]
        if d0 in b and d1 in b:
            return {"ar": round(r - (b[d1] / b[d0] - 1), 6), "method": "market_adjusted"}
    return {"ar": round(r, 6), "method": "raw"}


CONTRACT_FIELDS = ("capacity_mw", "usd", "usd_per_mw", "term_years", "prepaid_share", "site", "power_status",
                   "start_date")


def contract_change(prev: dict[str, Any] | None, new: dict[str, Any], *, declared: str | None = None,
                    rel_tol: float = 0.02) -> tuple[str, dict[str, Any]]:
    """Status of a new observation of a lab ↔ counterparty contract against the previous one (C10b).

    Declared ``cancelled`` / ``delayed`` / ``completed`` win; a later start date is a delay; any other material
    field difference is ``changed``; nothing different is ``unchanged``."""
    if prev is None:
        return ("cancelled" if declared == "cancelled" else "new"), {}
    changes: dict[str, Any] = {}
    for f in CONTRACT_FIELDS:
        a, b = prev.get(f), new.get(f)
        if b is None or a == b:
            continue
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and a and abs(b / a - 1) <= rel_tol:
            continue
        changes[f] = {"before": a, "after": b}
    if declared in ("cancelled", "delayed", "completed") and declared != prev.get("status"):
        return declared, changes
    if "start_date" in changes and changes["start_date"]["before"] and \
            str(changes["start_date"]["after"]) > str(changes["start_date"]["before"]):
        return "delayed", changes
    if declared == "delayed" and "start_date" in changes:
        return "delayed", changes
    return ("changed" if changes else "unchanged"), changes


def cohort_diff(prev: Iterable[str], nxt: Iterable[str]) -> dict[str, Any]:
    """Contributors of card N absent from card N+1 (REVIEW I2)."""
    a, b = list(dict.fromkeys(prev)), set(nxt)
    absent = [p for p in a if p not in b]
    return {"cohort": len(a), "absent": absent, "retained": len(a) - len(absent),
            "attrition": round(len(absent) / len(a), 3) if a else None}


def quarter(d: datetime | date) -> str:
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def talent_flow_quarterly(moves: Iterable[tuple[str, str, datetime]]) -> dict[str, Any]:
    """Per quarter: lab → lab matrix and net flow per org (in − out) (REVIEW I14)."""
    out: dict[str, dict[str, Any]] = {}
    for a, b, at in moves:
        q = out.setdefault(quarter(at), {"matrix": defaultdict(lambda: defaultdict(int)), "net": defaultdict(int)})
        q["matrix"][a][b] += 1
        q["net"][a] -= 1
        q["net"][b] += 1
    return {k: {"matrix": {a: dict(v) for a, v in q["matrix"].items()},
                "net": dict(sorted(q["net"].items(), key=lambda kv: kv[1]))} for k, q in sorted(out.items())}


def group_departures(departures: list[dict[str, Any]], coauthors: dict[str, set[str]], *,
                     window_days: int = 60, min_size: int = 2) -> list[dict[str, Any]]:
    """Co-author groups that leave the same org within ``window_days`` (connected components over co-authorship)."""
    by_org: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in departures:
        by_org[d["from"]].append(d)
    groups = []
    for org, ds in by_org.items():
        ids = {d["person"]: d for d in ds}
        seen: set[str] = set()
        for p in ids:
            if p in seen:
                continue
            comp, stack = [], [p]
            while stack:
                x = stack.pop()
                if x in seen:
                    continue
                seen.add(x)
                comp.append(x)
                for y in coauthors.get(x, set()):
                    if y in ids and y not in seen and \
                            abs((ids[y]["at"] - ids[x]["at"]).total_seconds()) <= window_days * 86400:
                        stack.append(y)
            if len(comp) >= min_size:
                dests = Counter(ids[c]["to"] for c in comp)
                groups.append({"from": org, "people": sorted(comp), "size": len(comp),
                               "to": dict(dests.most_common()),
                               "first": min(ids[c]["at"] for c in comp).isoformat(),
                               "last": max(ids[c]["at"] for c in comp).isoformat()})
    return sorted(groups, key=lambda g: -g["size"])


def blended_price(usd_in: float | None, usd_out: float | None, w_in: float = 3.0, w_out: float = 1.0
                  ) -> float | None:
    if usd_in is None and usd_out is None:
        return None
    if usd_in is None or usd_out is None:
        return round(float(usd_in if usd_in is not None else usd_out), 6)
    return round((w_in * usd_in + w_out * usd_out) / (w_in + w_out), 6)


def dominates(a: dict[str, Any], b: dict[str, Any], *, quality: str = "score", cost: str = "usd_per_mtok") -> bool:
    """a is at least as good and at most as expensive as b, and strictly better on one."""
    if None in (a.get(quality), a.get(cost), b.get(quality), b.get(cost)):
        return False
    return a[quality] >= b[quality] and a[cost] <= b[cost] and (a[quality] > b[quality] or a[cost] < b[cost])
