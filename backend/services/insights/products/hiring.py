"""Hiring-intent decoder (REVIEW_V4 I4): job postings tagged with capability themes; 30-day theme counts per lab
against the 90-day baseline before them; rising themes routed through the theme map (``exposure/_themes.yaml``)
and the lab's own exposure edges to tickers with a direction. Emits ``hiring_shift`` insights."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.platform_models import SourceItem
from services.features import operators as op
from services.insights.products._common import emit_insight, put_evidence, theme_map

RECENT, PRIOR = 30, 90


def _themes(title: str) -> list[str]:
    return list(op.hiring_intent([title]))


def postings(db: Session, lab: str, as_of: datetime, days: int) -> list[SourceItem]:
    rows = list(db.execute(select(SourceItem).where(
        SourceItem.kind == "job_posted", SourceItem.entities.contains([lab]), SourceItem.available_at <= as_of,
        SourceItem.available_at > as_of - timedelta(days=days))).scalars())
    # A role reposted via another board/source is the same opening, not new hiring intent.
    unique = {}
    for item in sorted(rows, key=lambda r: r.available_at):
        meta = item.meta or {}
        identity = meta.get("requisition_id") or meta.get("job_id") or (
            (item.title or "").strip().casefold(), str(meta.get("location", "")).strip().casefold())
        unique.setdefault(str(identity), item)
    return list(unique.values())


def tickers_for(db: Session, lab: str, theme: str, as_of: datetime) -> list[dict[str, Any]]:
    out = [{"ticker": t["ticker"], "direction": t["direction"], "path": f"{lab} hiring:{theme} → {t['ticker']}",
            "note": t.get("note"), "edge_type": "theme"} for t in theme_map().get(theme) or []]
    if theme == "finance":  # IPO / treasury build-out: the lab's investors and parents
        from services.kg.queries import exposure_paths

        out += [{**p, "path": f"{lab} hiring:finance → {p['ticker']}"} for p in exposure_paths(db, lab, as_of)
                if p.get("direction") in ("investor", "long")]
    return out


def intent(db: Session, lab: str, as_of: datetime) -> list[dict[str, Any]]:
    cut = as_of - timedelta(days=RECENT)
    recent: dict[str, list[SourceItem]] = {}
    prior: dict[str, int] = {}
    for item in postings(db, lab, as_of, RECENT + PRIOR):
        for th in _themes(item.title or ""):
            if item.available_at > cut:
                recent.setdefault(th, []).append(item)
            else:
                prior[th] = prior.get(th, 0) + 1
    out = []
    for th in sorted(set(recent) | set(prior)):
        s = op.hiring_shift(len(recent.get(th, [])), prior.get(th, 0), recent_days=RECENT, prior_days=PRIOR)
        out.append({"theme": th, **s, "tickers": tickers_for(db, lab, th, as_of) if s["rising"] else [],
                    "item_ids": [i.item_id for i in recent.get(th, [])][:20]})
    return sorted(out, key=lambda r: (-r["rising"], -r["ratio"]))


def hiring_signals(db: Session, lab_id: str, as_of: datetime) -> dict[str, Any]:
    titles = [i.title for i in postings(db, lab_id, as_of, 60)]
    return {"lab": lab_id, "postings": len(titles), "themes": op.hiring_intent(titles), "intent": intent(db, lab_id, as_of)}


def _posting_evidence(db: Session, evidence, item_id: str) -> str:
    """Cite a posting by its title: a verbatim quote when the body contains it, else the title as a recorded field
    (job boards often return the title outside the body text, and a quote must match the pinned text)."""
    from services.verify.quotes import normalise

    item = db.get(SourceItem, item_id)
    title = (item.title if item else None) or "job posting"
    if item is not None and normalise(title) in normalise(item.text or ""):
        return evidence.put(db, kind="quote", value=title, source_item_id=item_id, producer="code:hiring_intent").id
    return evidence.put(db, kind="tool_result", value={"field": "title", "title": title}, source_item_id=item_id,
                        producer="code:hiring_intent").id


def run(db: Session, as_of: datetime, labs: list[str]) -> list[str]:
    """Weekly job: one ``hiring_shift`` insight per (lab, rising theme, ISO week)."""
    from services.evidence import store as evidence

    year, week, _ = as_of.isocalendar()
    created = []
    for lab in labs:
        for r in intent(db, lab, as_of):
            if not r["rising"]:
                continue
            evs = [_posting_evidence(db, evidence, i) for i in r["item_ids"][:5]]
            ev = put_evidence(db, producer="code:hiring_intent", available_at=as_of, inputs=evs,
                              value={k: v for k, v in r.items() if k != "tickers"} | {"lab": lab, "window_days": RECENT})
            ticks = ", ".join(f"{t['ticker']} {'+' if t['direction'] in ('long', 'investor', 'supplier') else '−'}"
                              for t in r["tickers"][:4])
            claim = (f"{lab} opened {r['recent']} '{r['theme']}' roles in {RECENT} days vs a baseline of "
                     f"{r['baseline_per_window']:g} per {RECENT} days ({r['ratio']:g}×)" + (f" → {ticks}" if ticks else "")
                     + ".")
            ins, new = emit_insight(
                db, key=(lab, r["theme"], f"{year}W{week:02d}"), type="hiring_shift", claim=claim, entities=[lab],
                available_at=as_of, evidence_ids=[ev, *evs], status="verified",
                tier="medium" if r["ratio"] >= 3 and r["recent"] >= 5 and r["tickers"] else "low", themes=[r["theme"]],
                exposure_paths=r["tickers"][:6],
                features={"type_fields": {"theme": r["theme"], "count": r["recent"]}, "hiring": r,
                          "source_tier": "official"})
            if new:
                created.append(ins.id)
    return created
