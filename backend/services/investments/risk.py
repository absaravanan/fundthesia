"""Checked retained total returns, explicit source rights and frozen risk selection."""
from fastapi import HTTPException
from sqlalchemy import select

from db.investment_risk_models import RiskDataset, RiskDatasetAccess
from db.types import new_id, now, sha256
from services.investments import access, conditions, economic, metrics, reviews, risk_csv, valuation
from services.investments.risk_contracts import RiskDatasetInput
from services.workflow.clock import parse_dt


def get(db, identifier, cutoff):
    row = db.get(RiskDataset, identifier)
    if row is None or row.recorded_at > min(cutoff, now()) or parse_dt(row.payload['metadata']['available_at']) > cutoff:
        raise HTTPException(404, 'Risk dataset is unavailable at this cutoff')
    if row.content_hash != sha256(row.payload):
        raise HTTPException(409, 'Risk dataset failed its retained content integrity check')
    return row


def rights(db, row, cutoff):
    state = db.scalar(select(RiskDatasetAccess).where(RiskDatasetAccess.dataset_revision_id == row.id,
        RiskDatasetAccess.recorded_at <= cutoff).order_by(RiskDatasetAccess.revision.desc()).limit(1))
    return {**state.settings, 'revision': state.revision} if state else {
        'enabled': True, 'allow_report_export': row.payload['metadata']['allow_report_export'], 'revision': 0}


def source_check(db, row, cutoff, *, shared=False, export=False):
    live = rights(db, row, now())
    if not live['enabled'] or (export and not live['allow_report_export']):
        raise HTTPException(403, 'Current risk dataset use/report-export entitlement does not permit this selection')
    if shared and row.visibility != 'workspace':
        raise HTTPException(422, 'Private return datasets cannot enter a shared scenario or report')
    for source in row.payload['evidence_bundle']:
        if conditions.source(db, source['id'], cutoff, 36500, shared=shared) is None or conditions.source(db, source['id'], now(), 36500, shared=shared) is None:
            raise HTTPException(422, 'A selected return dataset source is no longer eligible at the requested/current cutoff')
    return live


def view(db, row, cutoff):
    meta = row.payload['metadata']
    return {key: getattr(row, key) for key in ('id', 'dataset_id', 'previous_id', 'fund_id', 'visibility', 'owner_id', 'recorded_at', 'content_hash')} | {
        'title': meta['title'], 'source_name': meta['source_name'], 'base_currency': meta['base_currency'],
        'available_at': meta['available_at'], 'total_return_basis': meta['total_return_basis'], 'sample_inputs': row.payload['sample_inputs'],
        'window_start': meta['periods'][0]['start'], 'window_end': meta['periods'][-1]['end'],
        'validation': row.payload['validation'], 'access': rights(db, row, now()), 'selected_access': rights(db, row, cutoff)}


def preview(db, body, principal):
    access.writer(db, principal, role='operator' if body.visibility == 'workspace' else 'analyst')
    access.node(db, body.fund_id, 'fund')
    if body.available_at > now():
        raise HTTPException(422, 'Return dataset availability cannot be in the future')
    if body.visibility == 'workspace' and not body.consent_shared_selection:
        raise HTTPException(422, 'Confirm sharing only this selected return dataset and its cited sources')
    economic.predecessor(db, RiskDataset, body.previous_id, principal, {'fund_id': body.fund_id, 'visibility': body.visibility})
    descriptors = []
    for declared in body.instruments:
        record = access.node(db, declared.instrument_id, 'instrument')
        history = [entry for entry in record.history or [] if parse_dt(entry.get('at')) and parse_dt(entry['at']) <= now()]
        if not history:
            raise HTTPException(422, 'A return instrument needs a retained identity before it can enter a dataset')
        state = history[-1]['state']
        attrs = state.get('attrs') or {}
        if attrs.get('currency') and attrs['currency'] != declared.currency:
            raise HTTPException(422, 'The declared return currency differs from the retained Directory currency')
        descriptors.append({'instrument_id': record.id, 'name': state['name'], 'currency': declared.currency,
            'currency_basis': 'Explicit return-series currency, checked against scenario holdings on selection',
            'retained_asset_class': attrs.get('asset_class'), 'sample_inputs': bool(attrs.get('sample'))})
    rows, validation = risk_csv.parse(body)
    bundle, dependencies = valuation.source_bundle(db, body.evidence_ids, now(), body.visibility == 'workspace')
    payload = reviews.json_value({'version': 'aligned-total-return-csv/v1',
        'metadata': body.model_dump(mode='json'), 'instrument_classifications': descriptors,
        'observations': rows, 'validation': validation, 'evidence_bundle': bundle, 'dependencies': dependencies,
        'sample_inputs': body.sample or any(row.get('sample_inputs') for row in descriptors) or any(row['sample_inputs'] for row in bundle)})
    return {'validation': validation, 'sample_inputs': payload['sample_inputs'],
        'preview_hash': sha256([principal.actor, payload]), 'payload': payload}


def save(db, body, principal):
    access.writer(db, principal, role='operator' if body.visibility == 'workspace' else 'analyst')
    if principal.agent:
        raise HTTPException(403, 'A human importer must attest total-return and calendar conventions')
    existing, digest = metrics.retry(db, RiskDataset, body, principal)
    if existing:
        return view(db, existing, now())
    request = RiskDatasetInput.model_validate(body.model_dump(include=set(RiskDatasetInput.model_fields)))
    prepared = preview(db, request, principal)
    if prepared['preview_hash'] != body.expected_preview_hash:
        raise HTTPException(409, 'Selected dataset, classifications or sources changed; preview again')
    previous = get(db, body.previous_id, now()) if body.previous_id else None
    identifier = new_id('rds')
    payload = {**prepared['payload'], 'acceptance': {'attest_aligned_total_returns': True, 'accepted_by': principal.user_id}}
    row = RiskDataset(id=identifier, dataset_id=previous.dataset_id if previous else identifier,
        previous_id=body.previous_id, fund_id=body.fund_id, payload=payload, content_hash=sha256(payload),
        visibility=body.visibility, owner_id=principal.user_id, recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, 'investment_risk')
    return view(db, row, now())


def change_access(db, identifier, body, principal):
    row = get(db, identifier, now())
    access.writer(db, principal, role='operator' if row.visibility == 'workspace' else 'analyst')
    if principal.agent or (row.visibility == 'private' and row.owner_id != principal.user_id):
        raise HTTPException(403, 'The human owner/operator must manage return dataset rights')
    digest = sha256([identifier, body.model_dump(mode='json')])
    previous = db.scalar(select(RiskDatasetAccess).where(RiskDatasetAccess.owner_id == principal.user_id,
        RiskDatasetAccess.idempotency_key == body.idempotency_key))
    if previous:
        if previous.request_hash != digest:
            raise HTTPException(409, 'Idempotency key was used for a different dataset access change')
        return view(db, row, now())
    db.scalar(select(RiskDataset).where(RiskDataset.id == identifier).with_for_update())
    current = rights(db, row, now())
    if current['revision'] != body.expected_revision:
        raise HTTPException(409, 'Dataset rights changed; reload before revising access')
    event = RiskDatasetAccess(id=new_id('rda'), dataset_revision_id=identifier, revision=current['revision'] + 1,
        settings=body.model_dump(exclude={'expected_revision', 'idempotency_key'}), authored_by=principal.user_id,
        visibility=row.visibility, owner_id=row.owner_id, recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    # Idempotency is account-bound even when another operator owns the dataset.
    event.owner_id = principal.user_id
    reviews.marked_add(db, event, 'investment_risk')
    return view(db, row, now())


def freeze(db, identifier, inputs, cutoff, principal):
    row = get(db, identifier, cutoff)
    scenario = inputs['scenario']
    if row.fund_id != scenario['fund_id'] or row.payload['metadata']['base_currency'] != inputs['snapshot']['base_currency']:
        raise HTTPException(422, 'The risk dataset must match the scenario fund and base currency')
    current = source_check(db, row, cutoff, shared=scenario['visibility'] == 'workspace')
    declared = {entry['instrument_id']: entry['currency'] for entry in row.payload['metadata']['instruments']}
    if any(position['instrument_id'] in declared and declared[position['instrument_id']] != position['currency'] for position in inputs['positions']):
        raise HTTPException(422, 'The selected return series currency differs from its scenario instrument')
    inputs['risk_dataset'] = reviews.json_value({**view(db, row, cutoff), 'payload': row.payload, 'selected_access': current})
    inputs['evidence_bundle'] = list({source['id']: source for source in [*inputs['evidence_bundle'], *row.payload['evidence_bundle']]}.values())
    inputs['dependencies'].extend(row.payload['dependencies'])
    inputs['sample_inputs'] = inputs['sample_inputs'] or row.payload['sample_inputs']


def dependency_status(db, frozen, cutoff):
    row = db.get(RiskDataset, frozen['id'])
    warnings = []
    if row is None:
        warnings.append({'kind': 'risk_dataset_unavailable', 'input_id': frozen['id'], 'message': 'The selected return dataset is unavailable; saved risk results retain their original inputs.'})
        return warnings
    if row.content_hash != frozen['content_hash'] or row.content_hash != sha256(row.payload):
        warnings.append({'kind': 'risk_dataset_integrity', 'input_id': row.id, 'message': 'The return dataset failed its current integrity check.'})
    state = rights(db, row, min(cutoff, now()))
    if not state['enabled'] or state['revision'] != frozen['selected_access']['revision']:
        warnings.append({'kind': 'risk_dataset_access_changed', 'input_id': row.id, 'message': 'Selected return dataset use/export rights changed; inspect current rights before reusing or exporting results.'})
    newer = db.scalar(select(RiskDataset.id).where(RiskDataset.previous_id == row.id, RiskDataset.recorded_at <= cutoff).limit(1))
    if newer:
        warnings.append({'kind': 'risk_dataset_corrected', 'input_id': row.id, 'message': 'The selected return dataset has a correction; the saved risk calculation is unchanged.'})
    return warnings
