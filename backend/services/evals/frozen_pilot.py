"""Read-only presentation of explicitly imported, hash-bound AI pilot artifacts.

Uses the existing workspace-owned EvalRun ledger. It never creates human labels,
changes ranking, promotes prompts or invokes a model.
"""
import csv
import hashlib
import json
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select

from db.eval_models import EvalRun, Trial
from db.types import sha256
from infra.workspace import workspace_id

SUITE = 'frozen_research_pilot/v1'
LIMITATIONS = [
    'AI-only proxy judgments; not human validation or overall recall.',
    'Small retrospective samples with partial blinding; not evidence of live detection or investment returns.',
    'The offline prompt comparison is not a production replay; its revised candidates all occupied position A.',
    'Human labels remain unfilled. Recorded pilot data does not update production decisions.',
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load_bundle(directory: Path, *, source_workspace: str):
    """Validate exact saved artifact bytes before constructing a portable record."""
    directory = directory.resolve()
    names = ['frozen.json', 'private-selection.json', 'labels-ai.csv', 'results-ai.json',
             'protocol.md', 'ai/provenance.json', 'holdout/results.json', 'holdout/frozen.json',
             'holdout/selection.json', 'holdout/protocol.md', 'holdout/prompt-before.md',
             'holdout/prompt-after.md', 'holdout/output-before.json', 'holdout/output-after.json',
             'holdout/judge-packet.json', 'holdout/judge-labels.json']
    blobs = {name: (directory / name).read_bytes() for name in names}
    hashes = {name: hashlib.sha256(value).hexdigest() for name, value in blobs.items()}
    data = {name: json.loads(value) for name, value in blobs.items() if name.endswith('.json')}
    frozen, result, provenance = (data[name] for name in ['frozen.json', 'results-ai.json', 'ai/provenance.json'])
    selection, holdout = data['private-selection.json'], data['holdout/results.json']
    for key, name in [('frozen', 'frozen.json'), ('selection', 'private-selection.json'), ('labels', 'labels-ai.csv'), ('protocol', 'protocol.md')]:
        require(result['inputs'][key]['sha256'] == hashes[name], f'Pilot {key} hash mismatch')
    require(provenance['results_sha256'] == hashes['results-ai.json'], 'Results provenance mismatch')
    require(provenance['labels_sha256'] == hashes['labels-ai.csv'], 'Labels provenance mismatch')
    require(provenance['frozen_sha256'] == hashes['frozen.json'], 'Freeze provenance mismatch')
    require(frozen['protocol_sha256'] == hashes['protocol.md'], 'Frozen protocol mismatch')
    require(selection['frozen_sha256'] == hashes['frozen.json'], 'Selection freeze mismatch')
    require(result['status'] == 'scored' and result['review_provenance']['type'] == 'ai', 'Expected scored AI-only pilot')
    require(provenance['evaluator_type'] == 'ai', 'Expected AI provenance')
    for name, expected in holdout['input_hashes'].items():
        require(hashes['holdout/' + name] == expected, f'Holdout input mismatch: {name}')
    require(holdout['judge_packet_sha256'] == hashes['holdout/judge-packet.json'], 'Holdout packet mismatch')
    require(holdout['judge_labels_sha256'] == hashes['holdout/judge-labels.json'], 'Holdout labels mismatch')
    require(data['holdout/frozen.json']['baseline_frozen_sha256'] == hashes['frozen.json'], 'Holdout baseline mismatch')
    rows = list(csv.DictReader(blobs['labels-ai.csv'].decode().splitlines()))
    labels = {row['review_id']: row for row in rows}
    items = frozen['review_items']
    require(len(rows) == len(labels) == len(items) == result['unique_review_items'], 'Pilot item count mismatch')
    require(set(labels) == {item['review_id'] for item in items}, 'Pilot label IDs mismatch')
    require(all(row['evaluator_type'] == 'ai' and row['evaluator_id'] == provenance['evaluator_id'] for row in rows), 'Pilot evaluator mismatch')
    for item in items:
        for source in item['sources']:
            require(hashlib.sha256(source['full_text'].encode()).hexdigest() == source['full_text_sha256'], 'Source text hash mismatch')
    report = (directory.parent / 'docs/EVALUATION_REPORT.md').read_text()
    hashes['report.md'] = hashlib.sha256(report.encode()).hexdigest()
    payload = {
        'title': 'Historical research · AI-only pilot', 'source_workspace': source_workspace,
        'results': result, 'provenance': provenance, 'holdout': holdout,
        'protocol': blobs['protocol.md'].decode(), 'report': report,
        'limitations': LIMITATIONS, 'artifact_hashes': hashes,
        'items': [{**item, 'label': labels[item['review_id']],
                   'memberships': selection['items'][item['review_id']]['memberships']} for item in items],
    }
    return payload


def import_bundle(db, payload, *, owner_id: str):
    require(payload['source_workspace'] == workspace_id(), 'Pilot source workspace must match the destination workspace')
    fingerprint = sha256(payload)
    identifier = 'evpilot_' + fingerprint[:24]
    row = db.get(EvalRun, identifier)
    if row:
        require(row.suite == SUITE and row.fingerprint == fingerprint and sha256(row.metrics) == fingerprint,
                'Existing pilot record failed integrity verification')
        return row, False
    row = EvalRun(id=identifier, suite=SUITE, level='research_pilot', fingerprint=fingerprint,
                  card={'evaluator_type': 'ai', 'format': SUITE, 'artifact_hashes': payload['artifact_hashes']},
                  metrics=payload, passed=None, visibility='workspace', owner_id=owner_id)
    db.add(row)
    db.flush()
    return row, True


def checked(row):
    if row.fingerprint != sha256(row.metrics):
        raise HTTPException(409, 'Retained pilot failed integrity verification')
    return row


def get(db, identifier):
    row = db.scalar(select(EvalRun).where(EvalRun.id == identifier, EvalRun.suite == SUITE))
    if row is None:
        raise HTTPException(404, 'Recorded pilot not found')
    return checked(row)


def summary(row):
    checked(row)
    payload = row.metrics
    return {'id': row.id, 'title': payload['title'], 'evaluator_type': 'ai', 'status': 'scored',
            'recorded_at': row.created_at.isoformat(), 'fingerprint': row.fingerprint,
            'unique_review_items': payload['results']['unique_review_items'],
            'cohort_counts': payload['results']['cohort_counts']}


def list_pilots(db):
    return [summary(row) for row in db.scalars(select(EvalRun).where(EvalRun.suite == SUITE).order_by(EvalRun.created_at.desc()).limit(100))]


def detail(row):
    payload = row.metrics
    return {**summary(row), **{key: payload[key] for key in ['results', 'provenance', 'holdout', 'protocol', 'report', 'limitations']},
            'integrity': {'verified': True, 'artifact_hashes': payload['artifact_hashes']}}


ENGINEERING_RECEIPTS = [
    ('ai/final-audit.json', 'engineering/evaluation_artifact_audit/v1', 'Evaluation artifact audit'),
    ('ai/reproduction.json', 'engineering/evaluation_reproduction/v1', 'Clean-checkout score reproduction'),
]


def load_engineering_receipts(directory: Path):
    """Retain receipts as software evidence, verifying their recorded input hashes."""
    directory = directory.resolve()
    records = []
    for path, suite, title in ENGINEERING_RECEIPTS:
        raw = (directory / path).read_bytes()
        receipt = json.loads(raw)
        bindings = receipt.get('input_hashes', receipt.get('byte_identical_outputs_and_unchanged_human_files', {}))
        require(bool(bindings), 'Engineering receipt has no bound inputs')
        for relative, expected in bindings.items():
            target = (directory.parent / relative).resolve()
            require(target.is_relative_to(directory), 'Engineering receipt input must remain inside eval directory')
            require(hashlib.sha256(target.read_bytes()).hexdigest() == expected,
                    f'Engineering receipt input hash mismatch: {relative}')
        status = receipt.get('status')
        require(status in ('passed', 'passed_with_limitation'), 'Engineering receipt has not passed')
        require(not receipt.get('errors'), 'Engineering receipt reports errors')
        records.append({'suite': suite, 'metrics': {
            'title': title, 'status': status, 'source_artifact': 'eval/' + path,
            'source_sha256': hashlib.sha256(raw).hexdigest(),
            **({'checks_passed': receipt['checks_passed']} if 'checks_passed' in receipt else
               {'outputs_compared': len(bindings)}),
            'limitation': 'Integrity and reproducibility checks only; not validation of AI judgments or production gains.',
            'receipt': receipt,
        }})
    return records


def import_related_records(db, payload, receipts, *, owner_id: str):
    """Populate existing Experiment/Engineering ledgers without promoting a prompt."""
    require(payload['source_workspace'] == workspace_id(), 'Pilot source workspace must match the destination workspace')
    result = payload['holdout']
    hypothesis = 'Retaining essential qualifications in the factual claim improves supported claim repair (v2 vs v3)'
    reason = ('AI-only offline evaluation; not promoted. All revised candidates occupied position A, '
              'so position bias is confounded with prompt version. No human validation or production uplift established.')
    config = {'kind': 'offline_claim_repair_comparison', 'source_workspace': payload['source_workspace'],
              'evaluator_type': 'ai', 'results': result,
              'source_artifact': 'eval/holdout/results.json',
              'source_sha256': payload['artifact_hashes']['holdout/results.json']}
    fingerprint = sha256(config)
    trial_id = 'trial_offline_' + fingerprint[:24]
    def arm(key, name):
        count = result['counts'][key]
        return {'name': name, 'value': count['fully_supported'] / count['count'],
                'supported': count['fully_supported'], 'total': count['count'],
                'counts': count, 'evaluator_type': 'ai'}
    champion, challenger = arm('before', 'Version 2'), arm('after', 'Version 3')
    trial = db.get(Trial, trial_id)
    trial_created = trial is None
    if trial:
        require(trial.config_hash == fingerprint and sha256(trial.config) == fingerprint,
                'Existing experiment failed integrity verification')
        require(trial.champion == champion and trial.challenger == challenger,
                'Existing experiment comparison changed')
    else:
        trial = Trial(id=trial_id, hypothesis=hypothesis, config=config, config_hash=fingerprint,
                      author=owner_id, metric='fully_supported', champion=champion, challenger=challenger,
                      decision='evaluated', decided_by='AI-only offline review', reason=reason)
        db.add(trial)
    runs = []
    for record in receipts:
        metrics = record['metrics']
        fingerprint = sha256({'workspace': workspace_id(), 'suite': record['suite'], 'metrics': metrics})
        identifier = 'evcheck_' + fingerprint[:24]
        row = db.get(EvalRun, identifier)
        created = row is None
        if row:
            require(row.suite == record['suite'] and row.fingerprint == fingerprint and row.metrics == metrics,
                    'Existing engineering receipt failed integrity verification')
        else:
            row = EvalRun(id=identifier, suite=record['suite'], level='engineering', fingerprint=fingerprint,
                          card={'source_artifact': metrics['source_artifact'], 'source_sha256': metrics['source_sha256'],
                                'interpretation': metrics['limitation']}, metrics=metrics, passed=True,
                          visibility='workspace', owner_id=owner_id)
            db.add(row)
        runs.append({'id': identifier, 'created': created, 'suite': record['suite']})
    db.flush()
    return {'experiment': {'id': trial_id, 'created': trial_created, 'decision': trial.decision}, 'engineering_checks': runs}
