"""Recorded AI pilots must remain separate, immutable and workspace scoped."""
import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from db.types import sha256
from services.auth import Principal
from services.auth.permissions import permission
from services.evals import frozen_pilot as pilot

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def payload():
    return pilot.load_bundle(ROOT / 'eval', source_workspace='frontier')


def test_real_artifacts_keep_ai_labels_and_uncertainty(payload):
    assert len(payload['items']) == 94
    assert {x['label']['evaluator_type'] for x in payload['items']} == {'ai'}
    assert payload['results']['metrics']['extraction']['novelty']['rate'] is None
    assert payload['holdout']['candidate_A_counts']['after'] == 10
    assert len(payload['artifact_hashes']) >= 16


def test_hash_mismatch_rejected_before_import(tmp_path):
    # Copy only the artifact inputs needed by the adapter, then tamper with labels.
    import shutil
    shutil.copytree(ROOT / 'eval', tmp_path / 'eval')
    (tmp_path / 'docs').mkdir()
    shutil.copyfile(ROOT / 'docs/EVALUATION_REPORT.md', tmp_path / 'docs/EVALUATION_REPORT.md')
    path = tmp_path / 'eval/labels-ai.csv'
    path.write_bytes(path.read_bytes().replace(b'codex-ai-pilot-v1', b'human-assessor'))
    with pytest.raises(ValueError, match='labels hash mismatch'):
        pilot.load_bundle(tmp_path / 'eval', source_workspace='frontier')


def test_permission_denies_narrow_token_but_allows_readonly_reviewer():
    check = permission('console:view_evals')
    with pytest.raises(HTTPException) as denied:
        check(Principal('narrow', 'admin', scopes=('console:view_agents',)))
    assert denied.value.status_code == 403
    assert check(Principal('reviewer', 'viewer', read_only=True)).read_only


def test_import_is_idempotent_and_not_human_labeling(payload, monkeypatch):
    monkeypatch.setattr(pilot, 'workspace_id', lambda: 'frontier')
    class DB:
        row = None
        def get(self, model, identifier):
            return self.row
        def add(self, row):
            self.row = row
        def flush(self):
            self.row.created_at = datetime.now(timezone.utc)
    db = DB()
    first, created = pilot.import_bundle(db, payload, owner_id='admin')
    second, duplicate = pilot.import_bundle(db, payload, owner_id='admin')
    assert created and not duplicate and first is second
    assert first.passed is None and first.suite == pilot.SUITE
    assert first.visibility == 'workspace'
    assert pilot.detail(first)['integrity']['verified']
    assert pilot.summary(first)['unique_review_items'] == 94


def test_cross_workspace_import_refused(payload, monkeypatch):
    monkeypatch.setattr(pilot, 'workspace_id', lambda: 'another-workspace')
    with pytest.raises(ValueError, match='source workspace'):
        pilot.import_bundle(None, payload, owner_id='admin')


def test_retained_payload_corruption_is_not_presented(payload):
    row = SimpleNamespace(metrics=copy.deepcopy(payload), fingerprint=sha256(payload))
    row.metrics['results']['metrics']['ranking']['investment']['precision_at_10']['rate'] = 1.0
    with pytest.raises(HTTPException) as rejected:
        pilot.checked(row)
    assert rejected.value.status_code == 409


def test_unknown_pilot_has_no_fallback_to_other_workspace():
    class EmptyDB:
        def scalar(self, query):
            return None
    with pytest.raises(HTTPException) as missing:
        pilot.get(EmptyDB(), 'missing')
    assert missing.value.status_code == 404


def test_related_records_use_existing_ledgers_without_promotion(payload, monkeypatch):
    from db.eval_models import EvalRun, Trial
    monkeypatch.setattr(pilot, 'workspace_id', lambda: 'frontier')
    class DB:
        def __init__(self):
            self.rows = {}
        def get(self, model, identifier):
            return self.rows.get((model, identifier))
        def add(self, row):
            self.rows[(type(row), row.id)] = row
        def flush(self):
            pass
    db = DB()
    receipts = pilot.load_engineering_receipts(ROOT / 'eval')
    original_hash = sha256(payload)
    first = pilot.import_related_records(db, payload, receipts, owner_id='admin')
    second = pilot.import_related_records(db, payload, receipts, owner_id='admin')
    assert first['experiment']['created'] and not second['experiment']['created']
    assert all(r['created'] for r in first['engineering_checks'])
    assert not any(r['created'] for r in second['engineering_checks'])
    assert len(db.rows) == 3 and sha256(payload) == original_hash
    trial = db.get(Trial, first['experiment']['id'])
    assert trial.decision == 'evaluated' and trial.champion['supported'] == 8
    assert trial.challenger['supported'] == 10 and 'position bias' in trial.reason
    assert trial.config['results'] == payload['holdout']
    for record in first['engineering_checks']:
        run = db.get(EvalRun, record['id'])
        assert run.passed is True and run.level == 'engineering'
        assert run.metrics['source_sha256'] == run.card['source_sha256']
        assert 'receipt' in run.metrics and 'not validation' in run.metrics['limitation']


def test_engineering_receipt_bound_input_tampering_refused(tmp_path):
    import shutil
    shutil.copytree(ROOT / 'eval', tmp_path / 'eval')
    (tmp_path / 'eval/results-ai.json').write_text('{}')
    with pytest.raises(ValueError, match='input hash mismatch'):
        pilot.load_engineering_receipts(tmp_path / 'eval')


def test_engineering_receipt_preserves_limitation_status():
    records = pilot.load_engineering_receipts(ROOT / 'eval')
    audit, reproduction = [r['metrics'] for r in records]
    assert audit['status'] == 'passed_with_limitation' and audit['checks_passed'] == 123
    assert audit['receipt']['holdout_limitations']
    assert reproduction['outputs_compared'] == 4
