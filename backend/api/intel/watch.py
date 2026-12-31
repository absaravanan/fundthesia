"""Watch conditions: watched cruxes, follow-ups and user rules with status open|confirmed|refuted|expired."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.insight_models import FollowUp, Insight
from db.types import new_id, now, sha256
from services.auth import Principal, current_principal
from services.insights.watch_history import watches_at

router = APIRouter(prefix="/intel/watch", tags=["intel"])
STATUSES = ("open", "confirmed", "refuted", "expired", "closed")


def _due(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "due_at must be a valid date or date-time") from exc


def _out(f: FollowUp, db, at=None) -> dict:
    m = db.get(Insight, f.matched_insight_id) if f.matched_insight_id else None
    future_resolution = at is not None and f.closed_at is not None and f.closed_at > at
    if at is not None and (future_resolution or (m and (m.available_at is None or m.available_at > at))):
        m = None
    result = {"id": f.id, "kind": f.kind, "text": f.text, "status": "open" if future_resolution else f.status, "rule": f.rule, "owner": f.owner,
            "due_at": f.due_at.isoformat() if f.due_at else None, "insight": f.insight_id,
            "matched": {"id": m.id, "claim": m.claim, "evidence": m.evidence_ids[:3]} if m else None,
            "created_at": f.created_at.isoformat(), "closed_at": f.closed_at.isoformat() if f.closed_at and not future_resolution else None}
    result["revision"] = sha256(result)
    return result


@router.get("")
def watches(status: str | None = "open", as_of: str | None = None, watch_id: str | None = None,
            with_history: bool = False,
            p: Principal = Depends(current_principal)) -> list[dict] | dict:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        rows, unavailable = watches_at(db, at if as_of else None, status=status, watch_id=watch_id, limit=500)
        items = [_out(f, db, at) for f in rows]
        return {"items": items, "history_unavailable": unavailable} if with_history else items


@router.post("")
def create(body: dict, p: Principal = Depends(writer)) -> dict:
    """From a crux toggle, an alert's follow-up, chat (after confirmation) or a manual rule."""
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(422, "text is required")
    rule = body.get("rule") or {}
    if not any(rule.get(k) for k in ("entities", "types", "keywords")):
        rule = {**rule, "keywords": [w for w in text.lower().split() if len(w) > 4][:6]}
    with SessionLocal() as db:
        f = FollowUp(id=new_id("fu"), insight_id=body.get("insight_id"), kind=body.get("kind", "watch"), text=text,
                     entities=body.get("entities") or rule.get("entities") or [], rule=rule, owner=p.user_id,
                     due_at=_due(body.get("due_at")), status="open")
        db.add(f)
        db.commit()
        return _out(f, db)


@router.patch("/{watch_id}")
def update(watch_id: str, body: dict, p: Principal = Depends(writer)) -> dict:
    with SessionLocal() as db:
        f = db.scalar(select(FollowUp).where(FollowUp.id == watch_id).with_for_update())
        if f is None:
            raise HTTPException(404)
        if f.owner != p.user_id and (f.owner is not None or not p.at_least("operator")):
            raise HTTPException(403, "Only the owner can edit personal monitors; shared follow-ups require Operator or Admin access")
        if body.get("expected_revision") and body["expected_revision"] != _out(f, db)["revision"]:
            raise HTTPException(409, "This monitor changed. Reload it before saving.")
        if "rule" in body:
            rule = body["rule"]
            if not isinstance(rule, dict) or len(str(rule)) > 20000:
                raise HTTPException(422, "Matching criteria must be a JSON object of at most 20000 characters")
            for key in ("entities", "types", "keywords"):
                if key in rule and (not isinstance(rule[key], list) or len(rule[key]) > 100 or any(not isinstance(value, str) or not value.strip() or len(value) > 300 for value in rule[key])):
                    raise HTTPException(422, f"{key} must be a list of at most 100 non-empty text values")
            f.rule = rule
            f.entities = rule.get("entities", [])
        if "text" in body and (not isinstance(body["text"], str) or not body["text"].strip() or len(body["text"]) > 10000):
            raise HTTPException(422, "Monitor text must contain 1–10000 characters")
        status_changed = False
        if "status" in body:
            if body["status"] not in STATUSES:
                raise HTTPException(422, f"status must be one of {STATUSES}")
            if f.status != body["status"]:
                status_changed = True
                f.status = body["status"]
                f.closed_at = None if f.status == "open" else now()
                if f.status == "open":
                    f.matched_insight_id = None
                    f.reopened_at = now()
        if "due_at" in body:
            f.due_at = _due(body["due_at"])
        if "text" in body:
            f.text = body["text"]
        from services.insights.followups import notify_resolution
        if status_changed:
            notify_resolution(db, f)
        db.commit()
        return _out(f, db)


@router.delete("/{watch_id}")
def archive_watch(watch_id: str, expected_revision: str, p: Principal = Depends(writer)):
    return update(watch_id, {"status": "closed", "expected_revision": expected_revision}, p)
