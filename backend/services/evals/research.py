"""Frozen research usefulness datasets, human labels and the existing ranking runtime.

Registration is not proof of predictive skill. The universe comprises retained,
source-supported workspace findings, not all developments in the real world.
"""
from fastapi import HTTPException
from sqlalchemy import func, select

from db.eval_models import EvalRun
from db.insight_models import Insight
from db.research_evaluation_models import (
    ResearchEvaluationCohort as Cohort,
)
from db.research_evaluation_models import (
    ResearchEvaluationLabel as Label,
)
from db.research_evaluation_models import (
    ResearchEvaluationProtocol as Protocol,
)
from db.research_evaluation_models import (
    ResearchEvaluationResult as Result,
)
from db.types import new_id, now, sha256
from services.evals.ranking import TIER_RANK, ndcg_at_k, precision_at_k
from services.investments import access, conditions, economic, metrics, reviews
from services.investments.report_inputs import shared_finding_ids
from services.workspaces.capabilities import require_path
from services.workspaces.runtime import resolved_settings

KEY = 'research_evaluation'
DIMENSIONS = ('relevance', 'novelty', 'materiality', 'duplication', 'required_follow_up')
RUBRIC = {
    'relevance': 'Does this finding help the selected fund research scope?',
    'novelty': 'Does this finding add new information at its frozen point in time?',
    'materiality': '0: immaterial; 1: minor; 2: material; 3: critical to fund research',
    'duplication': 'Does this story duplicate a development already known at that point in time?',
    'required_follow_up': 'Does this finding require further analyst investigation?',
    'aggregation': 'One preassigned human evaluator; unknown labels remain unknown; no inferred labels',
    'ranking': 'Recorded tier critical/high/medium/low/unknown; descending availability; stable story id',
    'baseline': 'Descending availability; stable story id',
    'ndcg_gain': 'Human materiality 0..3, linear gain; no positive gains means unavailable',
    'precision': 'Human relevance; denominator min(top_k, unique eligible stories)',
    'misses': 'Separately cited human reports; no exhaustive denominator or recall claim',
}


def writer(db, principal, *, shared=False):
    access.writer(db, principal, capability_path='/system/quality', role='operator' if shared else 'analyst', permission='console:view_evals')
    if principal.agent:
        raise HTTPException(403, 'Human evaluation requires a human researcher')


def readable(db):
    require_path(resolved_settings(db, allow_archived=True), '/system/quality')


def get_protocol(db, identifier, cutoff=None, *, lock=False):
    query = select(Protocol).where(Protocol.id == identifier, Protocol.recorded_at <= (cutoff or now()))
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, 'Research evaluation protocol not found')
    if row.protocol_hash != sha256(row.settings):
        raise HTTPException(409, 'Retained evaluation protocol failed integrity verification')
    return row


def protocol_view(row):
    return {key: getattr(row, key) for key in ('id', 'fund_id', 'evaluator_id', 'settings', 'protocol_hash', 'recorded_at', 'visibility', 'owner_id')}


def register(db, body, principal):
    writer(db, principal, shared=body.visibility == 'workspace')
    previous, digest = metrics.retry(db, Protocol, body, principal)
    if previous:
        return protocol_view(previous)
    access.node(db, body.fund_id, 'fund')
    for identifier in body.entity_ids:
        access.node(db, identifier)
    if body.visibility == 'private' and body.evaluator_id != principal.user_id:
        raise HTTPException(422, 'A private protocol must be evaluated by its owner')
    if reviews.active_member(db, body.evaluator_id) is None:
        raise HTTPException(422, 'Assign a current writable Analyst, Operator or Admin as evaluator')
    at = now()
    if body.mode == 'prospective' and body.window_start <= at:
        raise HTTPException(422, 'Prospective protocols must be registered before the observation window starts')
    if body.mode == 'retrospective' and body.window_end > at:
        raise HTTPException(422, 'A retrospective observation window must already have ended')
    settings = body.model_dump(mode='json', exclude={'idempotency_key'}) | {'rubric': RUBRIC, 'contract_version': 'research_usefulness/v1'}
    row = Protocol(id=new_id('rep'), fund_id=body.fund_id, evaluator_id=body.evaluator_id,
        visibility=body.visibility, owner_id=principal.user_id, settings=settings, protocol_hash=sha256(settings),
        idempotency_key=body.idempotency_key, request_hash=digest, recorded_at=at)
    reviews.marked_add(db, row, KEY)
    return protocol_view(row)


def checked_cohort(db, protocol, cutoff=None):
    row = db.scalar(select(Cohort).where(Cohort.protocol_id == protocol.id, Cohort.recorded_at <= (cutoff or now())))
    if row is None:
        return None
    if sha256(row.inputs) != row.content_hash or row.inputs['protocol_hash'] != protocol.protocol_hash:
        raise HTTPException(409, 'Retained evaluation cohort failed integrity verification')
    # Frozen copies must not bypass current evidence/workflow access.
    for entry in row.inputs['universe']:
        if db.scalar(select(Insight.id).where(Insight.id == entry['finding_id'], Insight.id.in_(shared_finding_ids()))) is None:
            raise HTTPException(410, 'A frozen evaluation source is no longer available for this reader')
        for evidence_id in entry['evidence_ids']:
            if conditions.source(db, evidence_id, now(), 36500, shared=True) is None:
                raise HTTPException(410, 'A frozen evaluation source is no longer available for this reader')
    return row


def freeze(db, identifier, principal):
    protocol = get_protocol(db, identifier, lock=True)
    writer(db, principal, shared=protocol.visibility == 'workspace')
    if protocol.owner_id != principal.user_id:
        raise HTTPException(403, 'Only the protocol owner can freeze its eligible universe')
    existing = checked_cohort(db, protocol)
    if existing:
        return cohort_view(existing)
    from services.workflow.clock import parse_dt
    settings = protocol.settings
    start, cutoff = parse_dt(settings['window_start']), parse_dt(settings['window_end'])
    if cutoff > now():
        raise HTTPException(409, 'Wait until the registered observation window ends before freezing the cohort')
    # Never filter by current tier/entities/status: use each retained PIT state.
    candidates = list(db.scalars(select(Insight).where(Insight.id.in_(shared_finding_ids()), Insight.created_at <= cutoff)
        .order_by(Insight.id).limit(2001)))
    if len(candidates) > 2000:
        raise HTTPException(422, 'This workspace exceeds the synchronous cohort scan budget; an asynchronous cohort import is required')
    stories, excluded = {}, {'sample': 0, 'source_unavailable': 0, 'representation_unavailable': 0, 'outside_scope_or_window': 0}
    for candidate in candidates:
        try:
            finding = economic.finding(db, candidate.id, cutoff, shared=True)
        except HTTPException as exc:
            if exc.status_code not in (404, 422):
                raise
            excluded['representation_unavailable'] += 1
            continue
        if not (start <= finding.available_at < cutoff) or not set(finding.entities).intersection(settings['entity_ids']) or (
                settings['insight_types'] and finding.type not in settings['insight_types']):
            excluded['outside_scope_or_window'] += 1
            continue
        # The latest eligible revision represents each story exactly once.
        prior = stories.get(finding.story_id)
        if prior is None or (finding.revision, finding.created_at, finding.id) > (prior.revision, prior.created_at, prior.id):
            stories[finding.story_id] = finding
    universe = []
    sample_inputs = False
    for story_id, finding in sorted(stories.items()):
        if not finding.evidence_ids or len(finding.evidence_ids) > 30:
            excluded['source_unavailable'] += 1
            continue
        sources = [conditions.source(db, eid, cutoff, 36500, shared=True) for eid in finding.evidence_ids]
        if any(source is None for source in sources):
            excluded['source_unavailable'] += 1
            continue
        sample = bool((finding.features or {}).get('sample') or finding.id.startswith(('smp_', 'sample_'))
                      or any(source['sample_inputs'] for source in sources))
        if sample and not settings['include_samples']:
            excluded['sample'] += 1
            continue
        sample_inputs = sample_inputs or sample
        universe.append({'story_id': story_id, 'finding_id': finding.id, 'revision': finding.revision,
            'claim': finding.claim, 'entities': finding.entities, 'available_at': finding.available_at.isoformat(),
            'tier': finding.tier, 'score_version': finding.score_version, 'evidence_ids': finding.evidence_ids,
            'sample_inputs': sample, 'finding_digest': sha256(reviews.json_value(finding.__dict__))})
    if len(universe) > 500:
        raise HTTPException(422, 'This cohort exceeds 500 unique stories; register a narrower future research scope')
    recency = sorted(universe, key=lambda item: (-parse_dt(item['available_at']).timestamp(), item['story_id']))
    ranked = sorted(recency, key=lambda item: TIER_RANK.get(item['tier'], 9))
    inputs = {'protocol_hash': protocol.protocol_hash, 'universe': universe, 'exclusions': excluded,
        'exclusion_units': 'Sample and source-unavailable counts refer to unique stories; representation-unavailable and outside-scope/window counts refer to retained finding records. These counts have different denominators.',
        'ranking': [item['story_id'] for item in ranked], 'recency_baseline': [item['story_id'] for item in recency],
        'sample_inputs': sample_inputs, 'knowledge_cutoff': settings['window_end'],
        'coverage': 'Retained source-supported workspace findings matching the registered scope; external developments and unavailable history are not an exhaustive universe.'}
    inputs = reviews.json_value(inputs)
    row = Cohort(id=new_id('rec'), protocol_id=protocol.id, visibility=protocol.visibility, owner_id=protocol.owner_id,
        inputs=inputs, content_hash=sha256(inputs), recorded_at=now())
    reviews.marked_add(db, row, KEY)
    return cohort_view(row)


def cohort_view(row):
    return {key: getattr(row, key) for key in ('id', 'protocol_id', 'inputs', 'content_hash', 'recorded_at')}


def label_view(row):
    return {key: getattr(row, key) for key in ('id', 'cohort_id', 'subject_key', 'kind', 'evaluator_id', 'previous_id', 'payload', 'recorded_at')}


def require_label_source(db, kind, subject_key):
    if kind == 'missed_development' and conditions.source(db, subject_key, now(), 36500, shared=True) is None:
        raise HTTPException(410, 'A cited missed-development source is no longer available for this reader')


def labels(db, cohort_id, cutoff=None):
    rows = list(db.scalars(select(Label).where(Label.cohort_id == cohort_id, Label.recorded_at <= (cutoff or now()))
        .order_by(Label.recorded_at, Label.id).limit(2001)))
    if len(rows) > 2000:
        raise HTTPException(422, 'The retained label history exceeds the synchronous evaluation budget')
    for row in rows:
        require_label_source(db, row.kind, row.subject_key)
    return rows


def save_label(db, identifier, body, principal, *, miss=False):
    protocol = get_protocol(db, identifier, lock=True)
    # Assigned analysts may label shared protocols without becoming Operators.
    writer(db, principal)
    if protocol.evaluator_id != principal.user_id:
        raise HTTPException(403, 'Only the registered human evaluator can label this cohort')
    cohort = checked_cohort(db, protocol)
    if cohort is None:
        raise HTTPException(409, 'Freeze the eligible universe before entering labels')
    retry, digest = metrics.retry(db, Label, body, principal)
    if retry:
        if retry.cohort_id != cohort.id:
            raise HTTPException(409, 'This idempotency key belongs to a different cohort')
        require_label_source(db, retry.kind, retry.subject_key)
        return label_view(retry)
    if db.scalar(select(Result.id).where(Result.cohort_id == cohort.id)):
        raise HTTPException(409, 'This evaluation is finalized; labels and results cannot be tuned in the same run')
    if db.scalar(select(func.count()).select_from(Label).where(Label.cohort_id == cohort.id)) >= 2000:
        raise HTTPException(422, 'This cohort has reached its retained label revision budget')
    key, kind = (body.evidence_id, 'missed_development') if miss else (body.story_id, 'finding')
    payload = body.model_dump(mode='json', exclude={'idempotency_key', 'previous_id'})
    if miss:
        require_label_source(db, kind, key)
        from services.workflow.clock import parse_dt
        cutoff = parse_dt(protocol.settings['window_end'])
        source = conditions.source(db, key, cutoff, 36500, shared=True)
        if source is None or source['source_date'] < parse_dt(protocol.settings['window_start']):
            raise HTTPException(422, 'A reported miss needs accessible source evidence dated in the registered observation window')
        if source['sample_inputs'] and not protocol.settings['include_samples']:
            raise HTTPException(422, 'Sample evidence is excluded by this protocol')
        payload['source'] = reviews.json_value(source)
    elif key not in {item['story_id'] for item in cohort.inputs['universe']}:
        raise HTTPException(422, 'A label must refer to a frozen eligible story')
    previous = db.get(Label, body.previous_id) if body.previous_id else None
    if body.previous_id and (previous is None or (previous.cohort_id, previous.kind, previous.subject_key, previous.evaluator_id) !=
            (cohort.id, kind, key, principal.user_id)):
        raise HTTPException(422, 'Label revisions must retain cohort, subject, kind and evaluator')
    if previous and db.scalar(select(Label.id).where(Label.previous_id == previous.id)):
        raise HTTPException(409, 'Revise the latest label')
    row = Label(id=new_id('rel'), cohort_id=cohort.id, subject_key=key, kind=kind, evaluator_id=principal.user_id,
        previous_id=body.previous_id, payload=payload, recorded_at=now(), owner_id=principal.user_id,
        visibility=protocol.visibility, idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, KEY)
    return label_view(row)


def result_view(db, row):
    if sha256(row.inputs) != row.content_hash:
        raise HTTPException(409, 'Retained evaluation result failed integrity verification')
    run = db.get(EvalRun, row.eval_run_id)
    cohort = db.get(Cohort, row.cohort_id)
    if (run is None or cohort is None or row.inputs['fingerprint_inputs']['cohort_hash'] != cohort.content_hash
            or sha256(row.inputs['fingerprint_inputs']) != run.fingerprint or run.metrics != row.inputs['metrics']):
        raise HTTPException(409, 'Retained evaluation run failed integrity verification')
    protocol = get_protocol(db, cohort.protocol_id)
    checked_cohort(db, protocol)
    for label in row.inputs['fingerprint_inputs']['label_revisions']:
        require_label_source(db, label['kind'], label['subject_key'])
    return {key: getattr(row, key) for key in ('id', 'cohort_id', 'eval_run_id', 'inputs', 'content_hash', 'recorded_at')}


def finalize(db, identifier, principal):
    protocol = get_protocol(db, identifier, lock=True)
    writer(db, principal)
    if protocol.evaluator_id != principal.user_id:
        raise HTTPException(403, 'Only the registered evaluator can finalize this research review')
    cohort = checked_cohort(db, protocol)
    if cohort is None:
        raise HTTPException(409, 'Freeze the eligible universe before finalization')
    existing = db.scalar(select(Result).where(Result.cohort_id == cohort.id))
    if existing:
        return result_view(db, existing)
    history = labels(db, cohort.id)
    current = {}
    for row in history:
        current[(row.kind, row.subject_key)] = row
    findings = {key: row for (kind, key), row in current.items() if kind == 'finding'}
    universe = cohort.inputs['ranking']
    coverage = {dim: sum(findings.get(key) is not None and findings[key].payload.get(dim) is not None for key in universe)
        for dim in DIMENSIONS}
    complete = {dim: bool(universe) and coverage[dim] == len(universe) for dim in DIMENSIONS}
    k = protocol.settings['top_k']
    relevance = {key for key in universe if findings.get(key) and findings[key].payload.get('relevance') is True}
    gains = {key: findings[key].payload['materiality'] for key in universe if findings.get(key) and findings[key].payload.get('materiality') is not None}
    can_ndcg = complete['materiality'] and any(value > 0 for value in gains.values())
    measured = {'eligible_stories': len(universe), 'labelled_stories': len(findings), 'known_labels': coverage,
        'precision_at_k': precision_at_k(universe, relevance, k) if complete['relevance'] else None,
        'recency_precision_at_k': precision_at_k(cohort.inputs['recency_baseline'], relevance, k) if complete['relevance'] else None,
        'ndcg_at_k': ndcg_at_k(universe, gains, k) if can_ndcg else None,
        'recency_ndcg_at_k': ndcg_at_k(cohort.inputs['recency_baseline'], gains, k) if can_ndcg else None,
        'top_k': k, 'effective_top_k': min(k, len(universe)),
        'novelty_rate': sum(findings[key].payload['novelty'] is True for key in universe) / len(universe) if complete['novelty'] else None,
        'duplication_rate': sum(findings[key].payload['duplication'] is True for key in universe) / len(universe) if complete['duplication'] else None,
        'required_follow_up_rate': sum(findings[key].payload['required_follow_up'] is True for key in universe) / len(universe) if complete['required_follow_up'] else None,
        'reported_missed_developments': sum(row.payload['missed_development'] is True for (kind, _), row in current.items() if kind == 'missed_development'),
        'miss_recall': None, 'predictive_skill': 'not_evaluated', 'investment_alpha': 'not_evaluated',
        'sample_inputs': cohort.inputs['sample_inputs'] or any(row.payload.get('source', {}).get('sample_inputs', False) for row in current.values()),
        'mode': protocol.settings['mode'], 'split': protocol.settings['split']}
    fingerprint_inputs = {'protocol_hash': protocol.protocol_hash, 'cohort_hash': cohort.content_hash,
        'label_revisions': [label_view(row) for row in current.values()], 'runtime': 'research_usefulness/v1'}
    fingerprint_inputs = reviews.json_value(fingerprint_inputs)
    run = EvalRun(id=new_id('eval'), suite='research_usefulness/v1', level='research_usefulness',
        fingerprint=sha256(fingerprint_inputs), metrics=measured, passed=None,
        card={'protocol_id': protocol.id, 'cohort_id': cohort.id, 'protocol_hash': protocol.protocol_hash,
              'cohort_hash': cohort.content_hash, 'held_out_locked': protocol.settings['split'] == 'held_out'},
        visibility=protocol.visibility, owner_id=principal.user_id, created_at=now())
    reviews.marked_add(db, run, KEY)
    inputs = {'fingerprint_inputs': fingerprint_inputs, 'metrics': measured,
        'qualifications': ['Descriptive human research usefulness within a retained source-supported universe.',
            'Missing dimensions suppress the corresponding metrics; unknown outcomes are not negative labels.',
            'One evaluator; inter-rater reliability and statistical confidence intervals are unavailable.',
            'Reported misses do not establish exhaustive recall. No prediction, alpha or workflow savings claim.',
            'Finalization locks this cohort and its labels; a held-out result cannot tune the same run.']}
    row = Result(id=new_id('rer'), cohort_id=cohort.id, eval_run_id=run.id, inputs=inputs, content_hash=sha256(inputs),
        visibility=protocol.visibility, owner_id=principal.user_id, recorded_at=now())
    reviews.marked_add(db, row, KEY)
    return result_view(db, row)


def detail(db, identifier, cutoff=None):
    protocol = get_protocol(db, identifier, cutoff)
    cohort = checked_cohort(db, protocol, cutoff)
    result = db.scalar(select(Result).where(Result.cohort_id == cohort.id, Result.recorded_at <= (cutoff or now()))) if cohort else None
    return {'protocol': protocol_view(protocol), 'cohort': cohort_view(cohort) if cohort else None,
        'labels': [label_view(row) for row in labels(db, cohort.id, cutoff)] if cohort else [],
        'result': result_view(db, result) if result else None}
