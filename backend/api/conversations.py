"""Owned conversations, durable chat messages, feedback and reconnectable SSE."""
from __future__ import annotations

import asyncio
import json
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sse_starlette.sse import EventSourceResponse

from api.common import parse_as_of, writer
from db.base import SessionLocal
from db.chat_models import ChatEvent, ChatMessage, ChatTurn, Conversation
from db.types import now
from services.auth import Principal, current_principal
from services.agents_v2 import goals
from services.chat import TASKS, finish, ident, start
from services.chat import research_context as investigation_context
from services.investments import chat_context

router = APIRouter(tags=["conversations"])


class CreateChat(BaseModel):
    research_context: investigation_context.ResearchContext | None = None
    portfolio_context: chat_context.PortfolioContext | None = None
    title: str = Field(default="New chat", min_length=1, max_length=160)
    audience: str | None = Field(default=None, max_length=64)
    as_of: str | None = None


class SendMessage(BaseModel):
    attachment_ids: list[str] = Field(default_factory=list, max_length=20)
    message: str | None = Field(default=None, min_length=1, max_length=50000)
    request_id: str = Field(min_length=1, max_length=100)
    resume: object = None


class GoalBody(BaseModel):
    objective: str = Field(min_length=1, max_length=2000)
    done_when: list[str] = Field(default_factory=list, max_length=8)
    checks: list[Literal["delegation", "research_review_gate"]] = Field(default_factory=list, max_length=4)
    max_turns: int | None = Field(default=None, ge=1, le=20)
    budget_usd: float | None = Field(default=None, ge=0, le=50)


class GoalControl(BaseModel):
    action: Literal["clear", "pause", "resume"]


class Feedback(BaseModel):
    rating: Literal["up", "down"] | None = None
    comment: str = Field(default="", max_length=4000)


def owned(db, cid, p, *, lock=False):
    row = db.get(Conversation, cid, with_for_update=lock)
    if row is None or row.user_id != p.user_id or row.workspace_id != p.workspace_id or row.archived_at is not None:
        raise HTTPException(404, "conversation not found")
    return row


def project(row):
    return jsonable_encoder({"id": row.id, "title": row.title, "audience": row.audience,
                             "as_of": row.as_of, "updated_at": row.updated_at, "archived_at": row.archived_at})


def message_dict(row):
    if row.role == 'context' and (row.result or {}).get('research_context'):
        value = row.result['research_context']
        try:
            fields = investigation_context.ResearchContext.model_fields
            with SessionLocal() as db:
                checked = investigation_context.resolve(db,
                    investigation_context.ResearchContext.model_validate({key: value[key] for key in fields if key in value}),
                    parse_as_of(value['cutoff']))
            return jsonable_encoder({'id': row.id, 'role': row.role, 'content': row.content,
                'result': {'research_context': checked}, 'created_at': row.created_at})
        except HTTPException as exc:
            if exc.status_code not in (403, 404):
                raise
            return jsonable_encoder({'id': row.id, 'role': row.role,
                'content': 'This selected context is unavailable under current access.',
                'result': {'retention_unavailable': True}, 'created_at': row.created_at})
    if row.role == 'assistant':
        from services.evidence.access import require_current_sources
        from services.evidence.store import get
        try:
            with SessionLocal() as db:
                for identifier in (row.result or {}).get('source_evidence_ids', (row.result or {}).get('ev_ids', [])):
                    evidence = get(db, identifier)
                    if evidence is None:
                        raise HTTPException(404, 'Retained response evidence is unavailable')
                    require_current_sources(db, evidence)
        except HTTPException as exc:
            if exc.status_code not in (403, 404, 422):
                raise
            return jsonable_encoder({'id': row.id, 'role': row.role,
                'content': 'This response is unavailable because access to its supporting evidence changed. Start a fresh review with currently permitted inputs.',
                'result': {'retention_unavailable': True}, 'created_at': row.created_at})
    return jsonable_encoder({"id": row.id, "role": row.role, "content": row.content,
                             "result": row.result, "feedback": row.feedback, "created_at": row.created_at})


@router.get("/conversations")
def conversations(q: str = Query(default="", max_length=200), include_archived: bool = False, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        stmt = select(Conversation).where(Conversation.workspace_id == p.workspace_id, Conversation.user_id == p.user_id)
        if not include_archived:
            stmt = stmt.where(Conversation.archived_at.is_(None))
        if q.strip():
            matched = select(ChatMessage.conversation_id).where(ChatMessage.content.ilike(f"%{q.strip()}%"))
            stmt = stmt.where(or_(Conversation.title.ilike(f"%{q.strip()}%"), Conversation.id.in_(matched)))
        return [project(c) for c in db.scalars(stmt.order_by(Conversation.updated_at.desc()).limit(100))]


@router.post("/conversations", status_code=201)
def create(body: CreateChat, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        from db.workspace_models import Workspace
        from services.workspaces import active_config
        settings = active_config(db, db.get(Workspace, p.workspace_id)).body
        audience = body.audience or settings["default_audience"]
        if audience not in p.audiences:
            raise HTTPException(403, "audience not allowed")
        from services.workspaces.runtime import resolve
        runtime = resolve(db)
        row = Conversation(id=ident("chat"), agent_id=f"{runtime.default_pack}/{runtime.default_agent}", workspace_id=p.workspace_id, user_id=p.user_id, title=body.title, audience=audience,
                           as_of=parse_as_of(body.as_of) if body.as_of else None)
        db.add(row)
        db.flush()
        if body.portfolio_context:
            context = chat_context.resolve(db, body.portfolio_context, row.as_of)
            db.add(ChatMessage(id=ident('msg'), conversation_id=row.id, role='context',
                content='Selected portfolio context', result={'portfolio_context': context}))
        if body.research_context:
            context = investigation_context.resolve(db, body.research_context, row.as_of)
            db.add(ChatMessage(id=ident('msg'), conversation_id=row.id, role='context',
                content='Selected investigation context', result={'research_context': context}))
        db.commit()
        return {**project(row), 'portfolio_context': chat_context.selected(db, row.id),
            'research_context': investigation_context.selected(db, row.id, revalidate=True, cutoff=row.as_of)}


@router.get("/conversations/{cid}")
def conversation(cid: str, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        chat = owned(db, cid, p)
        messages = db.scalars(select(ChatMessage).where(ChatMessage.conversation_id == cid)
                             .order_by(ChatMessage.created_at, ChatMessage.id))
        turn = db.scalar(select(ChatTurn).where(ChatTurn.conversation_id == cid, ChatTurn.status == "running"))
        unavailable = False
        try:
            context = investigation_context.selected(db, cid, revalidate=True, cutoff=chat.as_of)
        except HTTPException as exc:
            if exc.status_code not in (403, 404):
                raise
            context, unavailable = None, True
        return {**project(chat), "portfolio_context": chat_context.selected(db, cid),
            'research_context': context, 'research_context_unavailable': unavailable,
            "messages": [message_dict(m) for m in messages], "active_turn": turn.id if turn else None,
            "goal": goals.get(cid)}


@router.post('/research-context/preview')
def preview_research_context(body: investigation_context.ResearchContext, as_of: str | None = None,
        p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        return investigation_context.resolve(db, body, parse_as_of(as_of) if as_of else None)


@router.put('/conversations/{cid}/research-context')
def update_research_context(cid: str, body: investigation_context.ResearchContext | None, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        chat = owned(db, cid, p, lock=True)
        if db.scalar(select(ChatTurn.id).where(ChatTurn.conversation_id == cid, ChatTurn.status == 'running')):
            raise HTTPException(409, 'Stop the active response before changing investigation context')
        context = investigation_context.resolve(db, body, chat.as_of) if body is not None else None
        db.add(ChatMessage(id=ident('msg'), conversation_id=cid, role='context',
            content='Selected investigation context', result={'research_context': context}))
        db.commit()
        return context


@router.put('/conversations/{cid}/portfolio-context')
def portfolio_context(cid: str, body: chat_context.PortfolioContext, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        chat = owned(db, cid, p, lock=True)
        if db.scalar(select(ChatTurn.id).where(ChatTurn.conversation_id == cid, ChatTurn.status == 'running')):
            raise HTTPException(409, 'Stop the active response before changing portfolio context')
        context = chat_context.resolve(db, body, chat.as_of)
        db.add(ChatMessage(id=ident('msg'), conversation_id=cid, role='context',
            content='Selected portfolio context', result={'portfolio_context': context}))
        db.commit()
        return context


@router.patch("/conversations/{cid}")
def rename(cid: str, body: CreateChat, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        chat = owned(db, cid, p, lock=True)
        chat.title, chat.updated_at = body.title, now()
        db.commit()
        return project(chat)


@router.delete("/conversations/{cid}")
def archive(cid: str, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        chat = owned(db, cid, p, lock=True)
        if db.scalar(select(ChatTurn.id).where(ChatTurn.conversation_id == cid, ChatTurn.status == "running")):
            raise HTTPException(409, "stop the active response first")
        chat.archived_at = now()
        db.commit()
    return {"ok": True}


@router.post("/conversations/{cid}/messages", status_code=202)
async def send(cid: str, body: SendMessage, p: Principal = Depends(current_principal)):
    if body.message is None and body.resume is None:
        raise HTTPException(422, "message or resume required")
    if body.message is not None and not body.message.strip():
        raise HTTPException(422, "message cannot be blank")
    if body.message is not None and body.resume is not None:
        raise HTTPException(422, "send message or resume, not both")
    with SessionLocal() as db:
        chat = owned(db, cid, p, lock=True)
        existing = db.scalar(select(ChatTurn).where(ChatTurn.conversation_id == cid, ChatTurn.request_id == body.request_id))
        if existing:
            return {"turn_id": existing.id, "status": existing.status}
        if db.scalar(select(ChatTurn.id).where(ChatTurn.conversation_id == cid, ChatTurn.status == "running")):
            raise HTTPException(409, "conversation already has an active response")
        latest = db.scalar(select(ChatMessage).where(ChatMessage.conversation_id == cid,
            ChatMessage.role == 'assistant').order_by(ChatMessage.created_at.desc()).limit(1))
        pending = (latest.result or {}).get('interrupt') if latest else None
        if body.message is not None and pending and len(pending) == 1:
            challenge = pending[0]
            normalized = body.message.strip().lower().rstrip('.!')
            if isinstance(challenge, dict) and challenge.get('type') == 'approval' and normalized in ('approve', 'yes approve', 'reject', 'no reject'):
                db.add(ChatMessage(id=ident('msg'), conversation_id=cid, role='user', content=body.message))
                body.resume = {'approved': normalized in ('approve', 'yes approve'), 'approval_token': challenge.get('approval_token')}
                body.message = None
            elif isinstance(challenge, dict) and challenge.get('type') == 'ask_user':
                db.add(ChatMessage(id=ident('msg'), conversation_id=cid, role='user', content=body.message))
                body.resume, body.message = body.message, None
        if body.message is None:
            latest = db.scalar(select(ChatMessage).where(ChatMessage.conversation_id == cid,
                               ChatMessage.role == "assistant").order_by(ChatMessage.created_at.desc()).limit(1))
            if not latest or not (latest.result or {}).get("interrupt"):
                raise HTTPException(409, "no pending approval or question")
        if body.attachment_ids:
            from services.chat import attachments
            for identifier in body.attachment_ids:
                attachments.get(db, identifier)
        turn = ChatTurn(id=ident("turn"), conversation_id=cid, request_id=body.request_id)
        db.add(turn)
        if body.message is not None:
            db.add(ChatMessage(id=ident("msg"), conversation_id=cid, role="user", content=body.message, result={"attachment_ids": body.attachment_ids, "attachments": [{"attachment_id": identifier, "filename": attachments.get(db, identifier).filename} for identifier in body.attachment_ids]}))
            if chat.title == "New chat":
                chat.title = body.message[:100]
        chat.updated_at = now()
        db.commit()
    await start(turn.id, p, body.message, body.resume)
    return {"turn_id": turn.id, "status": "running"}


@router.get("/conversations/{cid}/goal")
def get_goal(cid: str, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        owned(db, cid, p)
    return {"goal": goals.get(cid)}


@router.put("/conversations/{cid}/goal")
def set_goal(cid: str, body: GoalBody, p: Principal = Depends(writer)):
    """``/goal <objective>``: set (or replace) the conversation goal. The client then sends the objective as a message
    so the agent starts work; every later turn continues automatically until the goal closes or its budget runs out."""
    with SessionLocal() as db:
        chat = owned(db, cid, p)
        agent_id = chat.agent_id
    try:
        goal = goals.set_goal(cid, body.objective, done_when=body.done_when, checks=list(body.checks),
                              max_turns=body.max_turns, budget_usd=body.budget_usd, set_by="user",
                              user_id=p.user_id, agent_id=agent_id)
    except goals.GoalError as exc:
        raise HTTPException(422, str(exc))
    return {"goal": goal}


@router.post("/conversations/{cid}/goal")
def control_goal(cid: str, body: GoalControl, p: Principal = Depends(writer)):
    """``/goal clear | pause | resume``. After resume the client sends a message to start the next goal turn."""
    with SessionLocal() as db:
        owned(db, cid, p)
    try:
        return {"goal": goals.control(cid, body.action, user_id=p.user_id)}
    except goals.GoalError as exc:
        raise HTTPException(409, str(exc))


@router.get("/conversations/{cid}/turns/{tid}/events")
async def events(cid: str, tid: str, request: Request, after: int = Query(default=0, ge=0),
                 last_event_id: str | None = Header(default=None), p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        owned(db, cid, p)
        turn = db.get(ChatTurn, tid)
        if not turn or turn.conversation_id != cid:
            raise HTTPException(404, "turn not found")
    try:
        cursor = max(after, int(last_event_id or 0))
    except ValueError:
        raise HTTPException(422, "invalid event cursor")

    async def stream():
        nonlocal cursor
        while not await request.is_disconnected():
            with SessionLocal() as db:
                from services.auth import workspace_principal
                workspace_principal(db, p, p.workspace_id)
                owned(db, cid, p)
                rows = list(db.scalars(select(ChatEvent).where(ChatEvent.turn_id == tid, ChatEvent.id > cursor)
                                       .order_by(ChatEvent.id).limit(100)))
                status = db.get(ChatTurn, tid).status
            for row in rows:
                cursor = row.id
                yield {"id": str(row.id), "event": row.event, "data": json.dumps(row.data)}
            if status != "running" and len(rows) < 100:
                return
            await asyncio.sleep(.25)
    return EventSourceResponse(stream(), ping=15)


@router.post("/conversations/{cid}/turns/{tid}/cancel")
async def cancel(cid: str, tid: str, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        owned(db, cid, p)
        turn = db.get(ChatTurn, tid)
        if not turn or turn.conversation_id != cid:
            raise HTTPException(404, "turn not found")
        if turn.status != 'running':
            return {'ok': True, 'status': turn.status}
    task = TASKS.get(tid)
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    finish(tid, "cancelled", "Response stopped. Completed tool actions may still have taken effect.")
    return {"ok": True}


@router.put("/conversations/{cid}/messages/{mid}/feedback")
def feedback(cid: str, mid: str, body: Feedback, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        owned(db, cid, p)
        msg = db.get(ChatMessage, mid)
        if not msg or msg.conversation_id != cid or msg.role != "assistant":
            raise HTTPException(404, "assistant message not found")
        msg.feedback = body.model_dump()
        db.commit()
    return {"ok": True}


@router.get("/quick-prompts")
def quick_prompts(p: Principal = Depends(current_principal)):
    from db.knowledge_models import KnowledgeItem
    with SessionLocal() as db:
        custom = list(db.scalars(select(KnowledgeItem).where(KnowledgeItem.kind == "quick_prompt").order_by(KnowledgeItem.title)))
        from services.workspaces.runtime import resolved_settings
        portfolio = any(view['capability'] == 'portfolio' and view['enabled']
            for view in resolved_settings(db, allow_archived=True)['views'])
        configured = [{"id": item.id, "text": item.text or item.title} for item in custom]
    defaults = [{"id": str(i), "text": text} for i, text in enumerate([
        "What changed in our tracked entities this week?",
        "Compare the evidence for and against our current assessment.",
        "Summarize recent source updates and their limitations.",
        "Help me draft a verified insight for this workspace."])]
    suggestions = []
    if portfolio:
        from api.intel.portfolio import funds
        available = funds(q='', as_of=None, p=p)['funds']
        subject = available[0]['name'] if len(available) == 1 else 'my portfolio'
        suggestions = [
            {'id': 'portfolio-review', 'text': f'Review {subject} and prepare a private review brief.'},
            {'id': 'portfolio-assumptions', 'text': 'Which developments challenge our recorded portfolio assumptions?'},
            {'id': 'portfolio-inputs', 'text': 'What is missing from our valuation and scenario inputs?'},
        ]
    return suggestions + (configured or defaults)


@router.post("/conversations/{cid}/restore")
def restore_conversation(cid: str, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        chat = db.get(Conversation, cid, with_for_update=True)
        if chat is None or chat.user_id != p.user_id or chat.workspace_id != p.workspace_id:
            raise HTTPException(404, "conversation not found")
        chat.archived_at, chat.updated_at = None, now()
        db.commit()
        return project(chat)
