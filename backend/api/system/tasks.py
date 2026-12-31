from fastapi import APIRouter, Depends, HTTPException, Query

from api.common import writer
from db.background_models import BackgroundTask
from db.base import SessionLocal
from services.auth import Principal, current_principal
from services.background import runner

router = APIRouter(prefix="/system/tasks", tags=["system"])


def visible_task(task_id: str, p: Principal):
    with SessionLocal() as db:
        task = db.get(BackgroundTask, task_id)
        if task is None or (not p.at_least("operator") and task.user_id != p.user_id):
            raise HTTPException(404, "Task not found")


@router.get("")
def list_tasks(thread_id: str | None = None, limit: int = Query(default=50, ge=1, le=200),
               offset: int = Query(default=0, ge=0, le=9223372036854775807),
               p: Principal = Depends(current_principal)) -> list[dict]:
    return runner.list_tasks(thread_id=thread_id, user_id=None if p.at_least("operator") else p.user_id,
                             limit=limit, offset=offset)


@router.get("/{task_id}")
def task_output(task_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    visible_task(task_id, p)
    if as_of:
        from api.common import parse_as_of
        from services.chat.progress import stage
        at = parse_as_of(as_of)
        with SessionLocal() as db:
            task = db.get(BackgroundTask, task_id)
            if task.created_at > at:
                raise HTTPException(404, 'Task was not available at this cutoff')
            state = stage(task.status, task.ended_at, at, True, task.started_at)
            if task.ended_at is None or task.ended_at > at:
                return {**runner.serialise(task), 'status': state, 'summary': None,
                    'ended_at': None, 'cost_usd': None, 'result': None, 'output': None,
                    'qualification': 'No completed output was retained by this cutoff. Start/end timestamps establish the displayed execution phase.'}
    return runner.output(task_id)


@router.post("/{task_id}/cancel")
def cancel(task_id: str, p: Principal = Depends(writer)) -> dict:
    visible_task(task_id, p)
    return {"cancelled": runner.cancel(task_id)}
