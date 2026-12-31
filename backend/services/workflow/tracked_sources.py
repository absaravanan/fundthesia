"""Bounded recurring collection and model processing for explicitly selected sources."""
from __future__ import annotations

from copy import deepcopy
from datetime import timedelta

from sqlalchemy import select

from db.base import SessionLocal
from db.platform_models import Connection, ScheduleRun, SourceItem
from db.types import new_id, now
from infra.scheduler.pipelines import RunContext, register_pipeline


@register_pipeline('workflow.tracked_sources', queue='pipelines',
    description='Collect declared source streams and process their recent captured items without notifications.')
async def tracked_sources(ctx: RunContext, *, connection_ids: list[str], streams: list[str],
                          pack: str = 'frontier', preset: str = 'frontier.events',
                          max_items: int = 4, window_days: int = 2, budget_usd: float = .04):
    from infra.connectors.runtime import sync_connection
    from services.config import store
    from services.llm import budget
    from services.workflow import engine
    from services.workflow.clock import Clock
    if (not 1 <= len(connection_ids) <= 4 or not streams or not 1 <= max_items <= 20
            or not 1 <= window_days <= 90 or not 0 < budget_usd <= .20):
        raise ValueError('Tracked collection exceeds operational bounds')
    with SessionLocal() as db:
        for cid in connection_ids:
            connection = db.get(Connection, cid)
            if connection is None or not connection.is_enabled:
                raise ValueError('An enabled accessible connection is required')
            config = connection.config or {}
            owners = len(config.get('users', [])) + len(config.get('orgs', []))
            # Only this connector stream currently guarantees a bounded live page
            # from configuration; runtime max_records alone is a batch boundary.
            if (connection.connector_type != 'github' or streams != ['repos'] or config.get('repos')
                    or not 1 <= owners <= 4 or not 1 <= int(config.get('repo_page_size', 100)) <= 100
                    or 2 * owners * int(config.get('repo_page_size', 100)) > max_items):
                raise ValueError('Tracked collection requires explicitly bounded GitHub owner repo pages')
        configured = store.get_active(db, pack, 'preset', preset)
        if configured is None:
            raise ValueError('Configured research preset is missing')
        body = deepcopy(configured.body)
    collected = {}
    for cid in connection_ids:
        collected[cid] = await sync_connection(cid, trigger='schedule', schedule_run_id=ctx.run_id,
            streams=streams, max_records=max_items)
    cutoff = now()
    with SessionLocal() as db:
        items = list(db.scalars(select(SourceItem.item_id).where(SourceItem.connection_id.in_(connection_ids),
            SourceItem.available_at > cutoff - timedelta(days=window_days), SourceItem.available_at <= cutoff)
            .order_by(SourceItem.available_at.desc(), SourceItem.item_id).limit(max_items)))
        rid = new_id('run')
        cap = budget.set_budget(db, scope='run', scope_key=rid, period='total', cap_usd=budget_usd, action='skip_llm')
        cap.hard = True
        db.commit()
    # This scheduled path delivers research records; notification delivery is separately authorized.
    body['steps'] = [step for step in body['steps'] if step['block'] not in
        {'insights.alert', 'insights.send', 'insights.decision_log'}]
    body['caps'] = {**body.get('caps', {}), 'budget_usd': budget_usd}
    run = await engine.run_preset(pack, preset, clock=Clock.live(window_days), run_id=rid,
        trigger='schedule', triggered_by=ctx.schedule_id, schedule_run_id=ctx.run_id, preset_body=body,
        params={'skip_sync': True, 'source_item_ids': items, 'max_items': max_items,
            'analyst': False, 'implications': False, 'research_decisions': {'cluster_scan_limit': 20}})
    with SessionLocal() as db:
        scheduled = db.get(ScheduleRun, ctx.run_id)
        if scheduled is not None:
            scheduled.workflow_run_id = rid
            db.commit()
    ctx.log('tracked_sources.processed', workflow_run_id=rid, source_item_ids=items, status=run['status'])
    if run['status'] == 'failed':
        raise RuntimeError(f'Tracked source research run {rid} failed: {run.get("error")}')
    return {'workflow_run_id': rid, 'status': run['status'], 'source_item_ids': items,
        'collection': collected, 'cost_usd': run['cost_usd'], 'notifications': 'none',
        'coverage': 'Bounded recent capture sample; pending model decisions remain pending, not rejected.'}
