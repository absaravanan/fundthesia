"""Trend radar (FEATURES C9, ARCHITECTURE §4.8): novelty-weighted weekly counts per (theme × subject); fires when the
4-week sum has z ≥ 2 against the 12-week baseline and ≥ 2 subjects are involved; persists ``Insight(type=trend)``.

As-of correct: only insights with ``available_at <= as_of`` count; no wall clock anywhere."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.insight_models import Insight, Product
from db.types import new_id
from services.features import operators as op
from services.insights.products._common import VISIBLE, emit_insight, put_evidence, theme_map


def default_audience(db):
    from services.workspaces.runtime import resolved_settings
    return resolved_settings(db)["default_audience"]


RECENT, BASELINE = 4, 12
DERIVED = ("trend", "silence")  # signals never feed the radar (no self-reference)


def weight(ins: Insight) -> float:
    """Novelty weighting: a novel item counts 1.0, a near-repeat 0.5."""
    nov = (ins.features or {}).get("novelty")
    try:
        nov = float(nov)
    except (TypeError, ValueError):
        nov = 0.5
    return round(0.5 + 0.5 * min(1.0, max(0.0, nov)), 4)


def grid(db: Session, as_of: datetime, *, insight_types=None, entity_ids=None) -> dict[str, Any]:
    """weekly[key] = novelty-weighted counts over RECENT+BASELINE weeks; subjects[key][subject] = recent-window count."""
    weeks = op.weekly_windows(as_of, RECENT + BASELINE)
    rows = db.execute(select(Insight).where(Insight.available_at > weeks[0][0], Insight.available_at <= as_of,
                                            Insight.status.in_(VISIBLE), Insight.type.not_in(DERIVED))).scalars().all()
    if insight_types is not None:
        rows = [row for row in rows if row.type in insight_types]
    if entity_ids is not None:
        rows = [row for row in rows if entity_ids.intersection(row.entities or [])]
    recent_lo = weeks[-RECENT][0]
    weekly: dict[str, list[float]] = defaultdict(lambda: [0.0] * len(weeks))
    subjects: dict[str, Counter] = defaultdict(Counter)
    members: dict[str, list[Insight]] = defaultdict(list)
    for ins in rows:
        wi = next(i for i, (lo, hi) in enumerate(weeks) if lo < ins.available_at <= hi)
        for key in dict.fromkeys([ins.type, *(ins.themes or [])]):
            weekly[key][wi] += weight(ins)
            if ins.available_at > recent_lo:
                members[key].append(ins)
                for e in ins.entities or []:
                    subjects[key][e] += 1
    return {"weeks": [hi.date().isoformat() for _, hi in weeks], "weekly": dict(weekly),
            "entities": {k: dict(v) for k, v in subjects.items()}, "members": members}


def radar(db: Session, as_of: datetime, *, z_min: float = 2.0, min_subjects: int = 2,
        insight_types=None, entity_ids=None) -> list[dict[str, Any]]:
    g = grid(db, as_of, insight_types=insight_types, entity_ids=entity_ids)
    out = []
    for key, counts in g["weekly"].items():
        z = op.window_trend_z(counts, recent=RECENT, baseline=BASELINE)
        subjects = g["entities"].get(key, {})
        if z is not None and z >= z_min and len(subjects) >= min_subjects:
            out.append({"theme": key, "z": z, "weekly": [round(c, 3) for c in counts], "entities": sorted(subjects),
                        "entity_counts": subjects, "recent_sum": round(sum(counts[-RECENT:]), 3),
                        "insight_ids": [i.id for i in g["members"][key]][:20]})
    return sorted(out, key=lambda r: -r["z"])


def _paths(theme: str, members: list[Insight]) -> list[dict[str, Any]]:
    c: Counter = Counter()
    ex: dict[tuple, dict] = {}
    for t in theme_map().get(theme) or []:
        k = (t["ticker"], t["direction"])
        c[k] += 2
        ex[k] = {"ticker": t["ticker"], "direction": t["direction"], "path": f"theme:{theme} → {t['ticker']}",
                 "note": t.get("note")}
    for ins in members:
        for p in ins.exposure_paths or []:
            k = (p.get("ticker"), p.get("direction"))
            if k[0]:
                c[k] += 1
                ex.setdefault(k, {**p})
    return [ex[k] for k, _ in c.most_common(6)]


def emergent_section(db: Session, as_of: datetime, *, run_id: str | None = None) -> dict[str, Any]:
    """The "Emergent topics" product section; a failure here never blocks the theme radar."""
    from services.insights.products import emergent_topics

    try:
        with db.begin_nested():
            return emergent_topics.detect(db, as_of, run_id=run_id)
    except Exception as exc:  # noqa: BLE001 - additive section: report the gap instead of failing the weekly job
        return {"title": emergent_topics.SECTION_TITLE, "note": emergent_topics.SECTION_NOTE, "topics": [],
                "unavailable": type(exc).__name__}


def run(db: Session, as_of: datetime, *, z_min: float = 2.0, min_subjects: int = 2, run_id: str | None = None
        ) -> dict[str, Any]:
    """Weekly job: persist one ``Insight(type=trend)`` per fired theme for this ISO week, plus a radar product.

    The product also carries an "Emergent topics" section (trending among tracked labs and people)."""
    fired = radar(db, as_of, z_min=z_min, min_subjects=min_subjects)
    g = grid(db, as_of)
    year, week, _ = as_of.isocalendar()
    created = []
    for t in fired:
        members = g["members"][t["theme"]]
        ev_in = [e for m in members for e in (m.evidence_ids or [])[:1]][:10]
        ev = put_evidence(db, producer="code:trend_radar", available_at=as_of, inputs=ev_in,
                          value={"theme": t["theme"], "z": t["z"], "weekly": t["weekly"], "entities": t["entity_counts"],
                                 "as_of": as_of.isoformat()})
        n_subjects = len(t["entities"])
        claim = (f"Theme '{t['theme']}': {t['recent_sum']:g} novelty-weighted items from {n_subjects} subjects in "
                 f"{RECENT} weeks (z={t['z']:.1f} vs {BASELINE}-week baseline): {', '.join(t['entities'][:5])}.")
        ins, new = emit_insight(
            db, key=(t["theme"], f"{year}W{week:02d}"), type="trend", claim=claim, entities=t["entities"],
            available_at=as_of, evidence_ids=[ev, *ev_in], status="verified",
            tier="medium" if t["z"] >= 3 and n_subjects >= 3 else "low", themes=[t["theme"]],
            exposure_paths=_paths(t["theme"], members),
            features={"trend": {k: t[k] for k in ("z", "weekly", "entity_counts", "recent_sum")},
                      "member_insights": t["insight_ids"], "run_id": run_id})
        if new:
            created.append(ins.id)
    emergent = emergent_section(db, as_of, run_id=run_id)
    emergent_lines = [f"- {t['label']}: z={t['z']:.2f}, items this week={t['latest_count']}, labs={', '.join(t['labs'])}"
                      for t in emergent.get("topics", [])]
    prod = Product(id=new_id("prd"), kind="radar", key="trends", audience=default_audience(db), period=f"{year}W{week:02d}",
                   title=f"Trend radar {year}W{week:02d}", body=("\n".join(
                       f"- {t['theme']}: z={t['z']:.2f}, subjects={', '.join(t['entities'])}" for t in fired) or
                   "No theme crossed z ≥ 2 with ≥ 2 subjects.") + (
                       f"\n\n{emergent['title']}\n" + "\n".join(emergent_lines) if emergent_lines else ""),
                   sections={"fired": [{k: v for k, v in t.items() if k != "insight_ids"} for t in fired],
                             "grid": {"weeks": g["weeks"], "entities": g["entities"]},
                             "emergent_topics": emergent},
                   insight_ids=created, status="published", run_id=run_id, writer="code", published_at=as_of)
    db.add(prod)
    db.flush()
    return {"fired": len(fired), "created": created, "product_id": prod.id, "emergent": len(emergent.get("topics", []))}
