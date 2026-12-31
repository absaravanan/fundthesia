"""Personal research preferences, isolated by the authenticated workspace and owner."""
from fastapi import APIRouter, Depends, HTTPException

from api.common import writer
from services.auth import Principal, current_principal

router = APIRouter(prefix="/intel/preferences", tags=["intel"])


@router.get("")
def preferences(p: Principal = Depends(current_principal)) -> dict:
    from services.agents_v2.memory import get_prefs
    return get_prefs(p.user_id)


@router.put("")
def update_preferences(body: dict, p: Principal = Depends(writer)) -> dict:
    from services.agents_v2.memory import set_prefs
    if "user_id" in body:
        raise HTTPException(422, "preference ownership is determined by your sign-in")
    if len(str(body)) > 10000:
        raise HTTPException(422, "preferences are too large")
    return set_prefs(p.user_id, **body)


from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from db.base import SessionLocal
from db.insight_models import Watchlist
from db.types import new_id, sha256


class Following(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entities: list[str] = Field(default_factory=list, max_length=500)
    tickers: list[str] = Field(default_factory=list, max_length=500)
    muted_types: list[str] = Field(default_factory=list, max_length=500)
    expected_revision: str


def following_state(row):
    value = {"entities": row.entities or [], "tickers": row.tickers or [], "muted_types": row.muted_types or []} if row else {"entities": [], "tickers": [], "muted_types": []}
    return {**value, "revision": sha256(value)}


@router.get("/following")
def following(p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        row = db.scalars(select(Watchlist).where(Watchlist.user_id == p.user_id)).first()
        return following_state(row)


@router.put("/following")
def update_following(body: Following, as_of: str | None = None, p: Principal = Depends(writer)):
    if as_of:
        raise HTTPException(409, "Historical views are read-only; return to live")
    with SessionLocal() as db:
        row = db.scalars(select(Watchlist).where(Watchlist.user_id == p.user_id).with_for_update()).first()
        if body.expected_revision != following_state(row)["revision"]:
            raise HTTPException(409, "Your followed and muted items changed. Reload before saving.")
        values = body.model_dump(exclude={"expected_revision"})
        for key, items in values.items():
            if any(not value.strip() or len(value) > 200 for value in items):
                raise HTTPException(422, "Each identifier must contain 1–200 characters")
            values[key] = sorted(set(value.strip().upper() if key == "tickers" else value.strip() for value in items))
        if row is None:
            row = Watchlist(id=new_id("wl"), user_id=p.user_id, name="default")
            db.add(row)
        for key, value in values.items():
            setattr(row, key, value)
        try:
            db.commit()
        except IntegrityError as exc:
            raise HTTPException(409, "Your followed items changed. Reload before saving.") from exc
        return following_state(row)
