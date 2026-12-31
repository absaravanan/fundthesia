"""Freeze explicitly selected provider performance and recheck current source rights."""
from datetime import date
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select

from db.investment_performance_models import FundBenchmarkRevision, PerformanceRecord
from db.types import now
from services.investments import performance, reviews


def authority(db, inputs, *, export=False):
    policies = {}
    for selected in inputs.get('performance_records', []):
        provider = performance.readable_provider(db, selected['provider_code'], selected['fund_id'])
        permitted = bool(provider.settings.get('allow_report_export', False))
        if export and not permitted:
            raise HTTPException(403, 'Current provider entitlement does not permit exporting this report with its selected performance data')
        policies[provider.provider_code] = {'provider_code': provider.provider_code, 'revision_id': provider.id, 'report_export_allowed': permitted}
    from services.investments import risk
    for run in inputs.get('scenario_runs', []):
        frozen = run['inputs'].get('risk_dataset')
        if not frozen:
            continue
        dataset = risk.get(db, frozen['id'], now())
        try:
            state = risk.source_check(db, dataset, now(), shared=run['visibility'] == 'workspace', export=export)
        except HTTPException as exc:
            if not export and exc.status_code in (403, 422):
                raise HTTPException(404, 'Selected risk dataset is unavailable under current source/use rights') from exc
            raise
        policies['risk:' + dataset.id] = {'provider_code': 'risk:' + dataset.id,
            'revision_id': str(state['revision']), 'report_export_allowed': state['allow_report_export']}
    return {'export_allowed': all(policy['report_export_allowed'] for policy in policies.values()), 'source_policies': sorted(policies.values(), key=lambda policy: policy['provider_code'])}


def choices(db, fund_id, cutoff):
    rows = db.scalars(select(PerformanceRecord).where(PerformanceRecord.fund_id == fund_id, PerformanceRecord.recorded_at <= cutoff)
        .order_by(PerformanceRecord.recorded_at.desc()).limit(100))
    result = []
    for row in rows:
        try:
            performance.record(db, row.id, cutoff)
        except HTTPException as exc:
            if exc.status_code == 404:
                continue
            raise
        provider = performance.readable_provider(db, row.provider_code, fund_id)
        periods = row.inputs['periods']
        result.append({'id': row.id, 'title': f"{row.inputs['title']} · {periods[0]['start']}–{periods[-1]['end']} · {row.id[-6:]}",
            'start': periods[0]['start'], 'end': periods[-1]['end'], 'currency': row.inputs['metadata']['conventions']['currency'],
            'sample': row.inputs['sample_inputs'], 'report_export_allowed': bool(provider.settings.get('allow_report_export', False))})
    return result


def freeze(db, body, inputs, dependencies):
    windows = {window.record_id: window for window in body.performance_windows}
    inputs['performance_records'] = []
    period_count, contribution_count = 0, 0
    for identifier in body.performance_record_ids:
        row = performance.record(db, identifier, body.knowledge_cutoff)
        if row.fund_id != body.fund_id:
            raise HTTPException(422, 'Selected provider performance must belong to the report fund')
        selected = windows.get(identifier)
        start, end = (selected.start, selected.end) if selected else (None, None)
        original = row.inputs['periods']
        start = start or date.fromisoformat(original[0]['start'])
        end = end or date.fromisoformat(original[-1]['end'])
        if end <= start:
            raise HTTPException(422, 'Performance window must end after its start valuation date')
        zone = ZoneInfo(row.inputs['metadata']['conventions']['valuation_timezone'])
        cutoff_date = body.knowledge_cutoff.astimezone(zone).date()
        if end > cutoff_date:
            raise HTTPException(422, 'A selected performance window cannot extend past the report knowledge cutoff')
        frozen = performance.view(db, row, body.knowledge_cutoff, start, end)
        frozen.pop('source_file_export_allowed', None)
        frozen['outside_reporting_window'] = start < body.period_start.astimezone(zone).date()
        period_count += frozen['summary']['period_count']
        contribution_count += sum(len(period['contributions']) for period in frozen['summary']['periods'])
        if period_count > 120 or contribution_count > 2000:
            raise HTTPException(422, 'Selected performance exceeds this report budget (120 periods / 2000 contributions); choose narrower explicit valuation-date windows')
        inputs['performance_records'].append(frozen)
        inputs['sample_inputs'] = inputs['sample_inputs'] or row.inputs['sample_inputs']
        dependencies.append({'kind': 'performance_record', 'id': row.id, 'content_hash': row.content_hash})
    return reviews.json_value(inputs)


def status(db, dependency, cutoff):
    row = db.get(PerformanceRecord, dependency['id'])
    if row is None or row.recorded_at > min(cutoff, now()):
        return {'warnings': [{'kind': 'performance_record_unavailable', 'input_id': dependency['id'], 'message': 'A selected accepted performance record is unavailable; the report preserves the captured source record.'}], 'contains_superseded_inputs': False}
    # Current display authority is checked separately before exposing the report.
    try:
        performance.record(db, row.id, cutoff)
        if row.content_hash != dependency['content_hash']:
            raise HTTPException(409, 'Accepted source content differs from the captured record')
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        return {'warnings': [{'kind': 'performance_record_integrity', 'input_id': row.id, 'message': 'A selected performance source failed its current integrity check; the report retains the previously captured accepted values.'}], 'contains_superseded_inputs': False}
    warnings = []
    corrected = db.scalar(select(PerformanceRecord.id).where(PerformanceRecord.previous_id == row.id, PerformanceRecord.recorded_at <= cutoff).limit(1))
    if corrected:
        warnings.append({'kind': 'performance_corrected', 'input_id': row.id, 'message': 'A selected provider performance record has a later correction; this report retains its original accepted values.'})
    benchmark = performance.latest(db, FundBenchmarkRevision, 'fund_id', row.fund_id, cutoff)
    if benchmark is None or benchmark.id != row.inputs['benchmark']['id']:
        warnings.append({'kind': 'performance_benchmark_changed', 'input_id': row.id, 'message': 'Fund benchmark settings have changed; the performance comparison in this report retains its frozen benchmark and conventions.'})
    return {'warnings': warnings, 'contains_superseded_inputs': bool(corrected)}
