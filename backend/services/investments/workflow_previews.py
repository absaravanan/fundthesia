"""Fixed private preview chains on the existing durable task/workflow runtime."""
import asyncio

from fastapi import HTTPException

from db.background_models import BackgroundTask
from db.base import SessionLocal
from db.data_models import Evidence
from db.types import sha256
from services.background import runner
from services.investments import access, reports, reviews, scenarios, valuation
from services.investments.report_contracts import InvestmentReportSelection
from services.investments.scenario_contracts import ScenarioRunRequest, ScenarioSelection
from services.investments.valuation_contracts import ValuationRunRequest, ValuationSelection
from services.investments.workflow_steps import STAGES
from services.workflow import engine
from services.workflow.clock import Clock
from services.workspaces.runtime import default_pack

KINDS = {'valuation': ('verify', ValuationSelection, ValuationRunRequest, valuation),
    'scenarios': ('check_constraints', ScenarioSelection, ScenarioRunRequest, scenarios),
    'reports': ('verify', InvestmentReportSelection, None, reports)}


def selection_inputs(db, kind, selection, principal, clock):
    _, selection_type, request_type, service = KINDS[kind]
    selection = selection_type.model_validate(selection)
    if kind == 'reports':
        return reports.frozen_inputs(db, selection, principal, review_cutoff=clock.as_of)
    body = request_type(**selection.model_dump(), knowledge_cutoff=clock.as_of, idempotency_key='workflow-preview-only')
    return service.frozen_inputs(db, body, principal)


def require_pack(principal, pack):
    from services.agents_v2.scope import allowed_pack
    if not allowed_pack(principal, pack):
        raise HTTPException(403, 'Investment preview catalog is outside this account scope')


def validate_selection(kind, selection, principal, clock, *, pack=None):
    """Own the synchronous session inside its worker thread, retaining scope.

    This validates only; cancellation must not create a financial run or start
    a workflow from a thread that can outlive its awaiting request/task.
    """
    pack = pack or default_pack()
    require_pack(principal, pack)
    with SessionLocal() as db:
        access.writer(db, principal)
        # Fail invalid selections before creating jobs. Execution rechecks them.
        selection_inputs(db, kind, selection, principal, clock)
    return pack


async def launch(kind, selection, principal, clock):
    # to_thread propagates workspace/account/configuration ContextVars. Never
    # pass a live SQLAlchemy session across this boundary.
    pack = await asyncio.to_thread(validate_selection, kind, selection, principal, clock)
    try:
        tid = await runner.spawn(kind='investment_preview', target=kind, args={'selection': selection},
            spawned_by=f'user:{principal.user_id}', user_id=principal.user_id, principal=principal,
            tier='analyst', timeout_s=600, budget_usd=0, pack=pack, clock=clock)
    except runner.BackgroundError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {'task_id': tid, 'status': 'queued', 'kind': kind, 'clock': clock.to_dict(),
        'persisted_financial_run': False}


async def execute_preview(task):
    principal, tier = runner.principal_of(task)
    require_pack(principal, task.args['__pack__'])
    if tier not in ('analyst', 'operator') or task.target not in KINDS:
        raise runner.BackgroundError('Investment previews require a typed selection and analyst execution')
    clock = Clock.from_dict(task.args['__clock__'])
    selection = runner.user_args(task)['selection']
    await asyncio.to_thread(validate_selection, task.target, selection, principal, clock, pack=task.args['__pack__'])
    stages = STAGES[task.target]
    body = {'name': f'investment_{task.target}_preview', 'clock': {'mode': 'live'},
        'caps': {'max_fan_out': 1}, 'steps': [
            {'id': name, 'block': f'{task.target}.{name}',
             **({'input_from': stages[index - 1]} if index else {})}
            for index, name in enumerate(stages)]}
    result = await engine.run_preset(task.args['__pack__'], body['name'], clock=clock,
        pins=task.args['__config_pins__'], trigger='agent', triggered_by=f'user:{principal.user_id}',
        preset_body=body, params={'selection': selection, 'background_task_id': task.id,
            'background_task_attempt': task.attempt_token})
    failed = result['status'] != 'succeeded'
    return {'summary': f'Private {task.target} preview {result["status"]}', 'result': result,
        'workflow_run_id': result['id'], 'failed': failed, 'error': result.get('error'), 'cost_usd': result['cost_usd']}


def task(db, identifier, principal):
    row = db.get(BackgroundTask, identifier)
    if row is None or row.kind != 'investment_preview' or row.user_id != principal.user_id:
        raise HTTPException(404, 'Private investment preview not found')
    return row


def output(db, row, principal):
    from sqlalchemy import select

    from db.workflow_models import StepRun, WorkflowRun
    from services.investments.preview_recovery import controls

    access.writer(db, principal)
    require_pack(principal, row.args['__pack__'])
    run = db.get(WorkflowRun, row.workflow_run_id) if row.workflow_run_id else None
    steps = db.scalars(select(StepRun).where(StepRun.run_id == run.id).order_by(StepRun.started_at)).all() if run else []
    result = {'task_id': row.id, 'kind': row.target, 'status': row.status, 'error': row.error, **controls(row),
        'workflow_run_id': row.workflow_run_id, 'workflow_status': run.status if run else None,
        'clock': row.args['__clock__'], 'persisted_financial_run': False,
        'steps': [{'step': step.step, 'status': step.status, 'error': step.error} for step in steps],
        'preview': None}
    if row.status == 'succeeded' and run and run.status == 'succeeded':
        reference = (run.output or {}).get(KINDS[row.target][0])
        evidence = db.get(Evidence, reference.get('evidence_id')) if isinstance(reference, dict) else None
        if (evidence is None or evidence.owner_id != principal.user_id or evidence.visibility != 'private'
                or evidence.run_id != run.id or evidence.producer != f'step:{row.target}.{KINDS[row.target][0]}'
                or evidence.value.get('payload_hash') != sha256(evidence.value.get('payload'))
                or evidence.value['payload_hash'] != reference.get('payload_hash')):
            raise HTTPException(409, 'Private workflow output failed its integrity check')
        # Current rights must still allow the complete result to be displayed.
        fresh = selection_inputs(db, row.target, evidence.value['payload']['selection'], principal,
            Clock.from_dict(row.args['__clock__']))
        payload = evidence.value['payload']
        unchanged = sha256(fresh) == (sha256({key: payload[key] for key in fresh}) if row.target == 'reports' else payload['input_hash'])
        if not unchanged:
            raise HTTPException(409, 'Preview dependencies changed; start a fresh calculation')
        result['preview'] = evidence.value['payload']
    return reviews.json_value(result)
