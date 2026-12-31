"""Private financial preview chains over the same services used by the product.

Checkpoints contain references, not financial payloads. Every stage rechecks
authority and source eligibility; none saves or approves a financial run.
"""
from contextlib import contextmanager

from fastapi import HTTPException
from pydantic import ValidationError

from db.data_models import Evidence
from db.types import now, sha256
from services.auth.service import execution_principal
from services.evidence import store
from services.investments import (
    access,
    report_render,
    reports,
    reviews,
    scenario_compute,
    scenarios,
    valuation,
    valuation_compute,
)
from services.investments.report_contracts import InvestmentReportSelection
from services.investments.scenario_contracts import ScenarioRunRequest
from services.investments.valuation_contracts import ValuationRunRequest
from services.workflow.step import DataError, step

POLICY = dict(critical=True, deterministic_only=True, requires_private_run=True, cacheable=False,
    input='PrivateInvestmentSelectionOrArtifact', output='PrivateInvestmentArtifact')
STAGES = {'valuation': ('freeze_inputs', 'compute', 'verify'),
    'scenarios': ('freeze_inputs', 'compute', 'check_constraints'),
    'reports': ('freeze_review_inputs', 'verify')}


@contextmanager
def database(ctx):
    try:
        if not ctx.private or ctx.clock.as_of > now():
            raise DataError('Investment previews require a private workflow and a non-future clock')
        principal = execution_principal()
        from services.agents_v2.scope import allowed_pack
        if not allowed_pack(principal, ctx.view.pack):
            raise DataError('Investment preview catalog is outside this account scope')
        with ctx.session() as db:
            access.writer(db, principal)
            yield db, principal
    except (HTTPException, ValidationError, PermissionError) as exc:
        raise DataError(str(getattr(exc, 'detail', exc))) from exc


def contract(ctx, kind, selection):
    model = ValuationRunRequest if kind == 'valuation' else ScenarioRunRequest
    # Clock and write controls belong to the harness, never a predecessor/agent.
    selection = dict(selection)
    for key in ('knowledge_cutoff', 'idempotency_key', 'expected_preview_hash'):
        if key in selection:
            raise DataError(f'Workflow selection must omit harness-owned {key}')
    return model(**selection, knowledge_cutoff=ctx.clock.as_of, idempotency_key='workflow-preview-only')


def prepare(ctx, db, principal, kind, selection):
    service = valuation if kind == 'valuation' else scenarios
    return service.frozen_inputs(db, contract(ctx, kind, selection), principal)


def retain(ctx, db, kind, stage, payload, parents=()):
    payload = reviews.json_value(payload)
    value = {'schema': 'investment_workflow/v1', 'kind': kind, 'stage': stage,
        'run_id': ctx.run_id, 'clock': ctx.clock.to_dict(), 'payload': payload,
        'payload_hash': sha256(payload), 'persisted_financial_run': False}
    row = store.put(db, kind='tool_result', value=value, producer=f'step:{kind}.{stage}',
        run_id=ctx.run_id, available_at=ctx.clock.as_of, visibility='private', inputs=parents,
        meta={'schema': value['schema'], 'pack': ctx.view.pack, 'workflow_run_id': ctx.run_id})
    return {'evidence_id': row.id, 'payload_hash': value['payload_hash'], 'kind': kind, 'stage': stage,
        'input_hash': payload['input_hash'], 'preview_hash': payload.get('preview_hash'),
        'status': payload.get('result', {}).get('status',
            ('blocked' if payload.get('blockers') else 'verified') if stage == 'verify' and kind == 'reports' else 'inputs_frozen'),
        'sample_inputs': payload['inputs']['sample_inputs'], 'persisted_financial_run': False,
        'retrospective_calculation': ctx.clock.is_replay}


def read(ctx, db, reference, kind, stage):
    if not isinstance(reference, dict) or not isinstance(reference.get('evidence_id'), str):
        raise DataError('Select exactly one preceding private investment artifact')
    row = db.get(Evidence, reference['evidence_id'])
    if (row is None or row.visibility != 'private' or row.owner_id != execution_principal().user_id
            or row.producer != f'step:{kind}.{stage}' or row.run_id != ctx.run_id
            or row.meta.get('pack') != ctx.view.pack or row.available_at != ctx.clock.as_of):
        raise DataError('Investment artifact does not belong to this account, workflow, stage and clock')
    value = row.value
    if (value.get('schema') != 'investment_workflow/v1' or value.get('run_id') != ctx.run_id
            or value.get('clock') != ctx.clock.to_dict() or value.get('kind') != kind or value.get('stage') != stage
            or value.get('payload_hash') != sha256(value.get('payload'))
            or reference.get('payload_hash') != value['payload_hash']):
        raise DataError('Investment artifact integrity check failed')
    payload = value['payload']
    if payload['input_hash'] != sha256(payload['inputs']):
        raise DataError('Frozen investment input integrity check failed')
    return row, payload


def freeze(ctx, inp, kind):
    with database(ctx) as (db, principal):
        selection = inp if inp is not None else ctx.params.get('selection')
        if not isinstance(selection, dict):
            raise DataError('An explicit typed financial selection is required')
        inputs = prepare(ctx, db, principal, kind, selection)
        parents = [source['id'] for source in inputs['evidence_bundle']]
        return retain(ctx, db, kind, 'freeze_inputs',
            {'selection': selection, 'inputs': inputs, 'input_hash': sha256(inputs)}, parents)


def advance(ctx, inp, kind, *, verify=False):
    with database(ctx) as (db, principal):
        row, payload = read(ctx, db, inp, kind, 'compute' if verify else 'freeze_inputs')
        fresh = prepare(ctx, db, principal, kind, payload['selection'])
        if sha256(fresh) != payload['input_hash']:
            raise DataError('Selected investment inputs or source permissions changed; start a new preview')
        calculator = valuation_compute if kind == 'valuation' else scenario_compute
        result = calculator.compute(payload['inputs'])
        digest = sha256([payload['inputs'], result])
        if verify and (sha256(result) != sha256(payload['result']) or digest != payload['preview_hash']):
            raise DataError('Deterministic investment output verification failed')
        output = {**payload, 'result': result, 'preview_hash': digest}
        if verify:
            output['verification'] = {'deterministic_output_matches': True, 'current_access_checked': True,
                'input_integrity_checked': True, 'human_approval': False,
                'qualification': 'Calculation consistency over selected retained inputs. Does not independently verify analyst assumptions or predict outcomes.'}
        stage = STAGES[kind][-1] if verify else 'compute'
        return retain(ctx, db, kind, stage, output, [row.id])


@step('valuation.freeze_inputs', **POLICY)
def valuation_freeze(ctx, inp):
    """Freeze selected valuation inputs and sources into same-run private evidence."""
    return freeze(ctx, inp, 'valuation')


@step('valuation.compute', **POLICY)
def valuation_calculate(ctx, inp):
    """Calculate the registered equity valuation evaluator over checked frozen inputs."""
    return advance(ctx, inp, 'valuation')


@step('valuation.verify', **POLICY)
def valuation_verify(ctx, inp):
    """Recheck source authority and deterministic valuation consistency without approval."""
    return advance(ctx, inp, 'valuation', verify=True)


@step('scenarios.freeze_inputs', **POLICY)
def scenarios_freeze(ctx, inp):
    """Freeze selected accepted holdings, funded changes, sources and risk inputs privately."""
    return freeze(ctx, inp, 'scenarios')


@step('scenarios.compute', **POLICY)
def scenarios_calculate(ctx, inp):
    """Calculate the registered scenario evaluator over checked frozen inputs."""
    return advance(ctx, inp, 'scenarios')


@step('scenarios.check_constraints', **POLICY)
def scenarios_verify(ctx, inp):
    """Verify scenario calculation and retained mandate checks without approving changes."""
    return advance(ctx, inp, 'scenarios', verify=True)


def report_selection(ctx, selection):
    body = InvestmentReportSelection.model_validate(selection)
    if body.knowledge_cutoff > ctx.clock.as_of:
        raise DataError('Report knowledge cutoff cannot exceed the workflow review clock')
    return body


@step('reports.freeze_review_inputs', **POLICY)
def reports_freeze(ctx, inp):
    """Freeze only explicitly selected permitted report records and accountable actions privately."""
    with database(ctx) as (db, principal):
        selection = inp if inp is not None else ctx.params.get('selection')
        body = report_selection(ctx, selection)
        frozen = reports.frozen_inputs(db, body, principal, review_cutoff=ctx.clock.as_of)
        sources = [row['id'] for row in frozen['dependencies'] if row['kind'] == 'source']
        return retain(ctx, db, 'reports', 'freeze_review_inputs',
            {'selection': body.model_dump(mode='json'), **frozen, 'input_hash': sha256(frozen['inputs'])}, sources)


@step('reports.verify', **POLICY)
def reports_verify(ctx, inp):
    """Render selected report inputs and verify their exact numerical provenance without saving or publishing."""
    with database(ctx) as (db, principal):
        row, payload = read(ctx, db, inp, 'reports', 'freeze_review_inputs')
        body = report_selection(ctx, payload['selection'])
        fresh = reports.frozen_inputs(db, body, principal, review_cutoff=ctx.clock.as_of)
        if sha256(fresh) != sha256({key: payload[key] for key in fresh}):
            raise DataError('Selected report inputs, accountability or source permissions changed; start a new preview')
        prepared = reports.render_preview(body, fresh)
        if not prepared['verification']['ok'] or not report_render.numeric_provenance_valid(
                prepared['inputs'], prepared['body'], prepared['verification']):
            raise DataError('Report deterministic rendering or numerical provenance check failed')
        result = {**payload, **prepared, 'workflow_verification': {'input_integrity_checked': True,
            'current_access_checked': True, 'numeric_provenance_checked': True, 'human_approval': False,
            'qualification': 'Exact selected-record rendering and numerical provenance, not independent fact verification or authorization to publish.'}}
        return retain(ctx, db, 'reports', 'verify', result, [row.id])
