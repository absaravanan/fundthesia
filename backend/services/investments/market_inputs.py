"""Explicit, cited market-price selection for bounded investment calculations."""
from datetime import date, timedelta
from decimal import Decimal, localcontext

from fastapi import HTTPException
from sqlalchemy import select

from db.investment_metric_models import MetricObservation
from services.investments import conditions, metrics


def price(db, identifier, instrument_id, currency, base_currency, fx, cutoff, max_age, shared):
    if identifier is None:
        return None, 'A current cited market price is missing'
    row = db.get(MetricObservation, identifier)
    if row is None or row.recorded_at > cutoff or row.available_at > cutoff:
        raise HTTPException(422, 'A selected market price is unavailable at this cutoff')
    if shared and row.visibility != 'workspace':
        raise HTTPException(422, 'A shared scenario cannot include private market inputs')
    if row.entity_id != instrument_id or row.unit != 'currency_per_share' or row.currency != currency or row.period['kind'] != 'instant' or row.accounting_basis != 'market_price' or row.source_kind != 'reported' or row.value <= 0:
        raise HTTPException(422, 'Select a positive reported instant market_price per-share observation in the instrument currency')
    superseded = select(MetricObservation.supersedes_id).where(MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff,
        MetricObservation.supersedes_id.is_not(None))
    if shared:
        superseded = superseded.where(MetricObservation.visibility == 'workspace')
    corrected = db.scalar(select(MetricObservation.id).where(MetricObservation.supersedes_id == row.id,
        MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff,
        *([MetricObservation.visibility == 'workspace'] if shared else [])).limit(1))
    market_date = date.fromisoformat(row.period['end'])
    if corrected or market_date > cutoff.date() or market_date < cutoff.date() - timedelta(days=max_age) or conditions.source(db, row.evidence_id, cutoff, max_age, shared=shared) is None:
        return None, 'The selected price is corrected, stale, future dated or lacks eligible source support'
    query = select(MetricObservation.id).where(MetricObservation.entity_id == row.entity_id, MetricObservation.metric_id == row.metric_id,
        MetricObservation.period == row.period, MetricObservation.currency == row.currency, MetricObservation.accounting_basis == row.accounting_basis,
        MetricObservation.consolidation_scope == row.consolidation_scope, MetricObservation.source_kind == row.source_kind,
        MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff, MetricObservation.value != row.value,
        MetricObservation.id.not_in(superseded))
    if shared:
        query = query.where(MetricObservation.visibility == 'workspace')
    if db.scalar(query.limit(1)):
        return None, 'Matching market-price observations conflict; reconcile the sources'
    conversion = conversion_rate(db, currency, base_currency, fx, cutoff, max_age, shared)
    if conversion is None:
        return None, 'A compatible explicit current cited FX conversion is missing'
    with localcontext() as context:
        context.prec = 70
        value = row.value * conversion
        if value >= Decimal('1e18'):
            raise HTTPException(422, 'Converted market price exceeds the supported range')
    return {**metrics.observation_view(row, db), 'value': str(row.value), 'currency': row.currency,
        'base_currency_price': str(value), 'base_currency': base_currency, 'market_date': str(market_date),
        'fx': fx.model_dump(mode='json') if fx else None}, None


def conversion_rate(db, currency, base, fx, cutoff, max_age, shared):
    if currency == base:
        if fx is not None:
            raise HTTPException(422, 'Do not include an unused FX conversion for matching currencies')
        return Decimal(1)
    if fx is None:
        return None
    if fx.from_currency != currency or fx.to_currency != base:
        raise HTTPException(422, 'The selected FX conversion must map instrument currency to fund base currency')
    if fx.effective_date > cutoff.date() or fx.effective_date < cutoff.date() - timedelta(days=max_age) or conditions.source(db, fx.evidence_id, cutoff, max_age, shared=shared) is None:
        return None
    return fx.rate
