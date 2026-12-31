"""Analyst chat: the orchestrator with sub-agents and deferred tools; clarify/approval via interrupt + resume."""

from fastapi import APIRouter, Depends, HTTPException

from db.base import SessionLocal
from services.agents_v2.runner import resume_agent, run_agent
from services.auth import Principal, current_principal
from services.auth.threads import ThreadAccessDenied, authorize_thread
from services.workspaces.runtime import resolve

router = APIRouter(prefix="/intel/ask", tags=["intel"])


@router.post("")
async def ask(body: dict, p: Principal = Depends(current_principal)) -> dict:
    try:
        with SessionLocal() as db:
            runtime = resolve(db)
        if body.get("thread_id"):
            with SessionLocal() as db:
                authorize_thread(db, body["thread_id"], p)
                db.commit()
        return await run_agent(body.get("agent") or runtime.default_agent, body["message"], principal=p, pack=runtime.default_pack,
                               thread_id=body.get("thread_id"))
    except ThreadAccessDenied as exc:
        raise HTTPException(404, "thread not found") from exc


@router.post("/{thread_id}/resume")
async def resume(thread_id: str, body: dict, p: Principal = Depends(current_principal)) -> dict:
    try:
        with SessionLocal() as db:
            runtime = resolve(db)
            authorize_thread(db, thread_id, p)
            db.commit()
        return await resume_agent(body.get("agent") or runtime.default_agent, thread_id, body.get("resume"), principal=p, pack=runtime.default_pack)
    except ThreadAccessDenied as exc:
        raise HTTPException(404, "thread not found") from exc
