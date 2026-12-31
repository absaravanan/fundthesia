"""Explicit future activation caps and automatic-check intervals; no hidden private inventory."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select

from db.investment_monitor_models import MonitorDefinition, MonitorLifecycleEvent
from db.workspace_models import Workspace
from infra.workspace import current_scope
from services.workspaces.runtime import resolved_settings


def limits(db, *, snapshot=False):
    cache_key = ('investment_monitor_limits', current_scope().workspace_id, current_scope().configuration_revision)
    if snapshot and cache_key in db.info:
        return db.info[cache_key]
    selected = [(resolved_settings(db, pinned=pinned, allow_archived=True).get('investment') or {}).get('monitor_limits') or {}
        for pinned in (True, False)]
    result = {}
    for field in ('max_active_shared', 'max_active_private_per_member', 'minimum_interval_minutes'):
        values = [item[field] for item in selected if item.get(field) is not None]
        result[field] = (max(values) if field == 'minimum_interval_minutes' else min(values)) if values else None
    if snapshot:
        db.info[cache_key] = result
    return result


def active_query(*, visibility, owner_id=None):
    replaced = select(MonitorDefinition.previous_id).where(MonitorDefinition.previous_id.is_not(None))
    latest_action = select(MonitorLifecycleEvent.action).where(MonitorLifecycleEvent.monitor_id == MonitorDefinition.id).order_by(
        MonitorLifecycleEvent.recorded_at.desc(), MonitorLifecycleEvent.id.desc()).limit(1).correlate(MonitorDefinition).scalar_subquery()
    query = select(MonitorDefinition).where(MonitorDefinition.visibility == visibility,
        MonitorDefinition.id.not_in(replaced), or_(latest_action.in_(('resume', 'rearm')),
            and_(latest_action.is_(None), MonitorDefinition.initial_state == 'active')))
    return query.where(MonitorDefinition.owner_id == owner_id) if visibility == 'private' else query


def active_count(db, *, visibility, owner_id=None):
    return db.scalar(select(func.count()).select_from(active_query(visibility=visibility, owner_id=owner_id).subquery()))


def capacity(db, visibility, owner_id, selected):
    cap = selected['max_active_shared' if visibility == 'workspace' else 'max_active_private_per_member']
    if cap is None:
        return
    # All capacity-increasing service writes serialize on one workspace row.
    # Callers already lock an existing parent before acquiring this lock.
    db.scalar(select(Workspace.id).where(Workspace.id == current_scope().workspace_id).with_for_update())
    if active_count(db, visibility=visibility, owner_id=owner_id) >= cap:
        raise HTTPException(409, 'Active monitor limit reached; pause or archive a monitor before activating another')


def definition(db, body, owner_id, *, adds_active):
    selected = limits(db)
    if selected['minimum_interval_minutes'] and body.cadence_minutes < selected['minimum_interval_minutes']:
        raise HTTPException(422, 'Monitor cadence is below the configured minimum automatic interval')
    if adds_active:
        capacity(db, body.visibility, owner_id, selected)


def resume(db, row):
    capacity(db, row.visibility, row.owner_id, limits(db))


def automatic_due(last_at, cadence, cutoff, latest_input, minimum):
    if last_at is None:
        return True
    if last_at + timedelta(minutes=minimum) > cutoff:
        return False
    return last_at + timedelta(minutes=max(cadence, minimum)) <= cutoff or bool(latest_input and latest_input > last_at)
