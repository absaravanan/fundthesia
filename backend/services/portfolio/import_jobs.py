"""Queued reconciliation; a worker never accepts a portfolio snapshot."""
import asyncio
import re
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from db.background_models import BackgroundTask
from db.base import SessionLocal
from db.types import new_id, now, sha256
from services.background import runner
from services.files import blobs
from services.investments import access
from services.investments.contracts import PortfolioImportRequest
from services.portfolio import imports
from services.workflow.clock import Clock


class ImportInterrupted(RuntimeError):
    pass


def authorize(db, principal):
    access.writer(db, principal, role='operator', permission='console:manage_connectors')
    imports.require_importer(principal)


def fence(db, task, principal):
    row = db.scalar(select(BackgroundTask).where(BackgroundTask.id == task.id).with_for_update())
    if (row is None or row.status != 'running' or row.cancel_requested_at or row.attempt_token != task.attempt_token
            or row.started_at is None or now() >= row.started_at + timedelta(seconds=row.timeout_s)):
        raise ImportInterrupted('Portfolio reconciliation was cancelled, expired or superseded; no new stage committed')
    authorize(db, principal)
    return row


async def launch(body, principal):
    with SessionLocal() as db:
        authorize(db, principal)
        imports.require_fund(db, body.fund_id)
    raw = body.csv_text.encode('utf-8')
    key = await asyncio.to_thread(blobs.put_bytes, raw, 'csv', prefix=f'workspaces/{sha256(principal.workspace_id)[:24]}/portfolio')
    digest = sha256(body.model_dump(mode='json', exclude={'idempotency_key', 'filename'}))
    try:
        identifier = await runner.spawn(kind='portfolio_import', target=body.fund_id,
            args={'selection': body.model_dump(mode='json', exclude={'csv_text'}), 'file_key': key, 'checksum': sha256(body.csv_text)},
            principal=principal, user_id=principal.user_id, spawned_by=principal.actor, tier='operator',
            idempotency_key=body.idempotency_key, request_hash=digest, timeout_s=600, clock=Clock.live())
    except runner.BackgroundError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {'task_id': identifier, 'status': 'queued', 'acceptance_performed': False}


def reconcile(task, principal):
    args = runner.user_args(task)
    prefix = f'workspaces/{sha256(principal.workspace_id)[:24]}/portfolio/'
    key = args['file_key']
    if not key.startswith(prefix) or not re.fullmatch(r'sha256/[0-9a-f]{2}/[0-9a-f]{64}\.csv', key[len(prefix):]):
        raise ImportInterrupted('Portfolio source does not belong to this workspace blob namespace')
    raw = blobs.get_bytes(key)
    if len(raw) > 8_000_000 or key != prefix + blobs.key_for(raw, 'csv'):
        raise ImportInterrupted('Retained portfolio source bytes failed their integrity check')
    csv_text = raw.decode('utf-8')
    if sha256(csv_text) != args['checksum']:
        raise ImportInterrupted('Retained portfolio source checksum changed')
    body = PortfolioImportRequest(**args['selection'], csv_text=csv_text)
    if (body.fund_id != task.target or sha256(body.model_dump(mode='json', exclude={'idempotency_key', 'filename'}))
            != task.args.get('__request_hash__')):
        raise ImportInterrupted('Portfolio reconciliation selection failed its request integrity check')

    def progress(processed, total, errors, warnings):
        with SessionLocal() as db:
            row = fence(db, task, principal)
            row.progress = {'phase': 'reconciling', 'processed_rows': processed, 'total_rows': total,
                'errors': errors, 'warnings': warnings}
            db.commit()

    progress(0, None, 0, 0)
    with SessionLocal() as db:
        authorize(db, principal)
        result = imports.stage(db, body, principal, checkpoint=progress)
        row = fence(db, task, principal)
        row.progress = {'phase': 'ready_for_review', 'validation_counts': result.validation_counts, 'import_id': result.id}
        summary = {'summary': 'Portfolio reconciliation ready for explicit human review',
            'result': {'import_id': result.id, 'fund_id': result.fund_id, 'valid': result.validation.valid,
                'validation_counts': result.validation_counts, 'acceptance_performed': False}}
        # A committed stage and its task result become visible together. A
        # cancellation that acquired this lock first prevents this commit;
        # after it commits the task is already terminal, not cancellable.
        row.status, row.ended_at, row.summary, row.result = 'succeeded', now(), summary['summary'], summary['result']
        db.commit()
        return summary


async def execute_import(task):
    principal, tier = runner.principal_of(task)
    if tier != 'operator':
        raise ImportInterrupted('Portfolio reconciliation requires operator execution')
    return await asyncio.to_thread(reconcile, task, principal)


def task(db, identifier, principal):
    authorize(db, principal)
    row = db.get(BackgroundTask, identifier)
    if row is None or row.kind != 'portfolio_import' or row.user_id != principal.user_id:
        raise HTTPException(404, 'Private portfolio reconciliation task not found')
    return row


def output(row):
    deadline = row.started_at + timedelta(seconds=row.timeout_s + 60) if row.started_at else None
    interrupted = row.status == 'failed' and bool((row.progress or {}).get('recovery_request_key'))
    return {'task_id': row.id, 'fund_id': row.target, 'status': row.status, 'progress': row.progress,
        'error': row.error, 'result': row.result, 'acceptance_performed': False,
        'recovery_available_at': deadline,
        'can_finalize_cancellation': row.status == 'cancel_requested' and bool(row.cancel_requested_at)
            and deadline is not None and now() >= deadline,
        'can_recover_interrupted': interrupted or (row.status == 'running' and not row.cancel_requested_at
            and deadline is not None and now() >= deadline),
        'can_retry_dispatch': row.status == 'queued' and row.job_id is None and bool(row.error)}


def locked_recovery_task(db, identifier, principal):
    authorize(db, principal)
    row = db.scalar(select(BackgroundTask).where(BackgroundTask.id == identifier).with_for_update(nowait=True))
    if row is None or row.kind != 'portfolio_import' or row.user_id != principal.user_id:
        raise HTTPException(404, 'Private portfolio reconciliation task not found')
    retained_principal, tier = runner.principal_of(row)
    if tier != 'operator':
        raise HTTPException(403, 'Reconciliation recovery requires the original operator grant')
    authorize(db, retained_principal)
    return row, retained_principal


def finalize_cancellation(identifier, principal):
    """Converge an expired cancellation without dispatching replacement work."""
    try:
        with SessionLocal() as db:
            row, _ = locked_recovery_task(db, identifier, principal)
            if row.status == 'cancelled' and (row.progress or {}).get('cancellation_finalized'):
                return output(row)
            if not output(row)['can_finalize_cancellation']:
                raise HTTPException(409, 'Only a requested cancellation past its execution deadline and recovery grace can be finalized')
            row.attempt_token = new_id('attempt')
            row.status, row.ended_at = 'cancelled', now()
            row.summary = 'Cancelled after execution deadline; no reconciliation result committed'
            row.error, row.result = None, None
            row.progress = {**(row.progress or {}), 'phase': 'cancelled', 'cancellation_finalized': True}
            db.commit()
            return output(row)
    except OperationalError as exc:
        if (getattr(exc.orig, 'pgcode', None) or getattr(exc.orig, 'sqlstate', None)) == '55P03':
            raise HTTPException(409, 'Reconciliation is committing or changing; refresh its status before finalizing cancellation') from exc
        raise


async def recover_interrupted(identifier, principal):
    """Fence an expired attempt before dispatching one replacement request.

    A timeout is not proof that a process died. The attempt token and final
    reconciliation transaction prevent a still-live old process committing.
    The original task, queue job, bytes and import idempotency key are retained.
    """
    try:
        with SessionLocal() as db:
            row, retained_principal = locked_recovery_task(db, identifier, principal)
            if not output(row)['can_recover_interrupted']:
                raise HTTPException(409, 'Only a reconciliation past its execution deadline and recovery grace can be recovered')
            if row.status == 'running':
                request_key = f'recovery:{row.id}:{row.attempt_token}'
                row.attempt_token = new_id('attempt')
                row.status, row.ended_at = 'failed', now()
                row.error = 'Execution deadline elapsed. The interrupted attempt was fenced for operator recovery.'
                row.progress = {**(row.progress or {}), 'recovery_request_key': request_key}
            request_key = row.progress['recovery_request_key']
            args = {**runner.user_args(row), 'recovered_from_task_id': row.id}
            arguments = dict(kind='portfolio_import', target=row.target, args=args, principal=retained_principal,
                user_id=principal.user_id, spawned_by=principal.actor, tier='operator', timeout_s=600,
                pack=row.args['__pack__'], clock=Clock.from_dict(row.args['__clock__']), config_pins=row.args['__config_pins__'],
                idempotency_key=request_key, request_hash=row.args['__request_hash__'])
            db.commit()
    except OperationalError as exc:
        if (getattr(exc.orig, 'pgcode', None) or getattr(exc.orig, 'sqlstate', None)) == '55P03':
            raise HTTPException(409, 'Reconciliation is committing or changing; refresh its status before recovery') from exc
        raise
    try:
        task_id = await runner.spawn(**arguments)
    except runner.BackgroundError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {'task_id': task_id, 'recovered_from_task_id': identifier, 'acceptance_performed': False}


async def retry_dispatch(identifier, principal):
    with SessionLocal() as db:
        row = task(db, identifier, principal)
        if row.status != 'queued' or row.job_id is not None or not row.error:
            raise HTTPException(409, 'Only a retained task with a known dispatch failure can be dispatched again')
        arguments = dict(kind='portfolio_import', target=row.target, args=runner.user_args(row), principal=principal,
            user_id=principal.user_id, spawned_by=row.spawned_by, tier='operator', timeout_s=row.timeout_s,
            pack=row.args['__pack__'], clock=Clock.from_dict(row.args['__clock__']), config_pins=row.args['__config_pins__'],
            idempotency_key=row.args['__request_key__'], request_hash=row.args['__request_hash__'])
    try:
        task_id = await runner.spawn(**arguments)
    except runner.BackgroundError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {'task_id': task_id, 'acceptance_performed': False}
