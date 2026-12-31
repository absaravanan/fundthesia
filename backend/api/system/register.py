"""Register page: entities with status, changelog (weekly), candidates inbox, coverage; one-click revert (locks)."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select

from api.common import operator
from db.base import SessionLocal
from db.kg_models import Candidate, Channel, Node, RegisterChangelog
from services.auth import Principal, current_principal
from services.kg import register
from services.kg.coverage import report

router = APIRouter(prefix="/system/register", tags=["system"])


@router.get("")
def entities(kind: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    with SessionLocal() as db:
        return {"counts": register.counts(db),
                "entities": register.register_as_of(db, kinds=[kind] if kind else None,
                                                    statuses=("core", "watch", "candidate"))}


@router.get("/changelog")
def changelog(limit: int = 100, p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        rows = db.execute(select(RegisterChangelog).order_by(RegisterChangelog.seq.desc()).limit(limit)).scalars()
        return [{"seq": r.seq, "action": r.action, "args": r.args, "actor": r.actor, "outcome": r.outcome,
                 "rationale": r.rationale, "reject_reason": r.reject_reason, "at": str(r.recorded_at),
                 "reverted": bool(r.reverted_by) or r.outcome == "reverted",
                 "revertible": r.action in register.REVERTIBLE and r.outcome == "applied" and not r.reverted_by} for r in rows]


@router.get("/candidates")
def candidates(p: Principal = Depends(current_principal)) -> list[dict]:
    with SessionLocal() as db:
        rows = db.execute(select(Candidate).where(Candidate.status == "open").order_by(Candidate.score.desc())
                          .limit(100)).scalars()
        return [{"id": c.id, "kind": c.kind, "name": c.name, "score": c.score, "sources": c.sources,
                 "evidence": c.evidence, "linked_entity": c.linked_entity} for c in rows]


@router.get("/coverage")
def coverage(days: int = 90, p: Principal = Depends(current_principal)) -> dict:
    with SessionLocal() as db:
        return report(db, days=days)


class CandidateDecision(BaseModel):
    status: Literal["promoted", "rejected"]
    rationale: str = Field(default="", max_length=2000)
    entity: str | None = Field(default=None, max_length=200)
    platform: str | None = Field(default=None, max_length=80)
    handle: str | None = Field(default=None, max_length=300)
    url: HttpUrl | None = None
    connector_type: Literal["page_diff", "rss"] | None = None
    channel_type: Literal["news", "blog", "changelog", "pricing"] = "news"


@router.post("/candidates/{cand_id}")
def decide_candidate(cand_id: str, body: CandidateDecision, p: Principal = Depends(operator)) -> dict:
    """Review a candidate and actually materialize the promoted register entity/channel/identity."""
    import re

    from db.types import now

    with SessionLocal() as db:
        c = db.execute(select(Candidate).where(Candidate.id == cand_id).with_for_update()).scalar_one_or_none()
        if c is None:
            raise HTTPException(404, "Candidate not found")
        if c.status != "open":
            if c.status == body.status:
                return {"id": c.id, "status": c.status, "entity": c.linked_entity}
            raise HTTPException(409, "This candidate has already been decided")
        entity = body.entity or c.linked_entity
        try:
            if body.status == "promoted":
                from services.workspaces.entities import definitions
                from services.workspaces.entity_types import classification
                _, types = definitions(db)
                definition = next((item for item in types if item["id"] == c.kind), None)
                if definition is not None:
                    storage_kind = definition.get("node_kind") or definition["id"]
                    automatic_new = False
                    if not entity:
                        existing = [node for node in register.find_by_name(db, c.name, kinds=[storage_kind])
                                    if classification(db, node, types) == c.kind]
                        if len(existing) > 1:
                            raise HTTPException(409, "Several entities match; choose an existing entity ID")
                        slug = re.sub(r"[^a-z0-9]+", "_", c.name.lower()).strip("_")
                        entity = existing[0].id if existing else f"{c.kind}:{slug or c.id}"
                        automatic_new = not existing
                    node = db.get(Node, entity)
                    if node is not None and automatic_new:
                        raise HTTPException(409, "Entity ID already exists; choose the matching entity explicitly")
                    if node is not None and classification(db, node, types) != c.kind:
                        raise HTTPException(422, "Existing entity has a different kind")
                    if node is None:
                        register.upsert_node(db, id=entity, kind=storage_kind, name=c.name, status="watch", actor=p.actor,
                                             evidence=c.evidence, rationale=body.rationale,
                                             attrs={"entity_type": c.kind, "candidate_id": c.id, "discovery_sources": c.sources})
                    elif register.current_status(db, entity) not in ("core", "watch"):
                        register.set_status(db, entity, "watch", actor=p.actor, rationale=body.rationale)
                elif c.kind in ("channel", "identity"):
                    node = db.get(Node, entity) if entity else None
                    if node is None or register.current_status(db, node.id) not in ("core", "watch"):
                        raise HTTPException(422, "Choose an existing tracked entity")
                    if c.kind == "identity":
                        if not body.platform or not body.platform.strip() or not body.handle or not body.handle.strip().lstrip("@"):
                            raise HTTPException(422, "Platform and handle are required")
                        register.link_identity(db, node=node.id, platform=body.platform.strip(), handle=body.handle,
                                               anchor="judge", evidence=c.evidence, actor=p.actor)
                    else:
                        if not body.url or not body.connector_type:
                            raise HTTPException(422, "Source URL and source type are required")
                        previous = db.scalar(select(Channel).where(Channel.node_id == node.id,
                                                                    Channel.type == body.channel_type,
                                                                    Channel.connector_type == body.connector_type))
                        config = dict(previous.config or {}) if previous else {}
                        key = "feeds" if body.connector_type == "rss" else "urls"
                        urls = config.get(key) or []
                        if isinstance(urls, str):
                            urls = [urls]
                        config[key] = list(dict.fromkeys([*urls, str(body.url)]))
                        register.add_channel(db, node=node.id, type=body.channel_type, connector_type=body.connector_type,
                                             config=config, actor=p.actor, evidence=c.evidence, rationale=body.rationale)
                        from services.kg.reconcile import reconcile
                        reconcile(db, pack=node.pack)
                else:
                    raise HTTPException(422, "Unsupported candidate kind")
        except register.RegisterError as exc:
            raise HTTPException(409, str(exc)) from exc
        c.status, c.decided_at, c.linked_entity = body.status, now(), entity
        register.log(db, action=f"candidate_{c.status}", args={"candidate": cand_id, "entity": entity},
                     actor=p.actor, rationale=body.rationale, evidence=c.evidence)
        db.commit()
        return {"id": c.id, "status": c.status, "entity": c.linked_entity}


@router.post("/changelog/{seq}/revert")
def revert(seq: int, body: dict | None = None, p: Principal = Depends(operator)) -> dict:
    """One-click revert of a register change (bitemporal undo + lock so the agent cannot silently redo it)."""
    fn = getattr(register, "revert_change", None)
    if fn is None:
        raise HTTPException(501, "revert is not available")
    with SessionLocal() as db:
        try:
            out = fn(db, seq, actor=p.actor, reason=(body or {}).get("reason", "reverted from Register page"))
        except (KeyError, ValueError) as exc:
            raise HTTPException(409, str(exc))
        db.commit()
        return out


@router.get("/resolution-queue")
def resolution_queue(limit: int = 50, p: Principal = Depends(current_principal)) -> list[dict]:
    """Low-confidence identity pairs waiting for the register agent or a human."""
    from services.kg.resolve import review_queue

    with SessionLocal() as db:
        return [{"id": q.id, "a": q.a, "b": q.b, "probability": q.probability, "evidence": q.evidence,
                 "status": q.status} for q in review_queue(db, limit=limit)]


@router.post("/resolution-queue/{queue_id}")
def decide_pair(queue_id: str, body: dict, p: Principal = Depends(operator)) -> dict:
    from services.kg.resolve import decide_queued

    verdict = body.get("verdict")
    if verdict not in ("same", "not_same", "unsure"):
        raise HTTPException(422, "verdict must be same | not_same | unsure")
    with SessionLocal() as db:
        try:
            out = decide_queued(db, queue_id, verdict, by=p.actor, evidence=body.get("evidence"))
        except KeyError:
            raise HTTPException(404)
        db.commit()
        return out


@router.post("/nodes/{node_id}/split")
def split_node(node_id: str, body: dict | None = None, p: Principal = Depends(operator)) -> dict:
    """Manual split (unmerge) of a merged entity."""
    from services.kg.resolve import split

    with SessionLocal() as db:
        try:
            out = split(db, node_id, actor=p.actor, reason=(body or {}).get("reason", "manual split"))
        except (KeyError, ValueError) as exc:
            raise HTTPException(409, str(exc))
        db.commit()
        return out
