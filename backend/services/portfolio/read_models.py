"""Bounded reads over exact accepted snapshots; page totals are never fund totals."""
import base64
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select

from db.investment_models import PortfolioPosition, PortfolioSnapshot
from db.types import canonical_json, now
from infra.workspace import current_scope
from services.investments import reviews
from services.investments.contracts import Coverage, ImportedPosition, PortfolioSnapshotSummary, PortfolioSnapshotView
from services.portfolio import imports
from services.workspaces.capabilities import require_path
from services.workspaces.runtime import resolved_settings


def require_reader(db, fund_id):
    require_path(resolved_settings(db, allow_archived=True), '/intel/portfolio')
    require_path(resolved_settings(db, pinned=False, allow_archived=True), '/intel/portfolio')
    return imports.require_fund(db, fund_id)


def exact_snapshot(db, fund_id, identifier, cutoff, effective_at=None):
    row = db.get(PortfolioSnapshot, identifier)
    if (row is None or row.workspace_id != current_scope().workspace_id or row.fund_id != fund_id or row.recorded_at > cutoff
            or row.effective_at > (effective_at or cutoff)):
        raise HTTPException(404, 'Selected accepted snapshot is unavailable for this fund and cutoff')
    return row


def statistics(db, identifiers):
    if not identifiers:
        return {}
    rows = db.execute(select(PortfolioPosition.snapshot_id, func.count(PortfolioPosition.id),
        func.sum(PortfolioPosition.weight), func.sum(func.abs(PortfolioPosition.weight)))
        .where(PortfolioPosition.workspace_id == current_scope().workspace_id,
            PortfolioPosition.snapshot_id.in_(identifiers)).group_by(PortfolioPosition.snapshot_id))
    return {identifier: (count, net, gross) for identifier, count, net, gross in rows}


def header(row, statistics, cutoff):
    count, net, gross = statistics.get(row.id, (0, 0, 0))
    coverage = imports.snapshot_coverage(row, net, gross, cutoff)
    return PortfolioSnapshotSummary(**{key: getattr(row, key) for key in ('id', 'fund_id', 'source_name', 'scope', 'effective_at', 'recorded_at',
        'base_currency', 'nav', 'exposure_basis', 'import_id', 'accepted_by', 'input_hash')},
        coverage=coverage, position_count=count).model_dump(mode='json')


def summary(db, fund_id, principal, cutoff, *, effective_at=None, snapshot_id=None, historical=False):
    require_reader(db, fund_id)
    if cutoff > now() or (effective_at and effective_at > now()):
        raise HTTPException(422, 'Portfolio read cutoffs cannot be in the future')
    snapshot = exact_snapshot(db, fund_id, snapshot_id, cutoff, effective_at) if snapshot_id else imports.latest_snapshot(db, fund_id, effective_at or cutoff, cutoff)
    item = header(snapshot, statistics(db, [snapshot.id]), cutoff) if snapshot else None
    if item is not None:
        item['source_provenance'] = imports.provenance(db, snapshot)
    preview = list(db.scalars(select(PortfolioPosition).where(
        PortfolioPosition.workspace_id == current_scope().workspace_id,
        PortfolioPosition.snapshot_id == snapshot.id).order_by(PortfolioPosition.weight.desc()).limit(10))) if snapshot else []
    return reviews.json_value({'fund_id': fund_id, 'snapshot': item, 'knowledge_cutoff': cutoff,
        'positions_preview': [{'instrument_id': row.instrument_id, 'weight': row.weight, 'currency': row.currency} for row in preview],
        'positions_preview_complete': bool(item and item['position_count'] <= 10),
        'effective_at': effective_at or cutoff, 'coverage': item['coverage'] if item else Coverage(holdings_scope='legacy_unreconciled',
            limitations=['No accepted reconciled snapshot; existing holdings may be partial, stale, or sample data']).model_dump(mode='json'),
        'can_import': not historical and not principal.read_only and principal.at_least('operator')
            and (not principal.scopes or 'console:manage_connectors' in principal.scopes)})


def history(db, fund_id, paging, limit, *, effective_at=None):
    require_reader(db, fund_id)
    at = effective_at or paging.cutoff
    if at > now():
        raise HTTPException(422, 'Portfolio effective cutoff cannot be in the future')
    page = paging.finish(db, select(PortfolioSnapshot).where(PortfolioSnapshot.workspace_id == current_scope().workspace_id, PortfolioSnapshot.fund_id == fund_id,
        PortfolioSnapshot.effective_at <= at), PortfolioSnapshot, lambda row: row, limit)
    totals = statistics(db, [row.id for row in page['items']])
    page['items'] = [{**header(row, totals, paging.cutoff), 'source_provenance': imports.provenance(db, row)} for row in page['items']]
    page['ordering'] = 'Newest acceptance first; each snapshot retains its own holdings effective time.'
    return reviews.json_value(page)


def position_view(row):
    return ImportedPosition.model_validate({key: getattr(row, key) for key in ImportedPosition.model_fields}).model_dump(mode='json')


def bounded_snapshot(db, snapshot, cutoff, *, limit=200):
    """Financial calculations require the whole baseline, never a truncated sleeve."""
    totals = statistics(db, [snapshot.id])
    if totals.get(snapshot.id, (0, 0, 0))[0] > limit:
        raise HTTPException(422, f'Scenario coverage exceeds this bounded {limit}-position calculation; no holdings were truncated or normalized')
    rows = list(db.scalars(select(PortfolioPosition).where(PortfolioPosition.workspace_id == snapshot.workspace_id,
        PortfolioPosition.snapshot_id == snapshot.id).order_by(PortfolioPosition.weight.desc(), PortfolioPosition.instrument_id).limit(limit + 1)))
    if len(rows) > limit:
        raise HTTPException(422, 'Scenario baseline exceeds the supported position limit')
    # Preserve the existing frozen-input contract and ordering for supported runs.
    coverage = imports.snapshot_coverage(snapshot, sum((row.weight for row in rows), Decimal(0)),
        sum((abs(row.weight) for row in rows), Decimal(0)), cutoff)
    return PortfolioSnapshotView(**{key: getattr(snapshot, key) for key in ('id', 'fund_id', 'source_name',
        'effective_at', 'recorded_at', 'base_currency', 'nav', 'exposure_basis', 'import_id')},
        positions=[position_view(row) for row in rows], coverage=coverage,
        source_provenance=imports.provenance(db, snapshot)).model_dump(mode='json')


def positions(db, fund_id, snapshot_id, paging, limit, *, sort='weight', direction='desc', query='', asset_class=None, effective_at=None):
    require_reader(db, fund_id)
    if effective_at and effective_at > now():
        raise HTTPException(422, 'Portfolio effective cutoff cannot be in the future')
    snapshot = exact_snapshot(db, fund_id, snapshot_id, paging.cutoff, effective_at)
    expression = select(PortfolioPosition).where(PortfolioPosition.workspace_id == snapshot.workspace_id, PortfolioPosition.snapshot_id == snapshot.id)
    if query:
        pattern = '%' + query.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        expression = expression.where(or_(PortfolioPosition.name.ilike(pattern, escape='\\'),
            PortfolioPosition.ticker.ilike(pattern, escape='\\'), PortfolioPosition.instrument_id.ilike(pattern, escape='\\')))
    if asset_class:
        expression = expression.where(PortfolioPosition.asset_class == asset_class)
    matched_count = db.scalar(select(func.count()).select_from(expression.subquery()))
    column = PortfolioPosition.weight if sort == 'weight' else PortfolioPosition.instrument_id
    if paging.position:
        if paging.position[0] != snapshot.recorded_at:
            raise HTTPException(422, 'The position cursor does not match the accepted snapshot')
        last = db.scalar(select(PortfolioPosition).where(PortfolioPosition.workspace_id == snapshot.workspace_id, PortfolioPosition.snapshot_id == snapshot.id,
            PortfolioPosition.instrument_id == paging.position[1]))
        if last is None:
            raise HTTPException(422, 'Position cursor is unavailable in this accepted snapshot')
        value = last.weight if sort == 'weight' else last.instrument_id
        comparison = column < value if direction == 'desc' else column > value
        expression = expression.where(or_(comparison, and_(column == value,
            PortfolioPosition.instrument_id > last.instrument_id)) if sort == 'weight' else comparison)
    expression = expression.order_by(column.desc() if direction == 'desc' else column.asc(), PortfolioPosition.instrument_id.asc())
    rows = list(db.scalars(expression.limit(limit + 1)))
    cursor = None
    if len(rows) > limit:
        cursor = base64.urlsafe_b64encode(canonical_json({'version': 1, 'at': snapshot.recorded_at.isoformat(),
            'id': rows[limit - 1].instrument_id, 'cutoff': paging.cutoff.isoformat(), 'context': paging.context}).encode()).decode().rstrip('=')
    return reviews.json_value({'snapshot': {**header(snapshot, statistics(db, [snapshot.id]), paging.cutoff),
        'source_provenance': imports.provenance(db, snapshot)},
        'items': [position_view(row) for row in rows[:limit]], 'matched_position_count': matched_count,
        'next_cursor': cursor, 'knowledge_cutoff': paging.cutoff,
        'qualification': 'Coverage totals describe the full accepted snapshot. Filters and pages do not normalize holdings or turn undisclosed positions into zero.'})


def holding(db, snapshot, identifier, *, canonical=False):
    query = select(PortfolioPosition).where(PortfolioPosition.workspace_id == snapshot.workspace_id, PortfolioPosition.snapshot_id == snapshot.id)
    query = query.where(PortfolioPosition.instrument_id == identifier) if canonical else query.where(func.upper(PortfolioPosition.ticker) == identifier.upper())
    rows = list(db.scalars(query.limit(2)))
    if len(rows) > 1:
        raise HTTPException(422, 'Ticker is ambiguous in this accepted snapshot; open the canonical Directory instrument')
    if not rows:
        return None
    row = rows[0]
    return {'ticker': row.ticker or row.instrument_id, 'instrument_id': row.instrument_id, 'weight': float(row.weight),
        'name': row.name, 'asset_class': row.asset_class, 'snapshot_id': snapshot.id, 'since': snapshot.effective_at,
        'source': snapshot.source_name, 'holdings_as_of': snapshot.effective_at.date().isoformat(), 'sample': snapshot.sample}
