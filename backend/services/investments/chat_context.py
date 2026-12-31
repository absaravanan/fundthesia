"""Explicit portfolio context stored as an owned conversation message."""
from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select

from db.chat_models import ChatMessage
from db.investment_models import PortfolioSnapshot
from db.types import now
from services.investments import access
from services.investments.contracts import Contract


class PortfolioContext(Contract):
    fund_id: str = Field(min_length=1, max_length=200)
    snapshot_id: str | None = None


def resolve(db, selection, cutoff=None):
    at = cutoff or now()
    fund = access.node(db, selection.fund_id, 'fund')
    query = select(PortfolioSnapshot).where(PortfolioSnapshot.fund_id == fund.id,
        PortfolioSnapshot.recorded_at <= at, PortfolioSnapshot.effective_at <= at)
    if selection.snapshot_id:
        query = query.where(PortfolioSnapshot.id == selection.snapshot_id)
    snapshot = db.scalar(query.order_by(PortfolioSnapshot.recorded_at.desc()).limit(1))
    if selection.snapshot_id and snapshot is None:
        raise HTTPException(404, 'Selected portfolio snapshot is unavailable for this fund and cutoff')
    return {'fund_id': fund.id, 'fund_name': fund.name, 'snapshot_id': snapshot.id if snapshot else None,
        'holdings_effective_at': snapshot.effective_at.isoformat() if snapshot else None}


def selected(db, conversation_id):
    rows = db.scalars(select(ChatMessage).where(ChatMessage.conversation_id == conversation_id,
        ChatMessage.role == 'context').order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc()))
    research_seen = False
    for row in rows:
        result = row.result or {}
        if 'portfolio_context' in result:
            return result['portfolio_context']
        if 'research_context' in result and not research_seen:
            research_seen = True
            context = result.get('research_context') or {}
            if context.get('portfolio_context'):
                return context['portfolio_context']
    return None
