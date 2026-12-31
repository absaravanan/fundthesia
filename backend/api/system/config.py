"""Config pages: packs, objects, drafts, diff; publish/rollback go through the operations (policy + audit)."""

from fastapi import APIRouter, Depends

from db.base import SessionLocal
from services.auth import Principal, current_principal
from services.config import store

router = APIRouter(prefix="/system/config", tags=["system"])


@router.get("")
def objects(pack: str | None = None, kind: str | None = None, status: str | None = None,
            p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        return [{"id": r.id, "pack": r.pack, "kind": r.kind, "key": r.key, "version": r.version, "status": r.status,
                 "author": r.author, "note": r.change_note, "eval": r.eval_result}
                for r in store.list_objects(db, pack, kind, status)]


@router.get("/{pack}/{kind}/{key}")
def get(pack: str, kind: str, key: str, version: int | None = None, p: Principal = Depends(current_principal)) -> dict:
    with SessionLocal() as db:
        r = store.get_version(db, pack, kind, key, version) if version else store.get_active(db, pack, kind, key)
        return {"version": r.version, "status": r.status, "body": r.body}
