"""Theses: list with 4/12-week pillar scorecards and last weakening; detail with disconfirming evidence first."""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from api.common import VISIBLE, cards, parse_as_of
from db.base import SessionLocal
from db.insight_models import Debate, Insight, Product
from db.kg_models import Node
from services.auth import Principal, current_principal
from services.kg.queries import thesis_state

router = APIRouter(prefix="/intel", tags=["intel"])
WEAKEN = ("weakens", "challenges", "down", "-", "negative")
STRENGTHEN = ("strengthens", "supports", "up", "+", "positive")


def investment_reviews(db, at, fund=None):
    from services.investments.assumption_reviews import projection
    from services.workspaces.runtime import resolved_settings
    enabled = any(view["enabled"] and view["capability"] == "portfolio" for view in resolved_settings(db, allow_archived=True)["views"])
    if fund and not enabled:
        raise HTTPException(404, "Portfolio capability is disabled")
    return projection(db, at, fund_id=fund) if enabled else None


def conviction_at(node, cutoff):
    from services.workflow.clock import parse_dt
    history = [entry for entry in node.history or [] if parse_dt(entry.get("at")) and parse_dt(entry["at"]) <= cutoff]
    return ((history[-1].get("state") or {}).get("attrs") or {}).get("conviction") if history else None


def _impacts(rows, tid: str):
    for r in rows:
        for t in r.thesis_impacts:
            if t.get("thesis") in (tid, tid.split(":", 1)[-1]):
                yield r, t


def _score(rows, tid: str, since) -> dict:
    s = {"up": 0, "down": 0, "flat": 0, "unknown": 0}
    for _r, t in _impacts([r for r in rows if r.available_at > since], tid):
        imp = str(t.get("impact", "")).lower()
        s["down" if imp in WEAKEN else "up" if imp in STRENGTHEN else
          "flat" if imp in ("neutral", "flat", "0", "unchanged") else "unknown"] += 1
    return s


@router.get("/theses")
def theses(as_of: str | None = None, fund: str | None = None, p: Principal = Depends(current_principal)) -> list[dict]:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        from services.investments.assumption_reviews import for_thesis
        reviews = investment_reviews(db, at, fund)
        rows = db.execute(select(Insight).where(Insight.available_at > at - timedelta(weeks=12),
                                                Insight.available_at <= at, Insight.status.in_(VISIBLE))).scalars().all()
        out = []
        for n in db.execute(select(Node).where(Node.kind == "thesis")).scalars():
            from services.kg.register import current_status
            if current_status(db, n.id, at) == "retired":
                continue
            st = thesis_state(db, n.id, at)
            weak = [r.available_at for r, t in _impacts(rows, n.id) if str(t.get("impact", "")).lower() in WEAKEN]
            out.append({**st, "conviction": conviction_at(n, at),
                        "investment_review": for_thesis(reviews, n.id) if reviews else None,
                        "score_4w": _score(rows, n.id, at - timedelta(weeks=4)),
                        "score_12w": _score(rows, n.id, at - timedelta(weeks=12)),
                        "last_weakened": max(weak).isoformat() if weak else None})
        return out


@router.get("/theses/{thesis_id}")
def thesis(thesis_id: str, as_of: str | None = None, fund: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    at = parse_as_of(as_of)
    tid = thesis_id if ":" in thesis_id else f"thesis:{thesis_id}"
    with SessionLocal() as db:
        from services.investments.assumption_reviews import for_thesis
        reviews = investment_reviews(db, at, fund)
        try:
            st = thesis_state(db, tid, at)
        except KeyError:
            raise HTTPException(404)
        rows = db.execute(select(Insight).where(Insight.available_at <= at, Insight.status.in_(VISIBLE))
                          .order_by(Insight.available_at.desc()).limit(2000)).scalars().all()
        hits = list(_impacts(rows, tid))
        dis = [r for r, t in hits if str(t.get("impact", "")).lower() in WEAKEN]
        sup = [r for r, t in hits if str(t.get("impact", "")).lower() in STRENGTHEN]
        unresolved = [r for r, t in hits if str(t.get("impact", "")).lower() not in (*WEAKEN, *STRENGTHEN)]
        pillars = []
        for pl in st["pillars"]:
            pid = pl["id"].split(":")[-1]
            ph = [(r, t) for r, t in hits if t.get("pillar") in (pl["id"], pid)]
            pillars.append({**pl, "insights": [{"id": r.id, "claim": r.claim, "impact": t.get("impact"),
                                                "at": r.available_at.isoformat()} for r, t in ph[:20]]})
        log = [{"at": r.available_at.isoformat(), "insight_id": r.id, "impact": t.get("impact"),
                "pillar": t.get("pillar"), "text": r.claim} for r, t in hits[:50]]
        review = db.execute(select(Product).where(Product.kind == "thesis_review", Product.created_at <= at)
                            .order_by(Product.created_at.desc()).limit(1)).scalar_one_or_none()
        debates = db.execute(select(Debate).where(Debate.insight_id.in_([r.id for r in dis] or [""]))).scalars().all()
        if not p.at_least("operator"):
            debates = [d for d in debates if not d.shadow]
        score_rows = db.execute(select(Insight).where(Insight.available_at > at - timedelta(weeks=12),
                                                      Insight.available_at <= at, Insight.status.in_(VISIBLE))).scalars().all()
        node = db.get(Node, tid)
        return {**st, "conviction": conviction_at(node, at) if node else None,
                "investment_review": for_thesis(reviews, tid, details=True) if reviews else None,
                "score_4w": _score(score_rows, tid, at - timedelta(weeks=4)),
                "score_12w": _score(score_rows, tid, at - timedelta(weeks=12)),
                "pillars": pillars, "disconfirming": cards(db, dis[:20]), "supporting": cards(db, sup[:20]),
                "unresolved_evidence": cards(db, unresolved[:20]),
                "update_log": log, "review": {"id": review.id, "title": review.title} if review else None,
                "debates": [{"id": d.id, "insight_id": d.insight_id, "lean": (d.judge or {}).get("lean"),
                             "shadow": d.shadow} for d in debates]}
