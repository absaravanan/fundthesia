"""Run deployment cron ticks explicitly in each opted-in workspace.

Generic workspaces get common maintenance only. Domain collectors and autonomous
writers require an administrator's versioned runtime configuration.
"""
import asyncio
import functools
import logging

from db.base import SessionLocal
from infra.jobs.execution import active_workspace_ids, bind_execution, capture_execution
from services.auth.service import workspace_service
from services.workspaces.runtime import PERIODIC_TASKS, resolve

logger = logging.getLogger(__name__)
PUBLICATION_TASKS = frozenset({"signals.daily", "signals.weekly", "ops.canary", "evals.settlement"})


def enabled(task_name):
    from sqlalchemy import select

    from db.workspace_models import Workspace, WorkspaceConfigRevision
    from infra.workspace import current_scope
    from services.workspaces.runtime import settings_body
    with SessionLocal() as db:
        runtime = resolve(db)
        if task_name not in runtime.periodic_tasks:
            return False
        if task_name in PUBLICATION_TASKS:
            workspace = db.get(Workspace, current_scope().workspace_id)
            version = current_scope().configuration_revision or workspace.active_revision
            revision = db.scalar(select(WorkspaceConfigRevision).where(
                WorkspaceConfigRevision.workspace_id == workspace.id, WorkspaceConfigRevision.version == version))
            policy = settings_body(workspace, revision)["publication"]
            if not policy["scheduled_publication"] or policy["review_required"]:
                return False
        return True


def workspace_periodic(task_name):
    if task_name not in PERIODIC_TASKS:
        raise ValueError(f"unsupported periodic task: {task_name}")

    def decorate(fn):
        @functools.wraps(fn)
        async def run(*args, **kwargs):
            async def run_workspace(wid):
                try:
                    with workspace_service(wid):
                        envelope = await asyncio.to_thread(capture_execution)
                        with bind_execution(envelope):
                            if not await asyncio.to_thread(enabled, task_name):
                                return wid, None, None
                            return wid, await fn(*args, **kwargs), None
                except Exception as exc:
                    logger.exception("Periodic task %s failed in workspace %s", task_name, wid)
                    return wid, None, exc
            # Each task gets its own ContextVar state. Long-lived stream readers
            # must not prevent another workspace's reader from ever starting.
            outcomes = await asyncio.gather(*(run_workspace(wid) for wid in await asyncio.to_thread(active_workspace_ids)))
            results = {wid: result for wid, result, error in outcomes if error is None and result is not None}
            errors = [error for _, _, error in outcomes if error is not None]
            if errors:
                raise ExceptionGroup(f"{task_name} failed in {len(errors)} workspace(s)", errors)
            return {"workspaces": results}
        return run
    return decorate
