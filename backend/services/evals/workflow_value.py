"""Agreed human workflow measurements; descriptive results never imply alpha."""
from decimal import Decimal
from statistics import median

from fastapi import HTTPException
from sqlalchemy import select

from db.eval_models import EvalRun
from db.types import new_id, now, sha256
from db.workflow_measurement_models import WorkflowMeasurementAgreement as Agreement
from db.workflow_measurement_models import WorkflowMeasurementObservation as Observation
from db.workflow_measurement_models import WorkflowMeasurementProtocol as Protocol
from db.workflow_measurement_models import WorkflowMeasurementResult as Result
from services.evals import research
from services.investments import access, reviews
from services.workflow.clock import parse_dt

KEY = 'workflow_measurement'
QUALIFICATIONS = [
    'Human-reported observations under the agreed scope; no independent timing or complete logging audit is asserted.',
    'Baseline/pilot medians are descriptive and unpaired. Differences do not establish causal time savings.',
    'Reported misses and false positives use recorded review opportunities, not an exhaustive real-world recall denominator.',
    'Return participation uses stable pseudonyms in recorded sessions. Missing sessions are unknown activity, not proof of abandonment.',
    'Unknown values are excluded from the relevant metric and counted separately. Sample observations are excluded unless explicitly selected.',
    'Workflow measurements are separate from research usefulness, predictive calibration and investment alpha.',
]


def view(row):
    return {column.name: getattr(row, column.name) for column in row.__table__.columns
        if column.name not in ('workspace_id', 'idempotency_key', 'request_hash')}


def protocol(db, identifier, cutoff=None, *, lock=False):
    query = select(Protocol).where(Protocol.id == identifier, Protocol.recorded_at <= (cutoff or now()))
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, 'Workflow measurement protocol not found')
    if sha256(row.settings) != row.protocol_hash:
        raise HTTPException(409, 'Workflow protocol integrity check failed')
    return row


def result(db, study, cutoff=None):
    row = db.scalar(select(Result).where(Result.protocol_id == study.id, Result.recorded_at <= (cutoff or now())))
    if row:
        if sha256(row.inputs) != row.content_hash or row.inputs['protocol_hash'] != study.protocol_hash:
            raise HTTPException(409, 'Workflow result integrity check failed')
        run = db.get(EvalRun, row.eval_run_id)
        if run is None or run.metrics != row.inputs['metrics'] or run.fingerprint != row.content_hash:
            raise HTTPException(409, 'Workflow evaluation execution integrity check failed')
        for entry in row.inputs['observations']:
            source_access(db, entry['payload'], study.visibility)
    return row


def source_access(db, payload, visibility):
    from services.evidence.access import require_current_sources
    from services.investments import conditions
    sample = False
    for identifier in payload.get('evidence_ids', []):
        evidence = access.evidence(db, identifier, shared=visibility == 'workspace')
        require_current_sources(db, evidence)
        lineage = conditions.source(db, identifier, now(), 36500)
        sample = sample or bool((evidence.meta or {}).get('sample') or identifier.startswith('ev-smp') or lineage and lineage['sample_inputs'])
    return sample


def agreement(db, study, cutoff=None):
    row = db.scalar(select(Agreement).where(Agreement.protocol_id == study.id, Agreement.recorded_at <= (cutoff or now())))
    if row and (row.evaluator_id != study.evaluator_id or row.content_hash != sha256([study.protocol_hash, row.evaluator_id, row.statement])):
        raise HTTPException(409, 'Workflow agreement integrity check failed')
    return row


def register(db, body, principal):
    research.writer(db, principal, shared=body.visibility == 'workspace')
    fund = access.node(db, body.fund_id, 'fund')
    digest = sha256(body.model_dump(mode='json'))
    old = db.scalar(select(Protocol).where(Protocol.owner_id == principal.user_id, Protocol.idempotency_key == body.idempotency_key))
    if old:
        if old.request_hash != digest:
            raise HTTPException(409, 'Protocol request key was already used for different settings')
        return view(old)
    if reviews.active_member(db, body.evaluator_id) is None:
        raise HTTPException(422, 'Choose an active writable evaluator')
    if body.visibility == 'private' and body.evaluator_id != principal.user_id:
        raise HTTPException(422, 'Private measurement studies are evaluated by their owner')
    if body.mode == 'prospective' and body.pilot_start <= now():
        raise HTTPException(422, 'A prospective pilot must be registered before its pilot window starts')
    settings = body.model_dump(mode='json', exclude={'idempotency_key'})
    settings['sample_fund'] = bool((fund.attrs or {}).get('sample'))
    row = Protocol(id=new_id('wmp'), fund_id=body.fund_id, evaluator_id=body.evaluator_id, settings=settings,
        protocol_hash=sha256(settings), recorded_at=now(), owner_id=principal.user_id, visibility=body.visibility,
        idempotency_key=body.idempotency_key, request_hash=digest)
    return view(reviews.marked_add(db, row, KEY))


def agree(db, identifier, body, principal):
    research.writer(db, principal)
    study = protocol(db, identifier, lock=True)
    if study.evaluator_id != principal.user_id:
        raise HTTPException(403, 'Only the designated evaluator can agree to this measurement protocol')
    old = agreement(db, study)
    digest = sha256([study.protocol_hash, principal.user_id, body.statement])
    if old:
        if old.content_hash != digest:
            raise HTTPException(409, 'This protocol already has an immutable evaluator agreement')
        return view(old)
    row = Agreement(id=new_id('wma'), protocol_id=identifier, evaluator_id=principal.user_id,
        statement=body.statement, content_hash=digest, recorded_at=now(), owner_id=study.owner_id, visibility=study.visibility)
    return view(reviews.marked_add(db, row, KEY))


def observations(db, study, cutoff, *, check_sources=True):
    rows = list(db.scalars(select(Observation).where(Observation.protocol_id == study.id, Observation.recorded_at <= cutoff)
        .order_by(Observation.recorded_at, Observation.id).limit(1001)))
    if len(rows) > 1000:
        raise HTTPException(422, 'This measurement study exceeds its 1000-revision review budget')
    current = {}
    for row in rows:
        if sha256(row.payload) != row.content_hash:
            raise HTTPException(409, 'Workflow observation integrity check failed')
        current[row.subject_key] = row
    if check_sources:
        for row in current.values():
            source_access(db, row.payload, study.visibility)
    return list(current.values())


def observe(db, identifier, body, principal):
    research.writer(db, principal)
    study = protocol(db, identifier, lock=True)
    if study.evaluator_id != principal.user_id:
        raise HTTPException(403, 'Only the designated evaluator can record these measurements')
    accepted = agreement(db, study)
    if accepted is None:
        raise HTTPException(409, 'The evaluator must agree to the protocol before measurements are recorded')
    old = db.scalar(select(Observation).where(Observation.owner_id == study.owner_id, Observation.idempotency_key == body.idempotency_key))
    digest = sha256([identifier, body.model_dump(mode='json')])
    if old:
        if old.request_hash != digest:
            raise HTTPException(409, 'Observation request key was already used for different values')
        source_access(db, old.payload, study.visibility)
        return view(old)
    if result(db, study):
        raise HTTPException(409, 'This study is finalized; register a new protocol for further measurements')
    settings = study.settings
    if not parse_dt(settings[body.phase + '_start']) <= body.occurred_at < parse_dt(settings[body.phase + '_end']) or body.occurred_at > now():
        raise HTTPException(422, 'Observation time must be in its registered phase window and not in the future')
    current = observations(db, study, now(), check_sources=False)
    if len(current) >= 1000:
        raise HTTPException(422, 'Start a new study after the 1000-observation limit')
    identity = sha256([body.phase, body.task_kind, body.session_key])
    previous = next((row for row in current if row.subject_key == identity), None)
    if body.previous_id != (previous.id if previous else None):
        raise HTTPException(409, 'The measurement changed; select its current revision before correcting it')
    payload = body.model_dump(mode='json', exclude={'idempotency_key', 'previous_id'})
    source_sample = source_access(db, payload, study.visibility)
    payload['sample'] = body.sample or bool(study.settings.get('sample_fund')) or source_sample
    row = Observation(id=new_id('wmo'), protocol_id=identifier, subject_key=identity, previous_id=body.previous_id,
        evaluator_id=principal.user_id, payload=payload, content_hash=sha256(payload), recorded_at=now(),
        owner_id=study.owner_id, visibility=study.visibility, idempotency_key=body.idempotency_key, request_hash=digest)
    return view(reviews.marked_add(db, row, KEY))


def measure(entries, include_samples):
    selected = [entry for entry in entries if include_samples or not entry['sample']]
    timing, counts = {}, {}
    for kind in ('research_review', 'report_preparation', 'monitor_review'):
        values = {}
        for phase in ('baseline', 'pilot'):
            rows = [entry for entry in selected if entry['phase'] == phase and entry['task_kind'] == kind]
            durations = [Decimal(row['duration_seconds']) for row in rows if row['duration_seconds'] is not None]
            values[phase] = {'observations': len(rows), 'known_durations': len(durations), 'unknown_durations': len(rows) - len(durations),
                'median_seconds': str(median(durations)) if durations else None}
        before, after = (values[phase]['median_seconds'] for phase in ('baseline', 'pilot'))
        values['pilot_minus_baseline_seconds'] = str(Decimal(after) - Decimal(before)) if before is not None and after is not None else None
        timing[kind] = values
    for phase in ('baseline', 'pilot'):
        counts[phase] = {}
        for label, kind, numerator, denominator in (('reported_material_misses', 'research_review', 'material_misses', 'eligible_developments'),
                ('reported_monitor_false_positives', 'monitor_review', 'false_positives', 'alerts_reviewed')):
            rows = [entry for entry in selected if entry['phase'] == phase and entry['task_kind'] == kind]
            known = [entry for entry in rows if entry[numerator] is not None and entry[denominator] is not None]
            n, d = sum(entry[numerator] for entry in known), sum(entry[denominator] for entry in known)
            counts[phase][label] = {'count': n, 'recorded_opportunities': d, 'unknown_observations': len(rows) - len(known),
                'fraction': str(Decimal(n) / d) if d else None}
    participants = {phase: {entry['participant_key'] for entry in selected if entry['phase'] == phase and entry['task_kind'] == 'workflow_session'}
        for phase in ('baseline', 'pilot')}
    baseline, pilot = participants['baseline'], participants['pilot']
    return {'observations': len(selected), 'excluded_samples': len(entries) - len(selected), 'timing': timing, 'recorded_counts': counts,
        'recorded_return_participation': {'baseline_participants': len(baseline), 'pilot_participants': len(pilot),
            'returning_participants': len(baseline & pilot), 'unobserved_baseline_participants': len(baseline - pilot),
            'fraction': str(Decimal(len(baseline & pilot)) / len(baseline)) if baseline and pilot else None},
        'sample_inputs': any(entry['sample'] for entry in selected)}


def finalize(db, identifier, principal):
    research.writer(db, principal)
    study = protocol(db, identifier, lock=True)
    if study.owner_id != principal.user_id:
        raise HTTPException(403, 'Only the protocol owner can finalize this study')
    previous = result(db, study)
    if previous:
        return view(previous)
    if parse_dt(study.settings['pilot_end']) > now():
        raise HTTPException(409, 'Wait until the pilot window ends before finalizing')
    accepted = agreement(db, study)
    if accepted is None:
        raise HTTPException(409, 'The designated evaluator has not agreed to this protocol')
    entries = observations(db, study, now())
    frozen = [{'id': row.id, 'content_hash': row.content_hash, 'payload': row.payload} for row in entries]
    metrics = measure([row.payload for row in entries], study.settings['include_samples'])
    inputs = {'protocol_hash': study.protocol_hash, 'agreement_hash': accepted.content_hash,
        'settings': study.settings, 'observations': frozen, 'metrics': metrics, 'qualifications': QUALIFICATIONS}
    digest = sha256(inputs)
    execution = EvalRun(id=new_id('eval'), suite='workflow_value/v1', level='workflow', fingerprint=digest,
        card={'protocol_id': identifier}, metrics=metrics, passed=None, created_at=now(), owner_id=study.owner_id, visibility=study.visibility)
    reviews.marked_add(db, execution, KEY)
    row = Result(id=new_id('wmr'), protocol_id=identifier, eval_run_id=execution.id, inputs=inputs,
        content_hash=digest, recorded_at=now(), owner_id=study.owner_id, visibility=study.visibility)
    return view(reviews.marked_add(db, row, KEY))


def detail(db, identifier, cutoff=None):
    cutoff = cutoff or now()
    study = protocol(db, identifier, cutoff)
    accepted = agreement(db, study, cutoff)
    saved = result(db, study, cutoff)
    return {'protocol': view(study), 'agreement': view(accepted) if accepted else None,
        'observations': [view(row) for row in observations(db, study, cutoff)], 'result': view(saved) if saved else None}
