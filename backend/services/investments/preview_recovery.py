"""Owner-controlled recovery of interrupted private previews; no financial saves."""
import asyncio
from contextlib import contextmanager
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from db.background_models import BackgroundTask
from db.base import SessionLocal
from db.types import new_id, now, sha256
from db.workflow_models import WorkflowRun
from services.background import runner
from services.investments import access
from services.workflow import engine
from services.workflow.clock import Clock


def controls(row):
    deadline = row.started_at + timedelta(seconds=row.timeout_s + 60) if row.started_at else None
    expired = deadline is not None and now() >= deadline
    return {'recovery_available_at': deadline,
        'can_restart_interrupted': (row.status == 'running' and not row.cancel_requested_at and expired)
            or (row.status == 'failed' and bool((row.progress or {}).get('preview_recovery_key'))),
        'can_finalize_cancellation': row.status == 'cancel_requested' and bool(row.cancel_requested_at) and expired}


def authority(db, row, principal):
    from services.investments.workflow_previews import require_pack
    access.writer(db, principal)
    if row is None or row.kind != 'investment_preview' or row.user_id != principal.user_id:
        raise HTTPException(404, 'Private investment preview not found')
    retained, tier = runner.principal_of(row)
    if tier not in ('analyst', 'operator'):
        raise HTTPException(403, 'Preview recovery requires the original analyst grant')
    access.writer(db, retained)
    require_pack(retained, row.args['__pack__'])
    return retained, tier


@contextmanager
def locked(identifier, principal):
    try:
        with SessionLocal() as db:
            snapshot = db.get(BackgroundTask, identifier)
            authority(db, snapshot, principal)
            run_id = snapshot.workflow_run_id
            # Workflow commits acquire locks in this same order: workflow then
            # parent task. NOWAIT keeps recovery from waiting on active commits.
            run = db.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update(nowait=True)) if run_id else None
            row = db.scalar(select(BackgroundTask).where(BackgroundTask.id == identifier)
                .execution_options(populate_existing=True).with_for_update(nowait=True))
            retained, tier = authority(db, row, principal)
            if row.workflow_run_id != run_id:
                raise HTTPException(409, 'Preview execution changed; refresh its status')
            yield db, row, run, retained, tier
    except OperationalError as exc:
        if (getattr(exc.orig, 'pgcode', None) or getattr(exc.orig, 'sqlstate', None)) == '55P03':
            raise HTTPException(409, 'Preview is committing or changing; refresh its status before recovery') from exc
        raise


async def restart(identifier, principal):
    from services.investments.workflow_previews import validate_selection
    with SessionLocal() as db:
        row = db.get(BackgroundTask, identifier)
        retained, _ = authority(db, row, principal)
        if not controls(row)['can_restart_interrupted']:
            raise HTTPException(409, 'Only an interrupted preview past its execution deadline and grace can be restarted')
        target, args = row.target, dict(row.args)
    # Validate current inputs before fencing the retained task; no live session
    # crosses the thread boundary and no workflow starts from this thread.
    await asyncio.to_thread(validate_selection, target, args['selection'], retained,
        Clock.from_dict(args['__clock__']), pack=args['__pack__'])
    with locked(identifier, principal) as (db, row, run, retained, tier):
        if row.target != target or sha256(row.args) != sha256(args):
            raise HTTPException(409, 'Retained preview selection changed; refresh its status')
        if not controls(row)['can_restart_interrupted']:
            raise HTTPException(409, 'Preview is no longer eligible for restart')
        if row.status == 'running':
            recovery_key = f'preview-recovery:{row.id}:{row.attempt_token}'
            row.attempt_token = new_id('attempt')
            row.cancel_requested_at = row.cancel_requested_at or now()
            row.status, row.ended_at, row.result = 'failed', now(), None
            row.error = 'Interrupted preview fenced for a new private calculation'
            row.progress = {**(row.progress or {}), 'preview_recovery_key': recovery_key}
            engine.cancel_in_session(db, run, reason='Interrupted preview replaced after execution deadline')
        key = row.progress['preview_recovery_key']
        arguments = dict(kind='investment_preview', target=target,
            args={'selection': args['selection'], 'recovered_from_task_id': identifier},
            principal=retained, user_id=retained.user_id, spawned_by=f'user:{retained.user_id}', tier=tier,
            timeout_s=600, budget_usd=0, pack=args['__pack__'], clock=Clock.from_dict(args['__clock__']),
            config_pins=args['__config_pins__'], idempotency_key=key,
            request_hash=sha256([target, args['selection'], args['__clock__'], args['__config_pins__']]))
        db.commit()
    try:
        task_id = await runner.spawn(**arguments)
    except runner.BackgroundError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {'task_id': task_id, 'recovered_from_task_id': identifier, 'persisted_financial_run': False}


def finalize_cancellation(identifier, principal):
    with locked(identifier, principal) as (db, row, run, _, _):
        if row.status == 'cancelled' and (row.progress or {}).get('preview_cancellation_finalized'):
            return {'task_id': row.id, 'status': 'cancelled', 'persisted_financial_run': False}
        if not controls(row)['can_finalize_cancellation']:
            raise HTTPException(409, 'Only a requested preview cancellation past its execution deadline and grace can be finalized')
        row.attempt_token = new_id('attempt')
        row.status, row.ended_at, row.result, row.error = 'cancelled', now(), None, None
        row.summary = 'Interrupted private preview cancellation completed'
        row.progress = {**(row.progress or {}), 'preview_cancellation_finalized': True}
        engine.cancel_in_session(db, run)
        db.commit()
    return {'task_id': identifier, 'status': 'cancelled', 'persisted_financial_run': False}
