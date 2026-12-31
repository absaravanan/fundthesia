"""Scoped model heads and explicit saved results; no mixed-method fund valuation."""
import base64

from fastapi import HTTPException
from sqlalchemy import func, select

from db.investment_models import PortfolioPosition, PortfolioSnapshot
from db.investment_valuation_models import ValuationModelRevision, ValuationRun
from db.types import canonical_json
from services.investments import access, report_retention, valuation
from services.portfolio.imports import latest_snapshot

EQUITIES = ('equity', 'stock', 'common_stock')


def heads(cutoff, *, fund_id=None):
    ranked = select(ValuationModelRevision.id, func.row_number().over(
        partition_by=(ValuationModelRevision.workspace_id, ValuationModelRevision.model_id),
        order_by=(ValuationModelRevision.recorded_at.desc(), ValuationModelRevision.id.desc())).label('version'))
    ranked = ranked.where(ValuationModelRevision.recorded_at <= cutoff)
    if fund_id:
        ranked = ranked.where(ValuationModelRevision.fund_id == fund_id)
    ranked = ranked.subquery()
    return select(ValuationModelRevision).join(ranked, ValuationModelRevision.id == ranked.c.id).where(ranked.c.version == 1)


def models_query(cutoff, *, fund_id=None, instrument_id=None, thesis_id=None, published_assumption_id=None, current_only=False):
    query = heads(cutoff, fund_id=fund_id) if current_only else select(ValuationModelRevision).where(ValuationModelRevision.recorded_at <= cutoff)
    if fund_id:
        query = query.where(ValuationModelRevision.fund_id == fund_id)
    if instrument_id:
        query = query.where(ValuationModelRevision.instrument_id == instrument_id)
    if thesis_id:
        query = query.where(ValuationModelRevision.assumptions.contains([{'payload': {'thesis_id': thesis_id}}]))
    if published_assumption_id:
        query = query.where(ValuationModelRevision.assumptions.contains([{'published_assumption_id': published_assumption_id}]))
    return query


def latest_runs(db, model_ids, cutoff):
    if not model_ids:
        return {}
    ranked = select(ValuationRun.id, func.row_number().over(
        partition_by=(ValuationRun.workspace_id, ValuationRun.model_revision_id),
        order_by=(ValuationRun.recorded_at.desc(), ValuationRun.id.desc())).label('version')).where(
            ValuationRun.model_revision_id.in_(model_ids), ValuationRun.recorded_at <= cutoff, ValuationRun.knowledge_cutoff <= cutoff).subquery()
    rows = db.scalars(select(ValuationRun).join(ranked, ValuationRun.id == ranked.c.id).where(ranked.c.version == 1))
    return {row.model_revision_id: row for row in rows}


def input_links(model):
    cases = {row['name']: row for row in model.definition['cases']}
    links = []
    for link in model.assumptions:
        payload = link['payload']
        links.append({key: link[key] for key in ('published_assumption_id', 'case', 'field', 'rationale')} | {
            'thesis_id': payload.get('thesis_id'), 'title': payload.get('title'), 'statement': payload.get('statement'),
            'published_at': link['published_at'], 'expectation': payload.get('expectation'),
            'model_input_value': cases.get(link['case'], {}).get(link['field']),
            'attribution': 'An analyst-declared relationship; the approved expectation is not automatically substituted into the model input.'})
    return links


def model_summary(db, row, run, cutoff, *, snapshot_id=None):
    result = {key: getattr(row, key) for key in ('id', 'model_id', 'previous_id', 'fund_id', 'instrument_id', 'title', 'visibility', 'recorded_at', 'sample_inputs')}
    result['sample_inputs'] = valuation.model_view(db, row)['sample_inputs']
    result.update(template=row.definition['template'], currency=row.definition['currency'], input_links=input_links(row), latest_run=None)
    if run:
        try:
            frozen = valuation.run_view(db, run)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            result['latest_run_unavailable'] = True
            return result
        result['latest_run'] = {key: frozen[key] for key in ('id', 'model_revision_id', 'recorded_at', 'knowledge_cutoff', 'content_hash', 'result')}
        result['latest_run'].update(snapshot_id=frozen['inputs']['snapshot']['id'],
            holdings_effective_at=frozen['inputs']['snapshot']['effective_at'], sample_inputs=frozen['inputs']['sample_inputs'],
            matches_selected_snapshot=frozen['inputs']['snapshot']['id'] == snapshot_id if snapshot_id else None,
            price_date=frozen['inputs']['price_date'], dependency_status=valuation.run_status(db, run, cutoff))
    return result


def linked_models(db, paging, *, fund_id, thesis_id, limit):
    access.node(db, fund_id, 'fund')
    access.node(db, thesis_id, 'thesis')
    query = models_query(paging.cutoff, fund_id=fund_id, thesis_id=thesis_id, current_only=True)
    # First page model identities, then one scoped latest-run query for that page.
    page = paging.finish(db, query, ValuationModelRevision, lambda row: row, limit)
    rows = page['items']
    runs = latest_runs(db, [row.id for row in rows], paging.cutoff)
    page['items'] = report_retention.visible(rows, lambda row: model_summary(db, row, runs.get(row.id), paging.cutoff))
    page['unavailable_count'] = len(rows) - len(page['items'])
    return page


def candidate_models(db, paging, *, fund_id, snapshot_id, limit):
    access.node(db, fund_id, 'fund')
    snapshot = db.get(PortfolioSnapshot, snapshot_id)
    if snapshot is None or snapshot.fund_id != fund_id or snapshot.recorded_at > paging.cutoff or snapshot.effective_at > paging.cutoff:
        raise HTTPException(404, 'Selected accepted snapshot is unavailable at this cutoff')
    disclosed = select(PortfolioPosition.instrument_id).where(PortfolioPosition.snapshot_id == snapshot.id)
    query = heads(paging.cutoff, fund_id=fund_id).where(ValuationModelRevision.instrument_id.not_in(disclosed))
    page = paging.finish(db, query, ValuationModelRevision, lambda row: row, limit)
    rows = page['items']
    runs = latest_runs(db, [row.id for row in rows], paging.cutoff)
    page['items'] = report_retention.visible(rows, lambda row: model_summary(db, row, runs.get(row.id), paging.cutoff, snapshot_id=snapshot.id))
    page['unavailable_count'] = len(rows) - len(page['items'])
    page['snapshot_id'] = snapshot.id
    page['qualification'] = ('These models are absent from the complete accepted snapshot and are excluded from held-weight coverage.'
        if snapshot.scope == 'complete_snapshot' else 'These models are outside the disclosed holdings. Their current weights are unknown and are excluded from held-weight coverage.')
    return page


def portfolio(db, fund_id, snapshot_id, paging, limit):
    access.node(db, fund_id, 'fund')
    snapshot = db.get(PortfolioSnapshot, snapshot_id) if snapshot_id else latest_snapshot(db, fund_id, paging.cutoff, paging.cutoff)
    if snapshot is None:
        if snapshot_id:
            raise HTTPException(404, 'Selected accepted portfolio snapshot is unavailable')
        return {'snapshot': None, 'coverage': None, 'items': [], 'next_cursor': None, 'knowledge_cutoff': paging.cutoff,
            'qualification': 'Accept a portfolio snapshot before reviewing holding-level model coverage.'}
    if snapshot.fund_id != fund_id or snapshot.recorded_at > paging.cutoff or snapshot.effective_at > paging.cutoff:
        raise HTTPException(404, 'Selected accepted portfolio snapshot is unavailable for this fund and cutoff')
    current_ids = heads(paging.cutoff, fund_id=fund_id).with_only_columns(ValuationModelRevision.id).subquery()
    visible_model = select(ValuationModelRevision.id).where(ValuationModelRevision.id.in_(select(current_ids.c.id)),
        ValuationModelRevision.instrument_id == PortfolioPosition.instrument_id, ValuationModelRevision.fund_id == fund_id).exists()
    all_positions = select(func.count(PortfolioPosition.id)).where(PortfolioPosition.snapshot_id == snapshot.id)
    equities = [PortfolioPosition.snapshot_id == snapshot.id, PortfolioPosition.asset_class.in_(EQUITIES)]
    position_count = db.scalar(all_positions)
    equity_count, equity_gross = db.execute(select(func.count(PortfolioPosition.id), func.coalesce(func.sum(func.abs(PortfolioPosition.weight)), 0)).where(*equities)).one()
    modeled_count, modeled_gross = db.execute(select(func.count(PortfolioPosition.id), func.coalesce(func.sum(func.abs(PortfolioPosition.weight)), 0)).where(*equities, visible_model)).one()
    query = select(PortfolioPosition).where(PortfolioPosition.snapshot_id == snapshot.id)
    if paging.position:
        query = query.where(PortfolioPosition.id < paging.position[1])
    positions = list(db.scalars(query.order_by(PortfolioPosition.id.desc()).limit(limit + 1)))
    next_cursor = None
    if len(positions) > limit:
        last = positions[limit - 1]
        next_cursor = base64.urlsafe_b64encode(canonical_json({'version': 1, 'at': snapshot.recorded_at.isoformat(),
            'id': last.id, 'cutoff': paging.cutoff.isoformat(), 'context': paging.context}).encode()).decode().rstrip('=')
    positions = positions[:limit]
    ids = [row.instrument_id for row in positions]
    model_count_rows = db.execute(select(ValuationModelRevision.instrument_id, func.count(ValuationModelRevision.id)).where(
        ValuationModelRevision.id.in_(select(current_ids.c.id)), ValuationModelRevision.instrument_id.in_(ids)).group_by(ValuationModelRevision.instrument_id))
    model_counts = dict(model_count_rows.all())
    ranked = select(ValuationModelRevision.id, func.row_number().over(partition_by=ValuationModelRevision.instrument_id,
        order_by=(ValuationModelRevision.recorded_at.desc(), ValuationModelRevision.id.desc())).label('per_position')).where(
            ValuationModelRevision.id.in_(select(current_ids.c.id)), ValuationModelRevision.instrument_id.in_(ids)).subquery()
    models = list(db.scalars(select(ValuationModelRevision).join(ranked, ValuationModelRevision.id == ranked.c.id).where(ranked.c.per_position <= 2)
        .order_by(ValuationModelRevision.recorded_at.desc(), ValuationModelRevision.id.desc())))
    runs = latest_runs(db, [row.id for row in models], paging.cutoff)
    by_instrument, selected_counts = {}, {}
    for model in models:
        selected_counts[model.instrument_id] = selected_counts.get(model.instrument_id, 0) + 1
        visible = report_retention.visible([model], lambda row: model_summary(db, row, runs.get(row.id), paging.cutoff, snapshot_id=snapshot.id))
        by_instrument.setdefault(model.instrument_id, []).extend(visible)
    return {'snapshot': {key: getattr(snapshot, key) for key in ('id', 'fund_id', 'source_name', 'scope', 'effective_at', 'recorded_at', 'base_currency', 'exposure_basis', 'sample')},
        'coverage': {'accepted_position_count': position_count, 'supported_equity_position_count': equity_count,
            'equity_positions_with_visible_model': modeled_count, 'known_equity_gross_weight': equity_gross,
            'gross_weight_with_visible_model': modeled_gross, 'equity_positions_without_visible_model': equity_count - modeled_count,
            'portfolio_valuation': None, 'qualification': 'Coverage counts recorded current model lineages authorized for this account; source withdrawal can make their contents unavailable. These are inventory counts, not source-eligible valuation coverage. Counts apply only to model lineages on disclosed accepted equity holdings. A model may be incomplete or have no run. Candidate models and undisclosed holdings are excluded; weights are not normalized. Values, horizons, methods and currencies are not aggregated into a fund valuation or return.'},
        'items': [{**{key: getattr(position, key) for key in ('instrument_id', 'name', 'ticker', 'asset_class', 'currency', 'weight')},
            'supported': position.asset_class in EQUITIES, 'model_count': model_counts.get(position.instrument_id, 0),
            'models': by_instrument.get(position.instrument_id, []),
            'unavailable_models_in_selection': selected_counts.get(position.instrument_id, 0) - len(by_instrument.get(position.instrument_id, []))} for position in positions],
        'models_per_position_limit': 2, 'knowledge_cutoff': paging.cutoff, 'next_cursor': next_cursor}
