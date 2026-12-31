"""The user's notification inbox, shared by chat, scheduler and resolved watches."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from api.common import writer
from db.base import SessionLocal
from infra import notifications
from services.auth import Principal, current_principal

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("")
def feed(status: Literal["inbox", "unread", "archived", "all"] = "inbox",
         limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0),
         p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        audiences = notifications.audiences_for(is_admin=p.role == "admin", extra=list(p.audiences))
        items, total = notifications.list_feed(db, user_id=p.user_id, audiences=audiences,
                                               status=status, limit=limit, offset=offset)
        return {"items": items, "total": total, "unread": notifications.unread_count(db, user_id=p.user_id,
                                                                                    audiences=audiences)}


class Receipt(BaseModel):
    read: bool | None = None
    archived: bool | None = None
    pinned: bool | None = None


@router.patch("/{nid}")
def receipt(nid: str, body: Receipt, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        audiences = notifications.audiences_for(is_admin=p.role == "admin", extra=list(p.audiences))
        if not notifications.get_visible(db, nid, user_id=p.user_id, audiences=audiences):
            raise HTTPException(404)
        notifications.update_receipt(db, nid, user_id=p.user_id, **body.model_dump())
    return {"ok": True}
