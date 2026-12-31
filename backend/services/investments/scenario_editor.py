"""Retained instrument classifications and explicit off-portfolio editor context."""
import re

from fastapi import HTTPException
from sqlalchemy import or_, select

from db.investment_models import PortfolioPosition
from db.kg_models import Node
from db.types import now
from services.investments import access, scenarios
from services.portfolio import read_models


def snapshot(db, identifier, fund_id, cutoff):
    read_models.require_reader(db, fund_id)
    return read_models.exact_snapshot(db, fund_id, identifier, cutoff)


def references(definition):
    return set(row['instrument_id'] for key in ('changes', 'prices', 'liquidity') for row in definition.get(key, [])) | {
        row['instrument_id'] for case in definition.get('cases', []) for row in case.get('shocks', [])}


def extra(db, identifier, baseline, cutoff):
    node = db.get(Node, identifier)
    descriptor = {'instrument_id': identifier, 'name': node.name if node else identifier, 'ticker': None,
        'asset_class': None, 'currency': None, 'weight': None, 'new_to_baseline': True, 'eligible': False, 'reason': None}
    try:
        position = scenarios.instrument_at(db, identifier, cutoff)
        descriptor.update(position)
        if position['asset_class'] not in ('equity', 'stock', 'common_stock', 'cash') or not isinstance(position['currency'], str) or not re.fullmatch('[A-Z]{3}', position['currency']):
            descriptor['reason'] = 'The retained record needs a supported equity/cash classification and ISO currency'
        elif baseline.scope != 'complete_snapshot':
            descriptor['weight'] = None
            descriptor['reason'] = 'Current weight is unobserved in this partial disclosure; it cannot be assumed to be zero'
        else:
            descriptor.update(eligible=True, weight='0', weight_basis='Absent from a complete accepted snapshot')
    except HTTPException as exc:
        if exc.status_code not in (404, 422):
            raise
        descriptor['reason'] = str(exc.detail)
    return descriptor


def context(db, fund_id, snapshot_id, revision_id, cutoff):
    if cutoff > now():
        raise HTTPException(422, 'Scenario editor context cannot use a future knowledge cutoff')
    access.node(db, fund_id, 'fund')
    baseline = snapshot(db, snapshot_id, fund_id, cutoff)
    source = scenarios.revision(db, revision_id, cutoff) if revision_id else None
    if source and source.fund_id != fund_id:
        raise HTTPException(422, 'The selected scenario belongs to a different fund')
    view = read_models.bounded_snapshot(db, baseline, cutoff)
    positions = [{**row, 'new_to_baseline': False, 'eligible': True, 'reason': None} for row in view['positions']]
    if source:
        selected = references(source.definition)
        present = {row['instrument_id'] for row in positions}
        positions.extend(extra(db, identifier, baseline, cutoff) for identifier in sorted(selected - present))
    if len(positions) > 400:
        raise HTTPException(422, 'Scenario editor context exceeds the bounded baseline/input comparison')
    return {'snapshot': view, 'positions': positions, 'source_revision_id': source.id if source else None,
        'can_add_instrument': baseline.scope == 'complete_snapshot',
        'qualification': 'Saved references remain visible. Unclassified or unobserved positions require explicit removal or reconciliation; they are never silently dropped.'}


def options(db, fund_id, snapshot_id, cutoff, query, after, limit):
    baseline = snapshot(db, snapshot_id, fund_id, cutoff)
    selection = select(Node).where(Node.kind == 'instrument', Node.redirect_to.is_(None), Node.created_at <= cutoff)
    if query:
        selection = selection.where(or_(Node.name.contains(query, autoescape=True), Node.id.contains(query, autoescape=True),
            Node.attrs['ticker'].astext.contains(query, autoescape=True)))
    if after:
        selection = selection.where(Node.id > after)
    rows = list(db.scalars(selection.order_by(Node.id).limit(limit + 1)))
    present = {row.instrument_id: read_models.position_view(row) for row in db.scalars(select(PortfolioPosition).where(
        PortfolioPosition.workspace_id == baseline.workspace_id, PortfolioPosition.snapshot_id == baseline.id,
        PortfolioPosition.instrument_id.in_([row.id for row in rows[:limit]])))}
    return {'instruments': [({**present[row.id], 'eligible': True, 'new_to_baseline': False, 'reason': None} if row.id in present
        else extra(db, row.id, baseline, cutoff)) | {'in_baseline': row.id in present} for row in rows[:limit]],
        'next_after': rows[limit - 1].id if len(rows) > limit else None,
        'can_add_instrument': baseline.scope == 'complete_snapshot',
        'qualification': 'Choose an explicitly classified Directory record. Zero current weight is inferred only from a complete accepted snapshot.'}
