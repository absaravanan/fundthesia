"""Signal products for the UI: catch-up brief with a per-user read cursor (I10), experiment cards and their
outcomes (I8, Radar adoption tracking), talent-flow detail (I14), "add to DA agenda" (a follow-up of kind
``question`` owned by the user)."""

from fastapi import APIRouter, Depends, HTTPException

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.insight_models import FollowUp, Insight
from db.types import new_id
from services.auth import Principal, current_principal
from services.insights.products import experiments, signals

router = APIRouter(prefix="/intel", tags=["intel"])


@router.get("/catch-up")
def catch_up(as_of: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    with SessionLocal() as db:
        return signals.catch_up(db, p.user_id, as_of=parse_as_of(as_of))


@router.post("/catch-up/read")
def mark_read(body: dict | None = None, p: Principal = Depends(writer)) -> dict:
    with SessionLocal() as db:
        at = signals.mark_read(db, p.user_id, parse_as_of((body or {}).get("at")))
        db.commit()
        return {"read_until": at.isoformat()}


@router.post("/insights/{insight_id}/experiment")
def open_experiment(insight_id: str, p: Principal = Depends(writer)) -> dict:
    with SessionLocal() as db:
        ins = db.get(Insight, insight_id)
        if ins is None:
            raise HTTPException(404)
        card = experiments.open_card(db, ins, owner=p.user_id)
        if card is None:
            raise HTTPException(422, "this insight has no TRIAL verdict, so there is no experiment card")
        db.commit()
        return {c.name: getattr(card, c.name) for c in card.__table__.columns}


@router.get("/experiments")
def list_experiments(p: Principal = Depends(current_principal)) -> list[dict]:
    from sqlalchemy import select

    from db.data_models import ExperimentCard

    with SessionLocal() as db:
        return [{c.name: getattr(e, c.name) for c in e.__table__.columns}
                for e in db.execute(select(ExperimentCard).order_by(ExperimentCard.created_at.desc()).limit(200))
                .scalars()]


@router.post("/experiments/{card_id}/outcome")
def experiment_outcome(card_id: str, body: dict, p: Principal = Depends(writer)) -> dict:
    with SessionLocal() as db:
        try:
            card = experiments.log_outcome(db, card_id, score=body.get("score"), usd_per_mtok=body.get("usd_per_mtok"),
                                           cost_usd=body.get("cost_usd"), notes=body.get("notes"),
                                           status=body.get("status"), at=parse_as_of(None), user_id=p.user_id)
        except (KeyError, ValueError) as exc:
            raise HTTPException(404 if isinstance(exc, KeyError) else 422, str(exc))
        db.commit()
        return {c.name: getattr(card, c.name) for c in card.__table__.columns}


@router.post("/insights/{insight_id}/agenda")
def add_to_agenda(insight_id: str, body: dict | None = None, audience: str | None = None, p: Principal = Depends(writer)) -> dict:
    """Add to the diligence (DA) agenda: the alert's questions-to-ask become an owned follow-up."""
    with SessionLocal() as db:
        ins = db.get(Insight, insight_id)
        if ins is None:
            raise HTTPException(404)
        from api.common import resolve_audience
        selected = resolve_audience(db, p, audience)
        qs = ((ins.audience_takes or {}).get(selected) or {}).get("questions") or []
        text = (body or {}).get("text") or (qs[0] if qs else f"Discuss: {ins.claim}")
        f = FollowUp(id=new_id("fu"), insight_id=ins.id, kind="question", text=text, entities=ins.entities[:5],
                     owner=p.user_id, status="open")
        db.add(f)
        db.commit()
        return {"id": f.id, "text": f.text, "kind": f.kind}
