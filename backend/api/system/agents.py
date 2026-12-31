"""Operator controls for agents paused by their circuit breakers."""

from fastapi import APIRouter, Depends, HTTPException

from api.common import operator
from db.base import SessionLocal
from services import audit
from services.agents_v2 import register_ops, spec
from services.auth import Principal

router = APIRouter(prefix="/agents", tags=["agents"])


@router.post("/{agent_id}/resume")
def resume(agent_id: str, pack: str | None = None, p: Principal = Depends(operator)) -> dict:
    from services.workspaces.runtime import default_pack
    pack = pack or default_pack()
    try:
        spec.load(agent_id, pack)
    except KeyError:
        raise HTTPException(404, "unknown agent")
    state = register_ops.resume(agent_id, by=p.actor)
    with SessionLocal() as db:
        audit.record(db, actor=p.actor, action="agent:resume", target=agent_id, surface="route",
                     detail={"pack": pack})
        db.commit()
    return {"agent_id": agent_id, **state}
