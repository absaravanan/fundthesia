"""Plane-6 signal products, public facade: trend radar (C9), lab KPI tracker (C10), contract ledger (C10b, in
``contracts``), watch conditions, analogues (I5), catch-up brief (I10), experiment card (I8), watchlists (I15) and the
M6 signals (card-cohort attrition I2, silence I3, hiring intent I4, price–performance frontier vs ``stack.yaml``
I6–I7, talent-flow matrix I14). Numbers come from the pure operators; the sub-modules gather point-in-time inputs and
store results. Nothing here reads the wall clock: every function takes ``as_of``."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from db.base import SessionLocal
from db.data_models import ReadCursor
from db.insight_models import Insight, Product, Watchlist
from db.types import new_id
from services.features import embeddings
from services.features import operators as op
from services.insights.products import cohort, frontier, hiring, kpis, silence, talent, trends
from services.insights.products._common import VISIBLE
from services.insights.products.experiments import experiment_card, log_outcome, open_card  # noqa: F401

KPI_METRICS = kpis.KPI_METRICS
TIER_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


# ---- trend radar (C9) -------------------------------------------------------------------------------------


def radar(db, as_of: datetime, *, z_min: float = 2.0, min_subjects: int = 2,
        insight_types=None, entity_ids=None) -> list[dict[str, Any]]:
    return trends.radar(db, as_of, z_min=z_min, min_subjects=min_subjects,
        insight_types=insight_types, entity_ids=entity_ids)


# ---- lab KPI tracker (C10) + per-insight hook ----------------------------------------------------------------


def update_kpis(db, insight: Insight) -> int:
    """Financing insights with a metric/value or amount become KPI points (``lab_kpis`` + feature store)."""
    return kpis.from_financing(db, insight)


def on_insight(db, insight: Insight) -> dict[str, Any]:
    """Post-insight hook for every type: KPIs (financing), contract ledger (compute_deal), model benchmarks
    (release / open_model / pricing / capability), experiment card (TRIAL verdicts), watch matching."""
    out: dict[str, Any] = {}
    if insight.type == "financing":
        out["kpis"] = kpis.from_financing(db, insight)
    if insight.type == "compute_deal" and insight.available_at is not None:
        from services.insights.products.contracts import sync

        out["contracts"] = sync(db, insight.available_at)["alerts"]
    if insight.type in frontier.MODEL_TYPES:
        out["benchmarks"] = frontier.ingest_insight(db, insight)
    card = open_card(db, insight)
    if card is not None:
        out["experiment_card"] = card.id
    out["watches"] = match_watches(db, insight)
    return out


# ---- watch conditions / follow-ups ------------------------------------------------------------


def match_watches(db, insight: Insight) -> list[str]:
    from services.insights.followups import match

    return [row["follow_up"] for row in match(db, insight)]


# ---- watchlists (I15) -----------------------------------------------------------------------------------


def _get(wl: Any, name: str) -> list:
    if wl is None:
        return []
    return list((wl.get(name) if isinstance(wl, dict) else getattr(wl, name, None)) or [])


def _thesis(x: str) -> str:
    return str(x).split(":", 1)[-1].lower()


def muted_insight(insight, muted) -> bool:
    """Apply generic record mutes while retaining older type/lab/person preference keys."""
    muted = set(muted)
    if insight.type in muted or f"type:{insight.type}" in muted:
        return True
    for entity in insight.entities or []:
        if f"entity:{entity}" in muted or f"lab:{entity}" in muted or f"person:{entity}" in muted:
            return True
        if entity.startswith(("lab:", "person:")) and entity in muted:
            return True
    return False


def watch_hits(wl: Any, insight: Insight) -> int:
    """Number of watchlist matches (entities, tickers on exposure paths, theses touched). A ranking tie-break,
    never a gate: muted types return 0 so they sort last within their tier; nothing is dropped here."""
    if wl is None or muted_insight(insight, _get(wl, "muted_types")):
        return 0
    ents = set(_get(wl, "entities"))
    theses = {_thesis(t) for t in _get(wl, "theses")} | {_thesis(e) for e in ents if str(e).startswith("thesis:")}
    tickers = {str(t).upper() for t in _get(wl, "tickers")}
    hits = len(ents & set(insight.entities or []))
    hits += len(tickers & {str(p.get("ticker") or "").upper() for p in insight.exposure_paths or []})
    hits += len(theses & {_thesis(t.get("thesis")) for t in insight.thesis_impacts or [] if t.get("thesis")})
    return hits


# ---- analogues (I5) -----------------------------------------------------------------------------------


BENCH = ("SPY", "QQQ")


def _returns(db, path: dict[str, Any], event_at: datetime, as_of: datetime) -> dict[str, Any]:
    from services.features import prices

    t = path.get("ticker")
    out: dict[str, Any] = {"ticker": t, "direction": path.get("direction")}
    stock = prices.closes(db, t, as_of) if t else []
    if not stock:
        return {**out, "ar_5d": None, "ar_20d": None, "abstain": "no stored prices"}
    d0 = prices.day0(db, t, event_at)
    if d0 is None:
        return {**out, "ar_5d": None, "ar_20d": None, "abstain": "no session after the event"}
    bench = next((b for b in (prices.closes(db, x, as_of) for x in BENCH) if b), None)
    for h in (5, 20):
        r = op.event_return(stock, bench, d0, h)
        out[f"ar_{h}d"] = r.get("ar")
        out[f"method_{h}d"] = r.get("method") or r.get("abstain")
    out["day0"] = d0.isoformat()
    return out


def analogues(db, insight: Insight, *, k: int = 3, as_of: datetime | None = None) -> list[dict[str, Any]]:
    """The k nearest earlier events (same type first) with the mapped tickers' 5- and 20-day abnormal returns.
    As-of: only prices whose session closed before ``as_of`` (default: the insight's own ``available_at``)."""
    at = as_of or insight.available_at
    if at is None:
        return []
    base = select(Insight).where(Insight.id != insight.id, Insight.available_at < at, Insight.status.in_(VISIBLE),
                                 Insight.type.not_in(("trend", "silence")))
    prior = db.execute(base.where(Insight.type == insight.type)).scalars().all()
    if len(prior) < k:
        prior += db.execute(base.where(Insight.type != insight.type)).scalars().all()
    if not prior:
        return []
    v = embeddings.embed([insight.claim])[0]
    vs = embeddings.embed([p.claim for p in prior])
    scored = sorted(((p, embeddings.cosine(v, np.asarray(e))) for p, e in zip(prior, vs)),
                    key=lambda t: (-(t[0].type == insight.type), -t[1]))[:k]
    out = []
    for p, sim in scored:
        rets = [_returns(db, path, p.available_at, at) for path in (p.exposure_paths or [])[:3]]
        out.append({"insight_id": p.id, "claim": p.claim, "type": p.type, "at": p.available_at.date().isoformat(),
                    "tier": p.tier, "similarity": round(float(sim), 4), "returns": rets,
                    "returns_available": any(r.get("ar_5d") is not None for r in rets)})
    return out


# ---- catch-up brief (I10) ------------------------------------------------------------------------------


def mark_read(db, user_id: str, at: datetime, *, scope: str = "feed") -> datetime:
    """Move the user's read cursor to ``at`` (never backwards)."""
    db.execute(insert(ReadCursor).values(user_id=user_id, scope=scope, read_at=at, updated_at=at)
               .on_conflict_do_update(index_elements=["user_id", "scope"], set_={"read_at": at, "updated_at": at},
                                      where=ReadCursor.read_at < at))
    db.flush()
    return db.execute(select(ReadCursor.read_at).where(ReadCursor.user_id == user_id,
                                                       ReadCursor.scope == scope)).scalar_one()


def read_cursor(db, user_id: str, *, scope: str = "feed") -> datetime | None:
    return db.execute(select(ReadCursor.read_at).where(ReadCursor.user_id == user_id,
                                                       ReadCursor.scope == scope)).scalar()


def catch_up(db, user_id: str, since: datetime | None = None, as_of: datetime | None = None, *,
             default_days: int = 7, limit: int = 10) -> dict[str, Any]:
    """"Since you last looked": ranked delta from ``since`` (else the user's read cursor, else 7 days) to ``as_of``."""
    if as_of is None:
        raise ValueError("catch_up needs as_of (no wall clock in products)")
    cursor = read_cursor(db, user_id)
    start = since or cursor or as_of - timedelta(days=default_days)
    rows = db.execute(select(Insight).where(Insight.available_at > start, Insight.available_at <= as_of,
                                            Insight.status.in_(VISIBLE)).order_by(Insight.available_at)).scalars().all()
    wls = db.execute(select(Watchlist).where(Watchlist.user_id == user_id)).scalars().all()
    muted = {t for w in wls for t in (w.muted_types or [])}
    rows = [r for r in rows if not muted_insight(r, muted)]

    def rank(i: Insight) -> tuple:
        return (TIER_ORDER.get(i.tier, 9), -sum(watch_hits(w, i) for w in wls), -((i.order_key or [0])[0] or 0),
                -i.available_at.timestamp())

    ranked = sorted(rows, key=rank)
    by_tier = Counter(i.tier for i in rows)
    corrections = [i for i in rows if i.change_kind in ("correction", "retraction")]
    top = ranked[:limit]
    days = max(1, round((as_of - start).total_seconds() / 86400))
    tiers = ", ".join(f"{n} {t}" for t, n in sorted(by_tier.items(), key=lambda kv: TIER_ORDER.get(kv[0], 9)))
    para = (f"In the {days} day(s) since you last looked: {len(rows)} insights" + (f" ({tiers})" if rows else "")
            + (f"; {len(corrections)} correction(s)" if corrections else "")
            + (f". Top: {top[0].claim}" if top else ". Nothing new reached the feed."))
    return {"since": start.isoformat(), "as_of": as_of.isoformat(), "cursor": cursor.isoformat() if cursor else None,
            "counts": dict(by_tier), "types": dict(Counter(i.type for i in rows)), "summary": para,
            "corrections": [{"id": i.id, "claim": i.claim, "kind": i.change_kind} for i in corrections],
            "top": [{"id": i.id, "claim": i.claim, "tier": i.tier, "type": i.type, "ev": i.evidence_ids[:2],
                     "watch_hits": sum(watch_hits(w, i) for w in wls)} for i in top]}


# ---- the M6 signals ------------------------------------------------------------------------------


def silence_signals(db, as_of: datetime) -> list[dict[str, Any]]:
    return silence.signals(db, as_of)


def hiring_signals(db, lab_id: str, as_of: datetime) -> dict[str, Any]:
    return hiring.hiring_signals(db, lab_id, as_of)


def cohort_attrition(db, lab_id: str, as_of: datetime) -> dict[str, Any]:
    """Consecutive-card diffs (I2) plus, per card, the share of its cohort no longer at the lab as of the date."""
    from db.kg_models import Node
    from services.kg.register import members_as_of

    pairs = [{k: v for k, v in p.items() if not k.startswith("_")} for p in cohort.attrition(db, lab_id, as_of)]
    cards: dict[str, list[str]] = {}
    for n in db.execute(select(Node).where(Node.kind == "person")).scalars():
        for card in (n.attrs or {}).get("card_contributor_of", []):
            if card.startswith(lab_id):
                cards.setdefault(card, []).append(n.id)
    still = {a.person_id for a in members_as_of(db, lab_id, as_of)}
    return {"pairs": pairs, "cards": op.card_cohort_attrition(cards, still)}


def talent_matrix(db, since: datetime, as_of: datetime) -> dict[str, dict[str, int]]:
    return talent.talent_matrix(db, since, as_of)


def talent_flow(db, since: datetime, as_of: datetime) -> dict[str, Any]:
    return talent.talent_flow(db, since, as_of)


def frontier_vs_stack(models: list[dict[str, Any]], stack: list[str]) -> dict[str, Any]:
    pts = op.price_performance_frontier(models)
    ours = [m for m in pts if m.get("id") in stack]
    better = [m for m in pts if m["on_frontier"] and m.get("id") not in stack and any(op.dominates(m, o) for o in ours)]
    return {"frontier": [m for m in pts if m["on_frontier"]], "stack": ours, "beats_stack": better}


def frontier_snapshot(db, as_of: datetime) -> dict[str, Any]:
    """Price–performance frontier on the stack's primary benchmark, as of a date (radar API)."""
    return frontier.snapshot(db, as_of)


def store_product(kind: str, key: str, title: str, body: str, data: dict[str, Any], *, audience: str | None = None,
                  period: str | None = None) -> str:
    with SessionLocal() as db:
        p = Product(id=new_id("prd"), kind=kind, key=key, audience=audience, period=period, title=title, body=body,
                    sections=data, status="published")
        db.add(p)
        db.commit()
        return p.id
