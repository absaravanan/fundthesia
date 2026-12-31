"""Separate frozen forecast cohorts; no count-only promotion or calibrated badge."""
from datetime import timezone
from math import isfinite

from fastapi import HTTPException
from sqlalchemy import select

from db.eval_models import EvalRun
from db.forecast_evaluation_models import ForecastEvaluationCohort as Cohort
from db.forecast_evaluation_models import ForecastEvaluationProtocol as Protocol
from db.forecast_evaluation_models import ForecastEvaluationResult as Result
from db.insight_models import DecisionLog
from db.types import canonical_json, new_id, now, sha256
from services.evals import research
from services.evals.forecast_metrics import BOOTSTRAP, measure
from services.evals.settle import compute_outcome
from services.features import retained_prices
from services.investments import access, conditions, reviews
from services.investments.report_inputs import shared_finding_ids
from services.verify.ledger import decision_fields
from services.workflow.clock import parse_dt

KEY = 'forecast_evaluation'
CONVENTIONS = {'probability_event': 'direction_matches_scaled_abnormal_bucket/v1',
    'horizon_unit': 'trading_observations', 'weighting': 'equal_story_then_equal_forecast_within_story',
    'settlement_method': 'market_model_scaled_abnormal_return/v2', 'calibration_bins': 5,
    'bootstrap': BOOTSTRAP, 'forecast_selection': 'All eligible captures in the registered emission window, including repeated calls within each story block',
    'reference': 'A preregistered constant probability supplied by the protocol author; it is not an independently verified population base rate'}


def get_protocol(db, identifier, cutoff=None, *, lock=False):
    query = select(Protocol).where(Protocol.id == identifier, Protocol.recorded_at <= (cutoff or now()))
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, 'Forecast evaluation protocol not found')
    if sha256(row.settings) != row.protocol_hash:
        raise HTTPException(409, 'The retained forecast protocol failed integrity verification')
    return row


def view(row):
    return {column.name: getattr(row, column.name) for column in row.__table__.columns if column.name not in ('workspace_id', 'request_hash', 'idempotency_key')}


def register(db, body, principal):
    research.writer(db, principal, shared=body.visibility == 'workspace')
    # The additive published-channel default preserves existing request hashes.
    digest = sha256(body.model_dump(mode='json', exclude={'forecast_channel'} if body.forecast_channel == 'published' else set()))
    existing = db.scalar(select(Protocol).where(Protocol.owner_id == principal.user_id, Protocol.idempotency_key == body.idempotency_key))
    if existing and existing.request_hash != digest:
        raise HTTPException(409, 'This idempotency key belongs to a different forecast protocol')
    if existing:
        return view(existing)
    access.node(db, body.fund_id, 'fund')
    if body.declared_training_cutoff > now():
        raise HTTPException(422, 'A declared completed training cutoff cannot be in the future')
    if body.mode == 'prospective' and body.window_start <= now():
        raise HTTPException(422, 'Prospective forecast registration must precede the forecast emission window')
    if body.mode == 'retrospective' and body.outcome_cutoff > now():
        raise HTTPException(422, 'A retrospective forecast/outcome observation period must have ended')
    settings = body.model_dump(mode='json', exclude={'idempotency_key'}) | {'conventions': CONVENTIONS}
    row = Protocol(id=new_id('fep'), fund_id=body.fund_id, settings=settings, protocol_hash=sha256(settings),
        recorded_at=now(), owner_id=principal.user_id, visibility=body.visibility, idempotency_key=body.idempotency_key, request_hash=digest)
    return view(reviews.marked_add(db, row, KEY))


def source_allowed(db, entry):
    if db.scalar(select(DecisionLog.id).where(DecisionLog.id == entry['id'], DecisionLog.insight_id.in_(shared_finding_ids()))) is None:
        return False
    return all(conditions.source(db, eid, now(), 36500, shared=True) is not None for eid in entry['context']['evidence_ids'])


def checked_cohort(db, protocol, cutoff=None):
    row = db.scalar(select(Cohort).where(Cohort.protocol_id == protocol.id, Cohort.recorded_at <= (cutoff or now())))
    if row is None:
        return None
    if sha256(row.inputs) != row.content_hash or row.inputs['protocol_hash'] != protocol.protocol_hash:
        raise HTTPException(409, 'The retained forecast cohort failed integrity verification')
    if any(not source_allowed(db, entry) for entry in row.inputs['forecasts']):
        raise HTTPException(410, 'A frozen forecast source is no longer available for this reader')
    return row


def own(db, protocol, principal):
    research.writer(db, principal, shared=protocol.visibility == 'workspace')
    if protocol.owner_id != principal.user_id:
        raise HTTPException(403, 'Only the registered protocol owner can freeze or finalize its forecast evaluation')


def freeze(db, identifier, principal):
    protocol = get_protocol(db, identifier, lock=True)
    own(db, protocol, principal)
    existing = checked_cohort(db, protocol)
    if existing:
        return view(existing)
    settings = protocol.settings
    cutoff = parse_dt(settings['window_end'])
    if cutoff > now():
        raise HTTPException(409, 'Wait until the forecast emission window ends before freezing its cohort')
    query = select(DecisionLog).where(DecisionLog.frozen_at >= parse_dt(settings['window_start']), DecisionLog.frozen_at < cutoff,
        DecisionLog.source == settings['source'], DecisionLog.horizon_days == settings['horizon_days'],
        DecisionLog.ticker.in_(settings['tickers']), DecisionLog.direction.in_(settings['directions']),
        DecisionLog.insight_id.in_(shared_finding_ids()))
    if settings['prompt_refs']:
        query = query.where(DecisionLog.prompt_ref.in_(settings['prompt_refs']))
    rows = list(db.scalars(query.order_by(DecisionLog.frozen_at, DecisionLog.seq).limit(1001)))
    if len(rows) > 1000:
        raise HTTPException(422, 'This forecast cohort exceeds the synchronous 1000-capture budget')
    excluded = {key: 0 for key in ('legacy_capture', 'integrity', 'unqualified_context', 'channel', 'not_forward', 'unknown_probability', 'sample', 'source_unavailable')}
    forecasts = []
    for row in rows:
        context = row.forecast_context or {}
        reason = None
        if row.capture_version != 2:
            reason = 'legacy_capture'
        elif sha256(row.prev_hash + '|' + canonical_json(decision_fields(row))) != row.row_hash:
            reason = 'integrity'
        elif not row.namespace.startswith('live:') or not context.get('source_eligible') or not context.get('story_id') or not context.get('benchmark') or (
                context.get('probability_event') != CONVENTIONS['probability_event'] or context.get('settlement_method') != CONVENTIONS['settlement_method']):
            reason = 'unqualified_context'
        elif (row.source == 'judge' and 'shadow' not in context) or bool(context.get('shadow')) != (settings.get('forecast_channel', 'published') == 'shadow'):
            reason = 'channel'
        elif row.t0.astimezone(timezone.utc).date() <= row.frozen_at.astimezone(timezone.utc).date():
            reason = 'not_forward'
        elif row.p is None or not isfinite(row.p) or not 0 <= row.p <= 1:
            reason = 'unknown_probability'
        elif context.get('sample_inputs') and not settings['include_samples']:
            reason = 'sample'
        entry = {'id': row.id, 'seq': row.seq, 'finding_id': row.insight_id, 'story_id': context.get('story_id'),
            'ticker': row.ticker, 'direction': row.direction, 'p': row.p, 'horizon_days': row.horizon_days,
            'frozen_at': row.frozen_at.isoformat(), 't0': row.t0.isoformat(), 'prompt_ref': row.prompt_ref,
            'context': context, 'capture_hash': row.row_hash, 'include_samples': settings['include_samples']}
        if reason is None and not source_allowed(db, entry):
            reason = 'source_unavailable'
        if reason:
            excluded[reason] += 1
        else:
            forecasts.append(entry)
    if len({row['story_id'] for row in forecasts}) > 500:
        raise HTTPException(422, 'This cohort exceeds the 500-story cluster budget')
    inputs = {'protocol_hash': protocol.protocol_hash, 'forecasts': forecasts, 'exclusions': excluded,
        'sample_inputs': any(row['context'].get('sample_inputs') for row in forecasts),
        'coverage': 'Only retained version-2 source-supported workspace forecasts matching the registered selectors; legacy or unobservable captures are excluded, never silently converted.'}
    row = Cohort(id=new_id('fec'), protocol_id=protocol.id, inputs=inputs, content_hash=sha256(inputs),
        owner_id=protocol.owner_id, visibility=protocol.visibility, recorded_at=now())
    return view(reviews.marked_add(db, row, KEY))


def checked_result(db, row, cohort, cutoff=None):
    if sha256(row.inputs) != row.content_hash or row.inputs['cohort_hash'] != cohort.content_hash:
        raise HTTPException(409, 'The retained forecast result failed integrity verification')
    run = db.get(EvalRun, row.eval_run_id)
    if run is None or run.fingerprint != sha256(row.inputs['fingerprint_inputs']) or run.metrics != row.inputs['metrics']:
        raise HTTPException(409, 'The retained forecast evaluation run failed integrity verification')
    from db.forecast_evaluation_models import RetainedPriceObservation
    from db.platform_models import SourceItem
    ids = [source['id'] for source in row.inputs['price_inputs']]
    observations = list(db.scalars(select(RetainedPriceObservation).where(RetainedPriceObservation.id.in_(ids)))) if ids else []
    expected = {source['id']: source for source in row.inputs['price_inputs']}
    if any(observation.content_hash != expected[observation.id]['content_hash'] or observation.payload != expected[observation.id]['payload'] for observation in observations):
        raise HTTPException(409, 'A retained forecast price input differs from its frozen capture')
    item_ids = {observation.payload.get('source_item_id') for observation in observations} - {None}
    allowed_items = set(db.scalars(select(SourceItem.item_id).where(SourceItem.item_id.in_(item_ids)))) if item_ids else set()
    deleted = set(db.scalars(select(SourceItem.item_id).where(SourceItem.item_id.in_(item_ids), SourceItem.meta['deleted'].as_boolean().is_(True)))) if item_ids else set()
    if len(observations) != len(ids) or allowed_items != item_ids or deleted:
        raise HTTPException(410, 'A retained forecast market observation is no longer available for this reader')
    newer = list(db.scalars(select(RetainedPriceObservation.previous_id).where(RetainedPriceObservation.previous_id.in_(ids),
        RetainedPriceObservation.recorded_at <= (cutoff or now())))) if ids else []
    return view(row) | {'current_status': {'superseded_market_inputs': len(newer),
        'message': 'Later market corrections are available; this result retains its original observations and metrics.' if newer else None}}


def finalize(db, identifier, principal):
    protocol = get_protocol(db, identifier, lock=True)
    own(db, protocol, principal)
    cohort = checked_cohort(db, protocol)
    if cohort is None:
        raise HTTPException(409, 'Freeze the forecast cohort before observing its outcomes')
    existing = db.scalar(select(Result).where(Result.cohort_id == cohort.id))
    if existing:
        return checked_result(db, existing, cohort)
    settings = protocol.settings
    cutoff = parse_dt(settings['outcome_cutoff'])
    if cutoff > now():
        raise HTTPException(409, 'Wait until the registered outcome observation cutoff before finalizing')
    outcomes, resolved, price_inputs, panel_cache = [], [], {}, {}
    sample_inputs = cohort.inputs['sample_inputs']
    for entry in cohort.inputs['forecasts']:
        cache_key = (entry['ticker'], entry['context']['benchmark'], parse_dt(entry['t0']).date())
        if cache_key not in panel_cache:
            panel_cache[cache_key] = retained_prices.forecast_panel(db, entry, cutoff)
        panels, reason, captured, sample = panel_cache[cache_key]
        if len(price_inputs) + sum(item['id'] not in price_inputs for item in captured) > 20000:
            raise HTTPException(422, 'Selected market history exceeds the 20000-observation result budget')
        price_inputs.update({item['id']: item for item in captured})
        sample_inputs = sample_inputs or sample
        outcome = compute_outcome(panels['stock'], panels['benchmark'], day0=parse_dt(entry['t0']).date(),
            horizon=entry['horizon_days'], direction=entry['direction'],
            session_anchor=entry['context'].get('session_anchor', 'explicit_session_date')) if panels else None
        unknown = reason or ('Registered horizon not yet observable' if outcome is None else outcome.get('abstain'))
        if unknown:
            outcomes.append({'forecast_id': entry['id'], 'status': 'unknown', 'reason': unknown, 'outcome': None})
        elif type(outcome.get('hit')) is not bool:
            outcomes.append({'forecast_id': entry['id'], 'status': 'unknown', 'reason': 'No explicit observable binary outcome', 'outcome': None})
        else:
            outcomes.append({'forecast_id': entry['id'], 'status': 'observed', 'reason': None, 'outcome': outcome})
            resolved.append({'forecast_id': entry['id'], 'story_id': entry['story_id'], 'p': entry['p'], 'hit': outcome['hit']})
    measured = measure(resolved, reference_probability=settings['reference_probability'],
        min_forecasts=settings['min_resolved_forecasts'], min_clusters=settings['min_story_clusters'])
    measured.update(eligible_forecasts=len(cohort.inputs['forecasts']), unknown_outcomes=len(outcomes) - len(resolved),
        sample_inputs=sample_inputs, source=settings['source'], horizon_days=settings['horizon_days'],
        forecast_channel=settings.get('forecast_channel', 'published'),
        probability_event=CONVENTIONS['probability_event'], mode=settings['mode'], split=settings['split'],
        training_cutoff_status='author_declared_not_independently_verified', investment_alpha='not_evaluated')
    fingerprint_inputs = {'runtime': 'prospective_forecast/v1', 'protocol_hash': protocol.protocol_hash,
        'cohort_hash': cohort.content_hash, 'outcomes': outcomes,
        'price_inputs': [{'id': row['id'], 'content_hash': row['content_hash']} for row in price_inputs.values()]}
    run = EvalRun(id=new_id('eval'), suite='prospective_forecast/v1', level='prediction', fingerprint=sha256(fingerprint_inputs),
        card={'protocol_id': protocol.id, 'cohort_id': cohort.id, 'outcome_cutoff': settings['outcome_cutoff'],
              'held_out_locked': settings['split'] == 'held_out'}, metrics=measured, passed=None,
        owner_id=protocol.owner_id, visibility=protocol.visibility, created_at=now())
    reviews.marked_add(db, run, KEY)
    inputs = {'cohort_hash': cohort.content_hash, 'fingerprint_inputs': fingerprint_inputs, 'metrics': measured,
        'outcomes': outcomes, 'price_inputs': list(price_inputs.values()), 'qualifications': [
            'Probabilities refer to call correctness under the pinned market-model scaled-return definition, not evidence confidence or the probability of a raw price rise.',
            'Published-channel captures denote non-shadow research records, not proof of alert delivery. Shadow judge forecasts require a separate explicitly selected cohort.',
            'The declared training cutoff and constant reference probability are author-supplied; training isolation and the population base rate are not independently verified.',
            'Only observable outcomes enter metrics. Unknown horizons, missing adjusted prices and excluded samples are neither wins nor losses.',
            'Repeated forecasts have equal total weight per story. Bootstrap intervals resample whole stories; cross-story market/time dependence and sparse-bin uncertainty are not modeled.',
            'Retained market observations must have been recorded and available by the registered outcome cutoff. No current corrected panel or raw-close fallback fills missing history.',
            'Session-calendar completeness and provider adjustment methodology are not independently audited; the horizon counts retained aligned trading observations.',
            'Registration defines a prospective or retrospective evaluation period. Minimum counts only govern interval eligibility; no automatic calibrated, predictive-skill or investment-alpha badge is awarded.',
            'The frozen result cannot tune the same held-out run. A later evaluation needs a separately registered observation period.']}
    row = Result(id=new_id('fer'), cohort_id=cohort.id, eval_run_id=run.id, inputs=inputs, content_hash=sha256(inputs),
        owner_id=protocol.owner_id, visibility=protocol.visibility, recorded_at=now())
    reviews.marked_add(db, row, KEY)
    return checked_result(db, row, cohort)


def detail(db, identifier, cutoff=None):
    protocol = get_protocol(db, identifier, cutoff)
    cohort = checked_cohort(db, protocol, cutoff)
    result = db.scalar(select(Result).where(Result.cohort_id == cohort.id, Result.recorded_at <= (cutoff or now()))) if cohort else None
    return {'protocol': view(protocol), 'cohort': view(cohort) if cohort else None,
        'result': checked_result(db, result, cohort, cutoff) if result else None}
