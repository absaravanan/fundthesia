"""Configured workspace entities; changes are shared and retain a temporal snapshot."""
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from api.common import operator, parse_as_of
from db.base import SessionLocal
from db.kg_models import Node
from services.auth import Principal, current_principal
from services.kg import register
from services.workspaces import WorkspaceConflict, WorkspaceError
from services.workspaces import entities as service

router = APIRouter(prefix="/intel/entities", tags=["intel"])


class Content(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    kind: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    status: Literal["core", "watch", "candidate", "retired"] = "watch"
    fields: dict[str, Any] = Field(default_factory=dict)
    configuration_revision: int = Field(ge=1)


class Create(Content):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}:[A-Za-z0-9][A-Za-z0-9._-]{0,127}$", max_length=200)


class Update(Content):
    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")


def metadata(db, principal):
    version, definitions = service.definitions(db)
    return {"entity_types": definitions, "configuration_revision": version,
            "permissions": {"edit": principal.at_least("operator") and not principal.read_only}}


@router.get("")
def entities(as_of: str | None = None, kind: str | None = None, q: str = "",
             limit: int | None = Query(default=None, ge=1, le=1000), offset: int = Query(default=0, ge=0),
             p: Principal = Depends(current_principal)):
    at = parse_as_of(as_of) if as_of else None
    with SessionLocal() as db:
        config = metadata(db, p)
        kinds = list({item.get("node_kind") or item["id"] for item in config["entity_types"]})
        from services.config import store
        declared = [row.body.get("id", row.key) for row in store.list_objects(db, kind="entity")
                    if row.body.get("type") in {item["id"] for item in config["entity_types"]}]
        rows = list(db.scalars(select(Node).where(Node.redirect_to.is_(None), or_(Node.kind.in_(kinds), Node.id.in_(declared)))
                               .order_by(Node.kind, Node.name, Node.id)))
        if at:
            rows = [row for row in rows if row.created_at <= at]
        search = q.strip().casefold()
        projected = [entity for entity in service.project_many(db, rows, as_of=at)
                     if entity["status"] != "retired" and (not kind or entity["kind"] == kind)
                     and (not search or search in f"{entity['name']} {entity['id']}".casefold())]
        page = projected[offset:offset + limit] if limit else projected[offset:]
        return {**config, "entities": page, "total": len(projected), "offset": offset,
                "next_offset": offset + len(page) if offset + len(page) < len(projected) else None}


@router.get("/{entity_id}")
def entity(entity_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)):
    at = parse_as_of(as_of) if as_of else None
    with SessionLocal() as db:
        row = register.get_node(db, entity_id)
        if row is None or (at and row.created_at > at):
            raise HTTPException(404, "entity not found")
        return {**metadata(db, p), "entity": service.project(db, row, as_of=at)}


def write(body, entity_id, principal, *, create, as_of):
    if as_of:
        raise HTTPException(409, "historical entity views are read-only")
    with SessionLocal() as db:
        try:
            values = body.model_dump(exclude={"id", "expected_revision"})
            row = service.save(db, entity_id=entity_id, actor=principal.actor, create=create,
                               expected_revision=getattr(body, "expected_revision", None), **values)
            result = {**metadata(db, principal), "entity": row}
            db.commit()
            return result
        except (WorkspaceConflict, IntegrityError) as exc:
            raise HTTPException(409, str(exc) if isinstance(exc, WorkspaceConflict) else "entity changed; reload before saving") from exc
        except WorkspaceError as exc:
            raise HTTPException(422, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, "entity not found") from exc


@router.post("", status_code=201)
def create_entity(body: Create, as_of: str | None = None, p: Principal = Depends(operator)):
    return write(body, body.id, p, create=True, as_of=as_of)


@router.put("/{entity_id}")
def edit_entity(entity_id: str, body: Update, as_of: str | None = None, p: Principal = Depends(operator)):
    return write(body, entity_id, p, create=False, as_of=as_of)
