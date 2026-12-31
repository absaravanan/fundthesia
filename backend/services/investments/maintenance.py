"""Revalidate members before private reads; keep results out of shared job logs."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select

from db.base import SessionLocal
from db.investment_monitor_models import InvestmentEvent, MonitorDefinition, MonitorEvaluation
from db.session_models import WorkspaceMember
from db.types import now, sha256
from infra.workspace import current_scope, workspace_scope
from services.auth.service import execution_principal, in_service_context
from services.investments import access, events, monitor_policy, monitoring
from services.workspaces.capabilities import require_path
from services.workspaces.runtime import resolved_settings


def run_scope(*, shared, principal=None):
    if shared and not in_service_context():
        raise PermissionError("Shared scheduled checks require trusted workspace automation")
    with SessionLocal() as db:
        settings = resolved_settings(db)
        for path in ("/intel/watch", "/intel/portfolio"):
            require_path(settings, path)
        if not shared:
            access.writer(db, principal, capability_path="/intel/watch")
            access.writer(db, principal)
        at = now()
        changes = select(func.max(InvestmentEvent.recorded_at)).where(InvestmentEvent.recorded_at <= at,
            InvestmentEvent.topic.in_(events.MONITOR_INPUT_TOPICS))
        if shared:
            changes = changes.where(InvestmentEvent.visibility == "workspace")
        # A personal scope sees only shared inputs and its own private events.
        # Processed markers are not global acknowledgement by every monitor.
        latest_input = db.scalar(changes)
        minimum = monitor_policy.limits(db)['minimum_interval_minutes'] or 0
        query = monitor_policy.active_query(visibility='workspace' if shared else 'private',
            owner_id=principal.user_id if not shared else None)
        # Oldest last-check first prevents newer monitors starving older ones.
        latest = select(MonitorEvaluation.monitor_id.label("parent"),
            func.max(MonitorEvaluation.recorded_at).label("checked")).group_by(MonitorEvaluation.monitor_id).subquery()
        cadence_due = latest.c.checked + func.greatest(MonitorDefinition.cadence_minutes, minimum) * timedelta(minutes=1) <= at
        changed = latest.c.checked < latest_input if latest_input else False
        due = or_(latest.c.checked.is_(None), and_(latest.c.checked + minimum * timedelta(minutes=1) <= at,
            or_(cadence_due, changed)))
        # Filter before applying the batch limit. Quiet long-cadence monitors
        # must not occupy every slot ahead of a recently checked, due monitor.
        query = query.outerjoin(latest, latest.c.parent == MonitorDefinition.id).where(due).order_by(
            latest.c.checked.asc().nullsfirst(), MonitorDefinition.recorded_at, MonitorDefinition.id).limit(200)
        rows = list(db.scalars(query))
        for row in rows:
            if monitoring.lifecycle(db, row)["state"] != "active":
                continue
            last = db.scalar(select(MonitorEvaluation).where(MonitorEvaluation.monitor_id == row.id)
                .order_by(MonitorEvaluation.recorded_at.desc()).limit(1))
            if not monitor_policy.automatic_due(last.recorded_at if last else None, row.cadence_minutes, at, latest_input, minimum):
                continue
            # Concurrent manual checks and other workers serialize at the parent.
            locked = monitoring.get(db, row.id, lock=True)
            if monitoring.lifecycle(db, locked)["state"] != "active":
                continue
            last_locked = db.scalar(select(MonitorEvaluation).where(MonitorEvaluation.monitor_id == row.id)
                .order_by(MonitorEvaluation.recorded_at.desc()).limit(1))
            if not monitor_policy.automatic_due(last_locked.recorded_at if last_locked else None, row.cadence_minutes, at, latest_input, minimum):
                continue
            key = "cadence:" + sha256([events.CONSUMER_VERSION, row.id, int(at.timestamp()) // (max(row.cadence_minutes, minimum) * 60), latest_input])
            monitoring.evaluate_record(db, locked, key)
            events.consume_monitor_inputs(db, locked, at)
        # Source events are durable markers, never notification payloads. The
        # cadence sweep still runs without them to check deadlines and staleness.
        pending = select(InvestmentEvent).where(InvestmentEvent.processed_at.is_(None),
            InvestmentEvent.visibility == ("workspace" if shared else "private"), InvestmentEvent.recorded_at <= at)
        if not shared:
            pending = pending.where(InvestmentEvent.owner_id == principal.user_id)
        for event in db.scalars(pending.limit(500).with_for_update()):
            event.processed_at = now()
        if shared:
            from services.investments.assumption_checks import scheduled
            scheduled(db)
        db.commit()


def sweep():
    if not in_service_context():
        raise PermissionError("Investment maintenance requires trusted workspace automation")
    wid = current_scope().workspace_id
    with SessionLocal() as db:
        settings = resolved_settings(db)
        if "investments.maintenance" not in settings["runtime"]["periodic_tasks"]:
            return
        try:
            require_path(settings, "/intel/watch")
            require_path(settings, "/intel/portfolio")
        except HTTPException as exc:
            if exc.status_code == 404:
                return
            raise
        owners = list(db.scalars(select(WorkspaceMember.user_id).where(WorkspaceMember.workspace_id == wid)))
    run_scope(shared=True)
    private_failure = False
    for owner in owners:
        with workspace_scope(wid, owner):
            try:
                principal = execution_principal()
                # Resolve authority before opening any session containing private
                # monitoring records. Removed/read-only members are skipped.
                if principal.read_only or not principal.at_least("analyst"):
                    continue
                run_scope(shared=False, principal=principal)
            except HTTPException as exc:
                if exc.status_code not in (403, 404):
                    private_failure = True
            except PermissionError:
                continue
            except Exception:
                # Do not forward private SQL parameters, input IDs or values to
                # the shared worker log. Other members still receive their tick.
                private_failure = True
    if private_failure:
        raise RuntimeError("Investment maintenance needs a private-scope retry") from None
