"""Observation time is separate from the session date and claimed availability."""
import math
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select, text

from db.forecast_evaluation_models import RetainedPriceObservation
from db.platform_models import SourceItem
from db.types import new_id, now, sha256
from services.investments.reviews import marked_add


def retain(db, *, ticker, date, available_at, close, adj_close, source, source_item_id=None, sample=None):
    close = float(close)
    adj_close = float(adj_close) if adj_close is not None else None
    if not close or not math.isfinite(float(close)) or close <= 0 or (adj_close is not None and (not math.isfinite(float(adj_close)) or adj_close <= 0)):
        raise ValueError('Price observations require finite positive close values')
    if source.lower().startswith(('sample', 'fixture', 'test')):
        sample = True
    payload = {'ticker': ticker.upper(), 'date': date.isoformat(), 'available_at': available_at.isoformat(),
        'close': float(close), 'adj_close': float(adj_close) if adj_close is not None else None, 'source': source,
        'source_item_id': source_item_id, 'sample': sample}
    db.execute(text('select pg_advisory_xact_lock(:key)'), {'key': 74_2026_51})
    previous = db.scalar(select(RetainedPriceObservation).where(RetainedPriceObservation.ticker == ticker.upper(),
        RetainedPriceObservation.date == date).order_by(RetainedPriceObservation.recorded_at.desc(), RetainedPriceObservation.id.desc()).limit(1))
    digest = sha256(payload)
    if previous and previous.content_hash == digest:
        return previous
    return marked_add(db, RetainedPriceObservation(id=new_id('rpx'), ticker=ticker.upper(), date=date,
        available_at=available_at, recorded_at=now(), previous_id=previous.id if previous else None, payload=payload, content_hash=digest), 'forecast_evaluation')


def observations(db, ticker, cutoff, *, start, max_rows=1200):
    rows = list(db.scalars(select(RetainedPriceObservation).where(RetainedPriceObservation.ticker == ticker.upper(),
        RetainedPriceObservation.date >= start, RetainedPriceObservation.available_at <= cutoff, RetainedPriceObservation.recorded_at <= cutoff)
        .order_by(RetainedPriceObservation.recorded_at.desc(), RetainedPriceObservation.id.desc()).limit(max_rows + 1)))
    if len(rows) > max_rows:
        raise HTTPException(422, 'Retained price revisions exceed the synchronous evaluation budget')
    latest = {}
    for row in rows:
        if row.content_hash != sha256(row.payload):
            raise HTTPException(409, 'A retained price observation failed integrity verification')
        latest.setdefault(row.date, row)
    return [latest[date] for date in sorted(latest)]


def permitted(db, row):
    item_id = row.payload.get('source_item_id')
    if not item_id:
        return True
    item = db.get(SourceItem, item_id)
    return item is not None and not (item.meta or {}).get('deleted')


def permitted_many(db, records):
    item_ids = {row.payload.get('source_item_id') for row in records} - {None}
    if not item_ids:
        return True
    items = list(db.scalars(select(SourceItem).where(SourceItem.item_id.in_(item_ids))))
    return len(items) == len(item_ids) and not any((item.meta or {}).get('deleted') for item in items)


def forecast_panel(db, forecast, cutoff):
    """No raw-close fallback or implicit history predating retention."""
    from services.workflow.clock import parse_dt
    context = forecast['context']
    start = parse_dt(forecast['t0']).date() - timedelta(days=400)
    panels, inputs, sample = {}, [], False
    for name, ticker in (('stock', forecast['ticker']), ('benchmark', context['benchmark'])):
        records = observations(db, ticker, cutoff, start=start)
        if not permitted_many(db, records):
            return None, 'A retained market source is unavailable', [], False
        if any(row.payload['sample'] is None or (row.payload['sample'] and not forecast['include_samples']) for row in records):
            return None, 'Market observations have sample or unclassified provenance excluded by this protocol', [], False
        if any(row.payload['adj_close'] is None for row in records):
            return None, 'Adjusted price history is incomplete; raw closes are not substituted', [], False
        panels[name] = [(row.date, row.payload['adj_close']) for row in records]
        inputs.extend({'id': row.id, 'content_hash': row.content_hash, 'ticker': row.ticker, 'payload': row.payload,
            'recorded_at': row.recorded_at.isoformat()} for row in records)
        sample = sample or any(row.payload['sample'] for row in records)
    return panels, None, inputs, sample
