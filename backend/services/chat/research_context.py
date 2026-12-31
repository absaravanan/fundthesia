"""Validated subject references, retained privately with the existing conversation."""
from typing import Literal
from urllib.parse import quote

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from db.chat_models import ChatMessage
from db.insight_models import Insight
from db.kg_models import Node
from db.types import now


class ResearchContext(BaseModel):
    model_config = ConfigDict(extra='forbid')
    origin_type: Literal['finding', 'record', 'thesis', 'portfolio_position']
    origin_id: str = Field(min_length=1, max_length=200)
    question: str = Field(default='', max_length=2000)
    fund_id: str | None = Field(default=None, max_length=200)
    snapshot_id: str | None = Field(default=None, max_length=200)


def resolve(db, selection, cutoff=None):
    from services.workspaces.capabilities import require_tool
    require_tool('chat')
    at = cutoff or now()
    records, evidence_ids, portfolio, pack = [], [], None, []
    if selection.origin_type == 'finding':
        row = db.get(Insight, selection.origin_id)
        if row is None or row.available_at is None or row.available_at > at:
            raise HTTPException(404, 'Finding unavailable for this workspace and cutoff')
        title, records, evidence_ids = row.claim, row.entities or [], row.evidence_ids or []
        from services.evidence.store import get
        for identifier in evidence_ids:
            evidence = get(db, identifier)
            if evidence is None or evidence.available_at is None or evidence.available_at > at:
                raise HTTPException(404, 'Selected finding evidence is unavailable at this cutoff')
            from services.evidence.access import require_current_sources
            require_current_sources(db, evidence)
            if len(pack) < 20:
                pack.append({'id': evidence.id, 'kind': evidence.kind,
                    'value': evidence.value if isinstance(evidence.value, (str, int, float)) and len(str(evidence.value)) <= 8000 else None,
                    'value_omitted': not isinstance(evidence.value, (str, int, float)) or len(str(evidence.value)) > 8000,
                    'available_at': evidence.available_at.isoformat()})
        url = '/intel/insight/' + quote(row.id, safe='')
    else:
        row = db.get(Node, selection.origin_id)
        if row is None or row.created_at > at or (selection.origin_type == 'thesis' and row.kind != 'thesis'):
            raise HTTPException(404, 'Record unavailable for this workspace and cutoff')
        from services.workspaces.entities import project
        title, records = project(db, row, as_of=cutoff)['name'], [row.id]
        url = '/intel/entities/' + quote(row.id, safe='')
        if selection.origin_type == 'thesis':
            url = '/intel/theses/' + quote(row.id.removeprefix('thesis:'), safe='')
    if selection.fund_id:
        require_tool('portfolio')
        from services.investments.chat_context import PortfolioContext
        from services.investments.chat_context import resolve as resolve_portfolio
        portfolio = resolve_portfolio(db, PortfolioContext(fund_id=selection.fund_id, snapshot_id=selection.snapshot_id), at)
        if selection.origin_type == 'portfolio_position':
            from db.investment_models import PortfolioPosition
            position = db.scalar(select(PortfolioPosition).where(PortfolioPosition.snapshot_id == portfolio['snapshot_id'],
                PortfolioPosition.instrument_id == selection.origin_id))
            if position is None:
                raise HTTPException(404, 'Position is unavailable in the selected fund snapshot')
            url = '/intel/book/' + quote(selection.origin_id, safe='') + '?fund=' + quote(selection.fund_id, safe='')
            url += '&portfolio_snapshot=' + quote(portfolio['snapshot_id'], safe='')
    elif selection.origin_type == 'portfolio_position' or selection.snapshot_id:
        raise HTTPException(422, 'Select a fund for a portfolio position or snapshot')
    return {**selection.model_dump(), 'title': title, 'record_ids': records, 'evidence_ids': evidence_ids,
        'cutoff': at.isoformat(), 'origin_url': url, 'portfolio_context': portfolio,
        'evidence_pack': pack, 'evidence_pack_complete': len(pack) == len(evidence_ids),
        'summary': f'Investigating {title}; selected evidence available through {at.isoformat()}.',
        'privacy': 'Private investigation. Saving or sharing selected material requires a separate action.'}


def selected(db, conversation_id, *, revalidate=False, cutoff=None):
    messages = db.scalars(select(ChatMessage).where(ChatMessage.conversation_id == conversation_id,
        ChatMessage.role == 'context').order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc()))
    for message in messages:
        value = (message.result or {}).get('research_context')
        if 'research_context' in (message.result or {}) and value is None:
            return None
        if value:
            if revalidate:
                from api.common import parse_as_of
                fields = ResearchContext.model_fields
                return resolve(db, ResearchContext.model_validate({key: value[key] for key in fields if key in value}),
                    cutoff or parse_as_of(value['cutoff']))
            return value
    return None
