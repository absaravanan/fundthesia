"""Permission-checked equity-model revisions and immutable point-in-time runs."""
from datetime import date, timedelta
from decimal import Decimal, localcontext

from fastapi import HTTPException
from sqlalchemy import select

from db.data_models import Evidence
from db.investment_metric_models import MetricObservation
from db.investment_models import PortfolioSnapshot
from db.investment_review_models import PublishedInvestmentReview
from db.investment_valuation_models import ValuationModelRevision, ValuationRun
from db.types import new_id, now, sha256
from services.evidence.snapshots import for_evidence
from services.investments import (
    access,
    conditions,
    economic,
    metrics,
    report_dependencies,
    report_inputs,
    report_retention,
    reviews,
    valuation_compute,
    valuation_expressions,
)
from services.portfolio.imports import snapshot_view


def source_bundle(db, identifiers, cutoff, shared, *, max_nodes=100):
    """Freeze permitted evidence lineage and retained source identities within one global budget."""
    bundle, dependencies, pending, seen = [], [], list(dict.fromkeys(identifiers)), set()
    while pending:
        identifier = pending.pop()
        if identifier in seen:
            continue
        seen.add(identifier)
        if len(seen) > max_nodes:
            raise HTTPException(422, 'Selected valuation sources exceed the bounded lineage budget')
        if conditions.source(db, identifier, cutoff, 36500, shared=shared) is None:
            raise HTTPException(422, 'Valuation source lineage is unavailable at the selected cutoff')
        if not shared:
            report_retention.require_available(db, {'evidence_ids': [identifier]}, 'private', artifact='Private calculation')
        evidence = db.get(Evidence, identifier)
        captured = for_evidence(db, evidence, as_of=cutoff) if evidence.source_item_id else None
        bundle.append({'id': evidence.id, 'kind': evidence.kind, 'value': evidence.value, 'unit': evidence.unit,
            'inputs': evidence.inputs, 'available_at': evidence.available_at,
            'sample_inputs': conditions.source(db, identifier, cutoff, 36500, shared=shared)['sample_inputs'],
            'source': {'item_id': captured.item_id, 'content_hash': captured.content_hash, 'title': captured.title,
                'url': report_inputs.source_url(captured.url), 'published_at': captured.published_at} if captured else None})
        if captured:
            dependencies.append({'kind': 'source', 'id': identifier, 'item_id': captured.item_id, 'content_hash': captured.content_hash})
        pending.extend(evidence.inputs or [])
    return reviews.json_value(bundle), dependencies


def model_view(db, row):
    result = {key: getattr(row, key) for key in ('id', 'model_id', 'previous_id', 'fund_id', 'instrument_id', 'title', 'definition', 'assumptions', 'sources', 'sample_inputs', 'recorded_at', 'visibility', 'owner_id')}
    report_retention.require_available(db, result, row.visibility, artifact='Private model revision')
    result['sample_inputs'] = bool(row.sample_inputs or any(link['payload'].get('sample_inputs') for link in row.assumptions))
    return result


def get_model(db, identifier, cutoff):
    row = db.get(ValuationModelRevision, identifier)
    if row is None or row.recorded_at > min(cutoff, now()):
        raise HTTPException(404, 'Valuation model revision not found at this cutoff')
    model_view(db, row)
    return row


def save_model(db, body, principal):
    shared = body.visibility == 'workspace'
    access.writer(db, principal, role='operator' if shared else 'analyst')
    access.node(db, body.fund_id, 'fund')
    access.node(db, body.instrument_id, 'instrument')
    old, digest = metrics.retry(db, ValuationModelRevision, body, principal)
    if old:
        return model_view(db, old)
    previous = economic.predecessor(db, ValuationModelRevision, body.previous_id, principal,
        {'fund_id': body.fund_id, 'instrument_id': body.instrument_id, 'visibility': body.visibility})
    if previous and previous.definition['template'] != body.definition.template:
        raise HTTPException(422, 'A revised model must retain its template; create a new model for a different valuation method')
    from services.investments.model_policy import require_template
    require_template(db, body.definition.template)
    sources, _ = source_bundle(db, body.definition.evidence_ids, now(), shared)
    assumptions = []
    for link in body.definition.assumption_links:
        row = db.get(PublishedInvestmentReview, link.published_assumption_id)
        if row is None or row.kind != 'assumption' or row.fund_id != body.fund_id or row.published_at > now():
            raise HTTPException(422, 'Linked inputs require an approved assumption for this fund')
        if row.payload.get('instrument_id') not in (None, body.instrument_id):
            raise HTTPException(422, 'The linked assumption concerns a different instrument')
        assumptions.append({**link.model_dump(), 'payload': row.payload, 'published_at': row.published_at,
            'record_id': row.record_id, 'evidence': row.evidence_snapshot,
            'authored_by': row.authored_by, 'approved_by': row.approved_by})
    row = ValuationModelRevision(id=new_id('vmr'), model_id=previous.model_id if previous else new_id('vmo'),
        previous_id=body.previous_id, fund_id=body.fund_id, instrument_id=body.instrument_id, title=body.title,
        definition=body.definition.model_dump(mode='json'), assumptions=reviews.json_value(assumptions), sources=reviews.json_value(sources),
        sample_inputs=body.definition.sample or any(source['sample_inputs'] for source in sources) or any(link['payload'].get('sample_inputs') for link in assumptions), visibility=body.visibility,
        owner_id=principal.user_id, recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, 'investment_valuations')
    return model_view(db, row)


def frozen_inputs(db, body, principal):
    cutoff = body.knowledge_cutoff
    if cutoff > now():
        raise HTTPException(422, 'Valuation cutoff cannot be in the future')
    model = get_model(db, body.model_revision_id, cutoff)
    shared = model.visibility == 'workspace'
    access.writer(db, principal, role='operator' if shared else 'analyst')
    from services.investments.model_policy import require_template
    require_template(db, model.definition['template'])
    snapshot = db.get(PortfolioSnapshot, body.snapshot_id)
    if snapshot is None or snapshot.fund_id != model.fund_id or snapshot.recorded_at > cutoff or snapshot.effective_at > cutoff:
        raise HTTPException(422, 'Select an accepted snapshot for the model fund available at this cutoff')
    snap = snapshot_view(db, snapshot, knowledge_cutoff=cutoff).model_dump(mode='json')
    instrument = access.node(db, model.instrument_id, 'instrument')
    positions = [position for position in snap['positions'] if position['instrument_id'] == instrument.id]
    asset_class = positions[0]['asset_class'] if positions else (instrument.attrs or {}).get('asset_class')
    if asset_class not in ('equity', 'stock', 'common_stock'):
        raise HTTPException(422, 'Equity valuation requires an explicitly classified equity instrument')
    definition = model.definition
    if definition['template'] == 'equity_fcff_dcf/v1':
        if date.fromisoformat(definition['valuation_date']) != cutoff.date():
            raise HTTPException(422, 'The DCF valuation date must match the run knowledge-cutoff date; revise the model to rebase its dated cash flows')
    elif date.fromisoformat(definition['exit_date']) <= cutoff.date() or (date.fromisoformat(definition['exit_date']) - cutoff.date()).days > 3650:
        raise HTTPException(422, 'Choose a future exit date within ten years of the valuation cutoff')
    sources, dependencies = report_inputs.quotes(db, definition['evidence_ids'], cutoff, shared=shared)
    approved_inputs = []
    for link in model.assumptions:
        approved = db.get(PublishedInvestmentReview, link['published_assumption_id'])
        if approved is None or approved.published_at > cutoff:
            raise HTTPException(422, 'A linked approved input is unavailable at this knowledge cutoff')
        approved_inputs.append({**link, 'record_id': approved.record_id, 'evidence': approved.evidence_snapshot,
            'authored_by': approved.authored_by, 'approved_by': approved.approved_by,
            'qualification': 'Frozen approved excerpts do not independently verify this model input or current source entitlement.'})
        dependencies.append({'kind': 'publication', 'id': approved.id, 'record_id': approved.record_id, 'research_kind': 'assumption'})
    blockers, price, price_date, fx = [], None, None, None
    if body.fx and not body.price_observation_id:
        raise HTTPException(422, 'An FX conversion requires a selected market price')
    if body.price_observation_id:
        observation = db.get(MetricObservation, body.price_observation_id)
        if observation is None or observation.recorded_at > cutoff or observation.available_at > cutoff:
            raise HTTPException(422, 'Selected market-price observation is unavailable at this cutoff')
        if shared and observation.visibility != 'workspace':
            raise HTTPException(422, 'A shared valuation cannot inherit private market prices')
        if observation.entity_id != model.instrument_id or observation.unit != 'currency_per_share' or observation.period['kind'] != 'instant' or observation.accounting_basis != 'market_price' or observation.source_kind != 'reported' or observation.value <= 0:
            raise HTTPException(422, 'Select a positive reported instant price per share with market_price basis for this instrument')
        source = conditions.source(db, observation.evidence_id, cutoff, body.max_price_age_days, shared=shared)
        market_date = date.fromisoformat(observation.period['end'])
        corrected = db.scalar(select(MetricObservation.id).where(MetricObservation.supersedes_id == observation.id,
            MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff,
            *([MetricObservation.visibility == 'workspace'] if shared else [])))
        superseded = select(MetricObservation.supersedes_id).where(MetricObservation.supersedes_id.is_not(None),
            MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff)
        if shared:
            superseded = superseded.where(MetricObservation.visibility == 'workspace')
        conflicts = select(MetricObservation.id).where(MetricObservation.entity_id == model.instrument_id,
            MetricObservation.metric_id == observation.metric_id, MetricObservation.period == observation.period,
            MetricObservation.currency == observation.currency, MetricObservation.accounting_basis == observation.accounting_basis,
            MetricObservation.consolidation_scope == observation.consolidation_scope, MetricObservation.source_kind == observation.source_kind,
            MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff,
            MetricObservation.value != observation.value, MetricObservation.id.not_in(superseded))
        if shared:
            conflicts = conflicts.where(MetricObservation.visibility == 'workspace')
        conflicting = db.scalar(conflicts.limit(1))
        if conflicting:
            blockers.append('Matching current market-price observations conflict; reconcile the sources before valuation')
        if source is None or corrected or market_date > cutoff.date() or market_date < cutoff.date() - timedelta(days=body.max_price_age_days):
            blockers.append('Selected price is stale, corrected, future dated, or lacks eligible source support')
        else:
            price = {**metrics.observation_view(observation, db), 'value': str(observation.value),
                'unit': observation.unit, 'currency': observation.currency}
            # Sources are frozen as permitted quotations, not just mutable URLs.
            price_sources, price_deps = report_inputs.quotes(db, [observation.evidence_id], cutoff, shared=shared)
            sources.extend(price_sources)
            dependencies.extend(price_deps)
            price_date = market_date.isoformat()
            if observation.currency != definition['currency']:
                fx = body.fx
                if fx is None or fx.from_currency != observation.currency or fx.to_currency != definition['currency']:
                    raise HTTPException(422, 'Price currency differs from the model; select an explicit matching cited FX conversion')
                if fx.effective_date > cutoff.date() or fx.effective_date < cutoff.date() - timedelta(days=body.max_price_age_days) or conditions.source(db, fx.evidence_id, cutoff, body.max_price_age_days, shared=shared) is None:
                    raise HTTPException(422, 'FX conversion must be current, cited and available at the cutoff')
                fx_sources, fx_deps = report_inputs.quotes(db, [fx.evidence_id], cutoff, shared=shared)
                sources.extend(fx_sources)
                dependencies.extend(fx_deps)
                with localcontext() as ctx:
                    ctx.prec = 70
                    converted = observation.value * fx.rate
                    if converted >= Decimal('1e18'):
                        raise HTTPException(422, 'Converted price exceeds the supported range')
                    price = {**price, 'original_value': str(observation.value), 'original_currency': observation.currency,
                        'value': format(converted, 'f'), 'currency': definition['currency']}
            elif body.fx is not None:
                raise HTTPException(422, 'Do not supply an unused FX conversion for matching currencies')
    else:
        blockers.append('Select an eligible current market-price observation')
    source_ids = [*definition['evidence_ids']]
    if price:
        source_ids.append(price['evidence_id'])
    if body.fx:
        source_ids.append(body.fx.evidence_id)
    evidence_bundle, lineage_dependencies = source_bundle(db, source_ids, cutoff, shared)
    dependencies.extend(lineage_dependencies)
    inputs = reviews.json_value({'model': model_view(db, model), 'previous_model': model_view(db, get_model(db, model.previous_id, cutoff)) if model.previous_id else None, 'snapshot': snap, 'price': price, 'price_date': price_date,
        'fx': body.fx.model_dump(mode='json') if body.fx else None, 'knowledge_cutoff': cutoff,
        'sources': sources, 'evidence_bundle': evidence_bundle, 'dependencies': dependencies, 'blockers': blockers, 'max_price_age_days': body.max_price_age_days,
        'sample_inputs': model.sample_inputs or snap['coverage']['sample_inputs'] or any(source['sample_inputs'] for source in evidence_bundle) or any(link['payload'].get('sample_inputs') for link in approved_inputs),
        'approved_input_context': approved_inputs,
        'calculation_schema': valuation_expressions.schema(definition['template']),
        'model_input_attribution': 'Manually entered analyst assumptions; source quotations do not independently verify every entered financial value.'})
    report_retention.require_available(db, inputs, model.visibility, artifact='Private calculation')
    return inputs


def preview(db, body, principal):
    inputs = frozen_inputs(db, body, principal)
    result = valuation_compute.compute(inputs)
    return {'inputs': inputs, 'result': result, 'preview_hash': sha256([inputs, result]), 'input_hash': sha256(inputs)}


def save_run(db, body, principal):
    model = get_model(db, body.model_revision_id, body.knowledge_cutoff)
    access.writer(db, principal, role='operator' if model.visibility == 'workspace' else 'analyst')
    old, digest = metrics.retry(db, ValuationRun, body, principal)
    if old:
        return run_view(db, old)
    prepared = preview(db, body, principal)
    if body.expected_preview_hash != prepared['preview_hash']:
        raise HTTPException(409, 'Valuation inputs changed or were not previewed; preview again')
    row = ValuationRun(id=new_id('vru'), model_revision_id=model.id, inputs=prepared['inputs'], result=prepared['result'],
        input_hash=prepared['input_hash'], content_hash=sha256([prepared['inputs'], prepared['result']]),
        knowledge_cutoff=body.knowledge_cutoff, recorded_at=now(), visibility=model.visibility, owner_id=principal.user_id,
        idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, 'investment_valuations')
    from services.investments.events import emit
    emit(db, "valuation.completed", row)
    return run_view(db, row)


def run_view(db, row):
    if row.input_hash != sha256(row.inputs) or row.content_hash != sha256([row.inputs, row.result]):
        raise HTTPException(409, 'Saved valuation failed its frozen-input integrity check')
    report_retention.require_available(db, row.inputs, row.visibility, artifact="Private calculation")
    return {key: getattr(row, key) for key in ('id', 'model_revision_id', 'inputs', 'result', 'input_hash', 'content_hash', 'knowledge_cutoff', 'recorded_at', 'visibility', 'owner_id')}


def run_status(db, row, cutoff):
    cutoff = min(cutoff, now())
    shared = row.visibility == 'workspace'
    dependencies = list(row.inputs['dependencies'])
    # Legacy runs retain their hashes; supplement missing review dependencies
    # only in the current read-time annotation.
    for link in row.inputs['model'].get('assumptions', []):
        if any(item['kind'] == 'publication' and item['id'] == link['published_assumption_id'] for item in dependencies):
            continue
        approved = db.get(PublishedInvestmentReview, link['published_assumption_id'])
        if approved and approved.published_at <= cutoff:
            dependencies.append({'kind': 'publication', 'id': approved.id, 'record_id': approved.record_id, 'research_kind': 'assumption'})
    status = report_dependencies.status(db, row.inputs, dependencies, cutoff, shared=shared)
    if not row.inputs['sample_inputs'] and any(link['payload'].get('sample_inputs') for link in row.inputs['model'].get('assumptions', [])):
        status['warnings'].append({'kind': 'linked_sample_inputs', 'input_id': row.id,
            'message': 'A linked approved assumption contains sample inputs. This legacy run retains its original sample flag; treat its result as sample research.'})
    model = db.get(ValuationModelRevision, row.model_revision_id)
    if model and db.scalar(select(ValuationModelRevision.id).where(ValuationModelRevision.model_id == model.model_id,
            ValuationModelRevision.recorded_at > model.recorded_at, ValuationModelRevision.recorded_at <= cutoff).limit(1)):
        status['warnings'].append({'kind': 'model_superseded', 'input_id': model.id, 'message': 'A newer model revision is available. This run preserves its selected original inputs.'})
        status['contains_superseded_inputs'] = True
    price = row.inputs.get('price')
    if price:
        query = select(MetricObservation.id).where(MetricObservation.supersedes_id == price['id'],
            MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff)
        if shared:
            query = query.where(MetricObservation.visibility == 'workspace')
        if db.scalar(query.limit(1)):
            status['warnings'].append({'kind': 'price_corrected', 'input_id': price['id'], 'message': 'The selected price has a recorded correction. The original valuation remains unchanged.'})
            status['contains_superseded_inputs'] = True
    return reviews.json_value(status)
