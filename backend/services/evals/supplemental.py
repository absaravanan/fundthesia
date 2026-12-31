"""Retained AI proxy studies and code coverage audits; never human outcome labels."""
import hashlib
import json
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select

from db.eval_models import EvalRun
from db.types import sha256
from infra.workspace import workspace_id

SUITE = 'supplemental_evaluation/v1'
KINDS = {'workflow', 'forecast'}


def require(value, message):
    if not value:
        raise ValueError(message)


def load_study(path: Path, *, root: Path, source_workspace: str):
    root, path = root.resolve(), path.resolve()
    require(path.is_relative_to(root / 'eval'), 'Study must be retained inside the repository eval directory')
    raw = path.read_bytes()
    data = json.loads(raw)
    require(data.get('kind') in KINDS, 'Unknown study kind')
    require(data.get('evaluator_type') in {'ai', 'code'}, 'Only AI proxies or code audits are supported')
    for name in ['title', 'status', 'method', 'summary']:
        require(isinstance(data.get(name), str) and data[name].strip(), f'Missing {name}')
    require(isinstance(data.get('limitations'), list) and data['limitations'] and all(isinstance(v, str) for v in data['limitations']), 'Explicit limitations required')
    require(isinstance(data.get('metrics'), list), 'Metrics must be a list')
    for metric in data['metrics']:
        require(isinstance(metric, dict) and all(isinstance(metric.get(k), str) for k in ['label', 'value', 'detail']), 'Invalid metric')
    require(isinstance(data.get('tables'), list), 'Tables must be a list')
    for table in data['tables']:
        require(isinstance(table.get('title'), str) and isinstance(table.get('columns'), list) and all(isinstance(c, str) for c in table['columns']), 'Invalid table')
        require(isinstance(table.get('rows'), list) and all(isinstance(row, list) and len(row) == len(table['columns']) and all(isinstance(v, str) for v in row) for row in table['rows']), 'Invalid table rows')
    require(isinstance(data.get('details'), dict), 'Study details required')
    require(isinstance(data.get('input_hashes'), dict) and data['input_hashes'], 'Bound study inputs required')
    for relative, expected in data['input_hashes'].items():
        target = (root / relative).resolve()
        require(target.is_relative_to(root), 'Study inputs must remain inside repository')
        require(hashlib.sha256(target.read_bytes()).hexdigest() == expected, f'Study input hash mismatch: {relative}')
    return {'source_workspace': source_workspace, 'study': data, 'source_artifact': str(path.relative_to(root)), 'source_sha256': hashlib.sha256(raw).hexdigest()}


def import_study(db, payload, *, owner_id='admin'):
    require(payload['source_workspace'] == workspace_id(), 'Study source workspace must match destination')
    fingerprint = sha256(payload)
    identifier = 'evstudy_' + fingerprint[:24]
    row = db.get(EvalRun, identifier)
    if row:
        require(row.suite == SUITE and row.fingerprint == fingerprint and sha256(row.metrics) == fingerprint, 'Existing study failed integrity verification')
        return row, False
    row = EvalRun(id=identifier, suite=SUITE, level=payload['study']['kind'], fingerprint=fingerprint,
                  card={'evaluator_type': payload['study']['evaluator_type'], 'source_sha256': payload['source_sha256']},
                  metrics=payload, passed=None, visibility='workspace', owner_id=owner_id)
    db.add(row)
    db.flush()
    return row, True


def list_studies(db, kind):
    if kind not in KINDS:
        raise HTTPException(404, 'Study category not found')
    rows = db.scalars(select(EvalRun).where(EvalRun.suite == SUITE, EvalRun.level == kind).order_by(EvalRun.created_at.desc()).limit(50))
    result = []
    for row in rows:
        if row.fingerprint != sha256(row.metrics):
            raise HTTPException(409, 'Retained study failed integrity verification')
        result.append({'id': row.id, 'recorded_at': row.created_at.isoformat(), 'fingerprint': row.fingerprint,
                       **row.metrics, 'integrity_verified': True})
    return result
