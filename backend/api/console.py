"""Ather admin console adapters on Frontier's existing services.

Credentials and connector configuration never leave the server in list responses.
Config edits create validated drafts; publishing continues through the approval policy.
"""
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import select

from db.auth_models import User
from db.base import SessionLocal
from db.chat_models import ChatMessage, Conversation
from db.eval_models import Trial
from db.platform_models import Connection
from db.session_models import WorkspaceMember
from services.auth import Principal
from services.auth.permissions import permission, permissions
from services.config import store

router = APIRouter(prefix="/admin", tags=["admin"])


def rows(items):
    return jsonable_encoder(items)


@router.get("/requests")
def requests(p: Principal = Depends(permission("console:view_requests"))):
    with SessionLocal() as db:
        q = select(Conversation).where(Conversation.archived_at.is_(None),
                                       Conversation.workspace_id == p.workspace_id,
                                       Conversation.user_id == p.user_id)
        return rows([{"id": c.id, "title": c.title, "user": c.user_id, "agent": c.agent_id,
                      "audience": c.audience, "updated_at": c.updated_at, "href": f"/intel/ask/{c.id}" if c.user_id == p.user_id else None}
                     for c in db.scalars(q.order_by(Conversation.updated_at.desc()).limit(500))])


@router.get("/inbox")
def inbox(p: Principal = Depends(permission("console:manage_feedback"))):
    with SessionLocal() as db:
        return rows([{"id": m.id, "conversation": m.conversation_id, "response": m.content,
                      "feedback": m.feedback, "created_at": m.created_at}
                     for m in db.scalars(select(ChatMessage).join(Conversation, Conversation.id == ChatMessage.conversation_id)
                                         .where(ChatMessage.feedback.is_not(None), Conversation.user_id == p.user_id,
                                                Conversation.workspace_id == p.workspace_id)
                                         .order_by(ChatMessage.created_at.desc()).limit(500))])


@router.get("/agents")
def agents(p: Principal = Depends(permission("console:view_agents"))):
    from services.agents_v2.spec import roster
    with SessionLocal() as db:
        result = []
        for a in roster():
            row = store.get_active(db, a.pack, "agent", a.id)
            result.append({**asdict(a), "key": a.id, "body": row.body})
        return rows(result)


@router.get("/tools")
def tools(p: Principal = Depends(permission("console:view_tools"))):
    from services.agents_v2.operations import ops
    return [t.card() for t in ops().values()]


@router.get("/connectors")
def connectors(p: Principal = Depends(permission("console:view_connectors"))):
    with SessionLocal() as db:
        return rows([{"id": c.connection_id, "name": c.name, "type": c.connector_type,
                      "category": c.category, "active": c.is_enabled, "tags": c.tags}
                     for c in db.scalars(select(Connection).order_by(Connection.name).limit(1000)) if c.category != "mcp" and not (c.meta or {}).get("management_archived")])


@router.get("/connectors/{connection_id}/runs")
def connector_runs(connection_id: str, limit: int = 50,
                   p: Principal = Depends(permission("console:view_connectors"))):
    """Sync history for one connection: each scheduled, backfill or manual fetch with its counts and errors."""
    from db.platform_models import ConnectorRun

    limit = max(1, min(limit, 200))
    with SessionLocal() as db:
        if db.get(Connection, connection_id) is None:
            raise HTTPException(404, "Connection not found")
        runs = db.scalars(select(ConnectorRun).where(ConnectorRun.connection_id == connection_id)
                          .order_by(ConnectorRun.started_at.desc()).limit(limit)).all()
        out = []
        for r in runs:
            stats = r.stats or {}
            # Backfill window coverage is recorded per stream; a run covers its window only if every stream did.
            streams = [s for s in (stats.get("streams") or {}).values() if isinstance(s, dict)]
            flags = [s["window_covered"] for s in streams if "window_covered" in s]
            covered = stats.get("window_covered", (all(flags) if flags else None))
            oldest = [s["oldest_seen_at"] for s in streams if s.get("oldest_seen_at")]
            dropped = sum(int(s.get("dropped_before_since") or 0) for s in streams)
            duration = (r.finished_at - r.started_at).total_seconds() if r.finished_at and r.started_at else None
            out.append({"id": r.run_id, "trigger": r.trigger, "status": r.status,
                        "started_at": str(r.started_at), "finished_at": str(r.finished_at) if r.finished_at else None,
                        "duration_s": duration, "records": stats.get("records"), "new": stats.get("new"),
                        "updated": stats.get("updated"),
                        "dead_lettered": stats.get("dead_lettered", stats.get("dlq")),
                        "window_covered": covered,
                        "oldest_seen_at": stats.get("oldest_seen_at") or (min(oldest) if oldest else None),
                        "dropped_before_since": dropped or None,
                        "error": (r.error or "")[:500] or None, "stats": stats})
    return out


@router.get("/fetched")
def fetched_tree(p: Principal = Depends(permission("console:view_connectors"))):
    """What the connectors have fetched, as a tree: source type → connection → stream, with item counts and dates."""
    from sqlalchemy import func

    from db.platform_models import RawItem, SourceItem

    with SessionLocal() as db:
        names = {c.connection_id: c.name for c in db.scalars(select(Connection))}
        items = db.execute(select(SourceItem.connector_type, SourceItem.connection_id, SourceItem.stream, func.count(),
                                  func.max(SourceItem.fetched_at), func.max(SourceItem.published_at),
                                  func.count().filter(func.coalesce(func.length(SourceItem.text), 0) == 0))
                           .group_by(SourceItem.connector_type, SourceItem.connection_id, SourceItem.stream)).all()
        raws = {(c, s): n for c, s, n in db.execute(select(RawItem.connection_id, RawItem.stream, func.count())
                                                    .group_by(RawItem.connection_id, RawItem.stream)).all()}
    tree: dict[str, dict] = {}
    for ctype, conn, stream, n, fetched, published, empty in items:
        source = tree.setdefault(ctype, {"connector_type": ctype, "items": 0, "connections": {}})
        name = names.get(conn, conn)
        node = source["connections"].setdefault(conn, {"connection_id": conn, "name": name, "items": 0, "streams": []})
        node["streams"].append({"stream": stream, "items": n, "raw": raws.get((conn, stream), 0), "no_text": int(empty or 0),
                                "last_fetched_at": str(fetched) if fetched else None,
                                "latest_published_at": str(published) if published else None})
        node["items"] += n
        source["items"] += n
    out = []
    for source in sorted(tree.values(), key=lambda s: -s["items"]):
        conns = sorted(source.pop("connections").values(), key=lambda c: (c["name"] or "").lower())
        for c in conns:
            c["streams"].sort(key=lambda s: s["stream"])
        out.append({**source, "connections": conns})
    return out


@router.get("/fetched/{connection_id}/{stream}")
def fetched_items(connection_id: str, stream: str, q: str | None = None, limit: int = 50, offset: int = 0,
                  p: Principal = Depends(permission("console:view_connectors"))):
    """The items one connection's stream produced, newest first; ``q`` matches the title."""
    from sqlalchemy import func

    from db.platform_models import SourceItem

    limit, offset = max(1, min(limit, 200)), max(0, offset)
    with SessionLocal() as db:
        if db.get(Connection, connection_id) is None:
            raise HTTPException(404, "Connection not found")
        where = [SourceItem.connection_id == connection_id, SourceItem.stream == stream]
        if q:
            where.append(SourceItem.title.ilike(f"%{q.strip()}%"))
        total = db.scalar(select(func.count()).select_from(SourceItem).where(*where))
        rows = db.scalars(select(SourceItem).where(*where)
                          .order_by(SourceItem.published_at.desc().nulls_last(), SourceItem.item_id)
                          .limit(limit).offset(offset)).all()
        return {"total": total, "limit": limit, "offset": offset,
                "items": [{"item_id": i.item_id, "title": i.title, "url": i.url or i.canonical_url, "kind": i.kind,
                           "published_at": str(i.published_at) if i.published_at else None,
                           "fetched_at": str(i.fetched_at), "text_length": len(i.text or ""),
                           "entities": len(i.entities or [])} for i in rows]}


class Active(BaseModel):
    active: bool


def set_connection_active(db, connection, active, principal):
    from services import audit
    from services.kg.reconcile import channel_for_connection
    from services.kg.register import current_status
    from db.types import now
    if active and (connection.meta or {}).get("management_archived"):
        raise HTTPException(409, "Restore the archived connection before enabling it")
    if active and connection.category == "mcp":
        from urllib.parse import urlsplit
        endpoint = urlsplit((connection.config or {}).get("url", ""))
        if endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username or endpoint.password:
            raise HTTPException(422, "Configure a remote HTTP(S) server URL without embedded credentials before enabling")
        if not (connection.meta or {}).get("categories"):
            raise HTTPException(422, "Configure at least one MCP category before enabling")
    if active and connection.category != "mcp":
        from infra.connectors.registry import get_connector_class
        from infra.connectors.secrets import decrypt_all
        from jsonschema import Draft202012Validator, ValidationError
        try:
            spec = get_connector_class(connection.connector_type).spec
        except KeyError:
            spec = None
        if spec:
            try:
                Draft202012Validator(spec.config_schema).validate({**(connection.config or {}), **decrypt_all(connection.secrets or {})})
            except (ValidationError, ValueError) as exc:
                raise HTTPException(422, "Configure valid source settings and all required credentials before enabling") from exc
    channel = channel_for_connection(db, connection)
    if channel:
        if active and (channel.status == "retired" or current_status(db, channel.node_id) not in ("core", "watch")):
            raise HTTPException(409, "Restore this channel and its entity in the register before enabling it")
        channel.status = "active" if active else "paused"
    connection.is_enabled = active
    connection.updated_at = now()
    audit.record(db, actor=principal.actor, action="connector:set_active", target=connection.connection_id, detail={"active": active})


@router.patch("/connectors/{cid}")
def connector_active(cid: str, body: Active, p: Principal = Depends(permission("console:manage_connectors"))):
    with SessionLocal() as db:
        connection = db.get(Connection, cid, with_for_update=True)
        if not connection:
            raise HTTPException(404, "connection not found")
        set_connection_active(db, connection, body.active, p)
        db.commit()
    return {"ok": True}


@router.get("/experiments")
def experiments(p: Principal = Depends(permission("console:view_evals"))):
    with SessionLocal() as db:
        return rows([{"id": t.id, "hypothesis": t.hypothesis, "metric": t.metric, "decision": t.decision,
                      "champion": t.champion, "challenger": t.challenger, "reason": t.reason,
                      "created_at": t.created_at} for t in db.scalars(select(Trial).where(Trial.decision != "archived").order_by(Trial.created_at.desc()).limit(500))])


@router.get("/config")
def configs(kind: Literal["prompt", "skill", "agent", "model_profile"] = "prompt",
            p: Principal = Depends(permission("console:access"))):
    required = "console:view_agents" if kind in ("agent", "model_profile") else "console:view_knowledge"
    if required not in permissions(p):
        raise HTTPException(403, f"requires permission {required}")
    with SessionLocal() as db:
        return rows([{"id": r.id, "pack": r.pack, "key": r.key, "version": r.version,
                      "status": r.status, "kind": r.kind, "body": r.body, "author": r.author,
                      "updated_at": r.updated_at} for r in store.list_objects(db, kind=kind)][:1000])


class Draft(BaseModel):
    pack: str = Field(min_length=1, max_length=100)
    key: str = Field(min_length=1, max_length=160)
    kind: Literal["prompt", "skill", "agent", "model_profile"]
    body: dict[str, Any]
    note: str = Field(default="Admin console edit", max_length=1000)


@router.post("/config", status_code=201)
def draft(body: Draft, p: Principal = Depends(permission("console:access"))):
    required = "console:manage_agents" if body.kind in ("agent", "model_profile") else "console:manage_knowledge"
    if required not in permissions(p):
        raise HTTPException(403, f"requires permission {required}")
    try:
        with SessionLocal() as db:
            row = store.propose(db, pack=body.pack, kind=body.kind, key=body.key,
                                body=body.body, author=p.actor, change_note=body.note)
            db.commit()
            return {"id": row.id, "version": row.version, "status": row.status}
    except store.ConfigError as exc:
        raise HTTPException(422, str(exc))


@router.get("/memory")
def memory(p: Principal = Depends(permission("console:view_knowledge"))):
    from db.types import now
    from services.agents_v2.memory import get_prefs, lessons
    return {"preferences": get_prefs(p.user_id), "lessons": lessons(as_of=now(), limit=100)}


@router.put("/memory")
def preferences(body: dict, p: Principal = Depends(permission("console:manage_knowledge"))):
    from services.agents_v2.memory import set_prefs
    if len(str(body)) > 10000:
        raise HTTPException(422, "preferences are too large")
    return set_prefs(p.user_id, **body)


@router.get("/users")
def users(p: Principal = Depends(permission("console:manage_users"))):
    with SessionLocal() as db:
        return rows([{"id": u.user_id, "name": u.name, "email": u.email, "role": m.role,
                      "audiences": m.audiences, "read_only": u.read_only or m.read_only}
                     for u, m in db.execute(select(User, WorkspaceMember).join(WorkspaceMember, WorkspaceMember.user_id == User.user_id)
                     .where(WorkspaceMember.workspace_id == p.workspace_id).limit(1000))])


class UserAccess(BaseModel):
    role: Literal["viewer", "analyst", "operator", "admin"]
    read_only: bool
    audiences: list[str] | None = None


@router.patch("/users/{uid}")
def user_access(uid: str, body: UserAccess, p: Principal = Depends(permission("console:manage_users"))):
    from services import audit
    if uid == p.user_id:
        raise HTTPException(409, "use another administrator to change your own access")
    with SessionLocal() as db:
        from api.workspaces import authorize
        authorize(db, p, p.workspace_id, manage=True)
        user = db.get(User, uid, with_for_update=True)
        if not user:
            raise HTTPException(404, "user not found")
        from db.session_models import WorkspaceMember
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == p.workspace_id,
                                                         WorkspaceMember.user_id == uid))
        if member is None:
            raise HTTPException(404, "member not found")
        from db.workspace_models import Workspace
        from services.workspaces import active_config
        workspace = db.get(Workspace, p.workspace_id, with_for_update=True)
        configured = {a["id"] for a in active_config(db, workspace).body["audiences"]}
        if body.audiences is not None and (not set(body.audiences) <= configured or len(body.audiences) != len(set(body.audiences))):
            raise HTTPException(422, "invalid workspace audience grants")
        if member.role == "admin" and (body.role != "admin" or body.read_only):
            other = db.scalar(select(WorkspaceMember.id).join(User, User.user_id == WorkspaceMember.user_id)
                              .where(WorkspaceMember.workspace_id == p.workspace_id,
                                     WorkspaceMember.role == "admin", WorkspaceMember.read_only.is_(False),
                                     User.read_only.is_(False), WorkspaceMember.user_id != uid).limit(1))
            if other is None:
                raise HTTPException(409, "workspace requires at least one administrator")
        member.role, member.read_only, member.audiences = body.role, body.read_only, body.audiences
        audit.record(db, actor=p.actor, action="user:access", target=uid, detail=body.model_dump())
        db.commit()
    return {"ok": True}


class NewUser(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    name: str = Field(min_length=1, max_length=160)
    role: Literal["viewer", "analyst", "operator", "admin"] = "viewer"
    audiences: list[str] | None = Field(default=None, max_length=100)


@router.post("/users", status_code=201)
def create_user(body: NewUser, p: Principal = Depends(permission("console:manage_users"))):
    from services import audit
    from services.auth import create_user as create
    from services.chat import ident
    email = body.email.strip().lower()
    with SessionLocal() as db:
        from api.workspaces import authorize
        authorize(db, p, p.workspace_id, manage=True)
        if db.scalar(select(User).where(User.email == email)):
            raise HTTPException(409, "an account with this email already exists")
        from db.workspace_models import Workspace
        from services.workspaces import active_config
        settings = active_config(db, db.get(Workspace, p.workspace_id)).body
        audiences = body.audiences if body.audiences is not None else [settings["default_audience"]]
        if not set(audiences) <= {a["id"] for a in settings["audiences"]} or len(audiences) != len(set(audiences)):
            raise HTTPException(422, "invalid workspace audience grants")
        user = create(db, user_id=ident("user"), email=email, role=body.role, name=body.name, audiences=audiences, workspace_id=p.workspace_id)
        audit.record(db, actor=p.actor, action="user:create", target=user.user_id, detail={"role": body.role})
        db.commit()
        return {"id": user.user_id, "email": user.email, "role": user.role}


@router.get("/requests/{cid}")
def request_detail(cid: str, p: Principal = Depends(permission("console:view_requests"))):
    with SessionLocal() as db:
        chat = db.get(Conversation, cid)
        if not chat or chat.workspace_id != p.workspace_id or chat.user_id != p.user_id:
            raise HTTPException(404)
        return rows([{"id": m.id, "role": m.role, "content": m.content, "result": m.result,
                      "feedback": m.feedback} for m in db.scalars(select(ChatMessage)
                      .where(ChatMessage.conversation_id == cid).order_by(ChatMessage.created_at))])


@router.get("/mcp")
def mcp_servers(p: Principal = Depends(permission("console:view_tools"))):
    with SessionLocal() as db:
        return [{"id": c.connection_id, "name": c.name, "enabled": c.is_enabled,
                 "categories": (c.meta or {}).get("categories", []),
                 "read_only": (c.meta or {}).get("read_only", True)}
                for c in db.scalars(select(Connection).where(Connection.category == "mcp")) if not (c.meta or {}).get("management_archived")]


@router.get("/mcp/{category}/tools")
async def mcp_tools(category: str, p: Principal = Depends(permission("console:view_tools"))):
    import asyncio

    from services.agents_v2.mcp_registry import available_categories, available_tools
    if category not in available_categories():
        raise HTTPException(404, "MCP category not found")
    try:
        return await asyncio.wait_for(available_tools(category), timeout=15)
    except Exception:
        raise HTTPException(502, "MCP server could not provide its tool catalog")


@router.get("/mcp/servers/{identifier}/tools")
async def mcp_server_tools(identifier: str, p: Principal = Depends(permission("console:view_tools"))):
    """Explicit discovery for a single saved server, including one not enabled for agents yet."""
    import asyncio
    from services.agents_v2.mcp_registry import server_tools
    with SessionLocal() as db:
        connection = db.get(Connection, identifier)
        if not connection or connection.category != "mcp" or (connection.meta or {}).get("management_archived"):
            raise HTTPException(404, "MCP server not found")
    try:
        return await asyncio.wait_for(server_tools(identifier), timeout=15)
    except Exception:
        raise HTTPException(502, "Could not read this server's tools. Check its URL, transport and credentials.")
