"""Versioned provider/benchmark settings, staged file acceptance and scoped reads."""
from hashlib import sha256 as byte_hash

from fastapi import HTTPException
from sqlalchemy import select

from db.investment_performance_models import (
    FundBenchmarkRevision,
    PerformanceImport,
    PerformanceProviderRevision,
    PerformanceRecord,
)
from db.kg_models import Node
from db.platform_models import Connection
from db.types import new_id, now, sha256
from services.files import blobs
from services.investments import access, performance_compute, performance_csv, reviews


def configuration_view(row):
    return {key: getattr(row, key) for key in ('id', 'previous_id', 'settings', 'authored_by', 'recorded_at')} | {
        'fund_id': getattr(row, 'fund_id', None), 'provider_code': getattr(row, 'provider_code', None)}


def latest(db, model, field, value, cutoff=None):
    return db.scalar(select(model).where(getattr(model, field) == value, model.recorded_at <= min(cutoff or now(), now()))
        .order_by(model.recorded_at.desc(), model.id.desc()).limit(1))


def save_configuration(db, body, principal, *, provider=False):
    permission = 'console:manage_connectors' if provider else 'console:manage_knowledge'
    access.writer(db, principal, role='admin', permission=permission)
    model = PerformanceProviderRevision if provider else FundBenchmarkRevision
    field, value = ('provider_code', body.provider_code) if provider else ('fund_id', body.fund_id)
    digest = sha256(body.model_dump(mode='json'))
    existing = db.scalar(select(model).where(model.authored_by == principal.user_id, model.idempotency_key == body.idempotency_key))
    if existing:
        compatible = {digest}
        if provider and not body.allow_report_export:
            compatible.add(sha256(body.model_dump(mode='json', exclude={'allow_report_export'})))
        if existing.request_hash not in compatible:
            raise HTTPException(409, 'Configuration request key was used for different inputs')
        return configuration_view(existing)
    current = latest(db, model, field, value)
    if body.previous_id != (current.id if current else None):
        raise HTTPException(409, 'Performance configuration changed; reload before saving')
    if provider:
        for fund_id in body.fund_ids:
            access.node(db, fund_id, 'fund')
        if body.connection_id and db.get(Connection, body.connection_id) is None:
            raise HTTPException(422, 'Selected source connection is unavailable')
    else:
        access.node(db, value, 'fund')
        db.scalar(select(Node).where(Node.id == value).with_for_update())
    settings = body.model_dump(mode='json', exclude={'previous_id', 'idempotency_key', field})
    row = model(id=new_id('ppr' if provider else 'fbr'), **{field: value}, previous_id=body.previous_id,
        settings=settings, authored_by=principal.user_id, recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, 'investment_performance')
    return configuration_view(row)


def save_benchmark(db, body, principal):
    return save_configuration(db, body, principal)


def save_provider(db, body, principal):
    return save_configuration(db, body, principal, provider=True)


def import_settings(db, fund_id, provider_id, benchmark_id):
    provider, benchmark = db.get(PerformanceProviderRevision, provider_id), db.get(FundBenchmarkRevision, benchmark_id)
    if provider is None or benchmark is None or benchmark.fund_id != fund_id:
        raise HTTPException(422, 'Select registered provider and benchmark settings for this fund')
    current_provider = latest(db, PerformanceProviderRevision, 'provider_code', provider.provider_code)
    current_benchmark = latest(db, FundBenchmarkRevision, 'fund_id', fund_id)
    if current_provider.id != provider.id or current_benchmark.id != benchmark.id:
        raise HTTPException(409, 'Provider or benchmark configuration changed; restage the source file with current settings')
    settings = provider.settings
    if not settings['enabled'] or not settings['allow_workspace_display'] or fund_id not in settings['fund_ids']:
        raise HTTPException(422, 'This provider is disabled or not entitled for workspace performance imports for this fund')
    if settings['connection_id']:
        connection = db.get(Connection, settings['connection_id'])
        if connection is None or not connection.is_enabled:
            raise HTTPException(422, 'The linked source connection is disabled or unavailable')
    return provider, benchmark


def import_view(db, row, cutoff=None):
    provider = db.get(PerformanceProviderRevision, row.provider_revision_id)
    if provider is None:
        raise HTTPException(404, 'Performance source is unavailable')
    readable_provider(db, provider.provider_code, row.fund_id)
    accepted = db.scalar(select(PerformanceRecord).where(PerformanceRecord.import_id == row.id, PerformanceRecord.recorded_at <= (cutoff or now())))
    digest = sha256([row.id, row.request_hash, row.validation, row.provider_revision_id, row.benchmark_revision_id])
    return {'id': row.id, 'fund_id': row.fund_id, 'title': row.title, 'filename': row.filename, 'checksum': row.checksum,
        'source_record_key': row.source_record_key, 'previous_record_id': row.previous_record_id, 'metadata': row.metadata_,
        'recorded_at': row.recorded_at, 'validation': row.validation, 'status': 'accepted' if accepted else 'staged',
        'record_id': accepted.id if accepted else None, 'preview_hash': digest}


def stage(db, body, principal):
    access.writer(db, principal, role='operator', permission='console:manage_connectors')
    access.node(db, body.fund_id, 'fund')
    digest = sha256(body.model_dump(mode='json'))
    old = db.scalar(select(PerformanceImport).where(PerformanceImport.authored_by == principal.user_id, PerformanceImport.idempotency_key == body.idempotency_key))
    if old:
        if old.request_hash != digest:
            raise HTTPException(409, 'Import request key was used for different source data')
        return import_view(db, old)
    provider, benchmark = import_settings(db, body.fund_id, body.provider_revision_id, body.benchmark_revision_id)
    if body.conventions.model_dump(mode='json') != benchmark.settings['conventions'] or body.benchmark_code != benchmark.settings['benchmark_code']:
        raise HTTPException(422, 'Imported currency, fee, corporate-action/FX, calendar, timezone or benchmark identity differs from the selected fund configuration')
    validation = performance_csv.parse(db, body)
    metadata = body.model_dump(mode='json', exclude={'csv_text', 'filename', 'title', 'idempotency_key'})
    row = PerformanceImport(id=new_id('pfi'), fund_id=body.fund_id, provider_revision_id=provider.id, benchmark_revision_id=benchmark.id,
        previous_record_id=body.previous_record_id, source_record_key=body.source_record_key, title=body.title, filename=body.filename,
        file_key=blobs.put_bytes(body.csv_text.encode('utf-8'), 'csv', prefix=f'workspaces/{sha256(principal.workspace_id)[:24]}/performance'),
        checksum=sha256(body.csv_text), metadata_=metadata, validation=validation, authored_by=principal.user_id,
        recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, 'investment_performance')
    return import_view(db, row)


def readable_provider(db, code, fund_id):
    provider = latest(db, PerformanceProviderRevision, 'provider_code', code)
    if provider is None or not provider.settings['allow_workspace_display'] or fund_id not in provider.settings['fund_ids']:
        raise HTTPException(404, 'Performance source is unavailable under current workspace entitlement')
    return provider


def record(db, identifier, cutoff=None):
    cutoff = min(cutoff or now(), now())
    row = db.get(PerformanceRecord, identifier)
    if row is None or row.recorded_at > cutoff:
        raise HTTPException(404, 'Accepted performance record is unavailable at this cutoff')
    readable_provider(db, row.provider_code, row.fund_id)
    if row.content_hash != sha256(row.inputs):
        raise HTTPException(409, 'Accepted performance failed its immutable input integrity check')
    return row


def accept(db, identifier, body, principal):
    access.writer(db, principal, role='operator', permission='console:manage_connectors')
    row = db.scalar(select(PerformanceImport).where(PerformanceImport.id == identifier).with_for_update())
    if row is None:
        raise HTTPException(404, 'Performance import not found')
    accepted = db.scalar(select(PerformanceRecord).where(PerformanceRecord.import_id == row.id))
    if accepted:
        return view(db, record(db, accepted.id), now())
    if import_view(db, row)['preview_hash'] != body.expected_preview_hash:
        raise HTTPException(409, 'The staged source selection changed; review it again')
    if not row.validation['valid']:
        raise HTTPException(422, 'Correct the reported source validation errors before acceptance')
    provider, benchmark = import_settings(db, row.fund_id, row.provider_revision_id, row.benchmark_revision_id)
    if byte_hash(source_file(row.file_key)).hexdigest() != row.checksum:
        raise HTTPException(409, 'Staged file failed its original-source hash check')
    if row.previous_record_id:
        previous = record(db, row.previous_record_id)
        if (previous.fund_id, previous.provider_code, previous.source_record_key) != (row.fund_id, provider.provider_code, row.source_record_key):
            raise HTTPException(422, 'A correction retains its fund, provider and source-report identity')
        if db.scalar(select(PerformanceRecord.id).where(PerformanceRecord.previous_id == previous.id)):
            raise HTTPException(409, 'This record already has a correction; revise the latest accepted record')
        old_windows = [(period['start'], period['end']) for period in previous.inputs['periods']]
        windows = [(period['start'], period['end']) for period in row.validation['periods']]
        if old_windows != windows or previous.inputs['metadata']['conventions'] != row.metadata_['conventions'] or previous.inputs['metadata']['benchmark_code'] != row.metadata_['benchmark_code']:
            raise HTTPException(422, 'A source correction retains its periods and financial conventions; a different series needs a new source-report key')
    inputs = reviews.json_value({'title': row.title, 'fund_id': row.fund_id, 'provider': configuration_view(provider),
        'benchmark': configuration_view(benchmark), 'metadata': row.metadata_, 'periods': row.validation['periods'],
        'source': {'import_id': row.id, 'filename': row.filename, 'checksum': row.checksum, 'adapter': 'performance_csv/v1',
            'description': row.metadata_['source_description'], 'staged_by': row.authored_by, 'staged_at': row.recorded_at},
        'sample_inputs': row.metadata_['sample'], 'authority_attestation': {'accepted_by': principal.user_id, 'at': now(), 'provider_authority_confirmed': True},
        'coverage_warnings': row.validation['warnings'], 'period_boundary': row.validation['period_boundary']})
    accepted = PerformanceRecord(id=new_id('pfr'), import_id=row.id, fund_id=row.fund_id, provider_code=provider.provider_code,
        source_record_key=row.source_record_key, previous_id=row.previous_record_id, inputs=inputs, content_hash=sha256(inputs),
        accepted_by=principal.user_id, recorded_at=now())
    reviews.marked_add(db, accepted, 'investment_performance')
    return view(db, accepted, now())


def view(db, row, cutoff, start=None, end=None):
    current_provider = readable_provider(db, row.provider_code, row.fund_id)
    current_benchmark = latest(db, FundBenchmarkRevision, 'fund_id', row.fund_id, cutoff)
    warnings = []
    review_provider = latest(db, PerformanceProviderRevision, 'provider_code', row.provider_code, cutoff)
    if review_provider and review_provider.id != row.inputs['provider']['id']:
        warnings.append('Provider policy has a newer revision; the accepted source and original policy remain frozen')
    if current_benchmark is None or current_benchmark.id != row.inputs['benchmark']['id']:
        warnings.append('Fund benchmark settings differ at this review cutoff; the comparison retains the originally selected benchmark')
    if db.scalar(select(PerformanceRecord.id).where(PerformanceRecord.previous_id == row.id, PerformanceRecord.recorded_at <= min(cutoff, now()))):
        warnings.append('A provider correction is available; this accepted record is unchanged')
    return {'id': row.id, 'fund_id': row.fund_id, 'provider_code': row.provider_code, 'source_record_key': row.source_record_key,
        'previous_id': row.previous_id, 'recorded_at': row.recorded_at, 'accepted_by': row.accepted_by, 'content_hash': row.content_hash,
        'inputs': row.inputs, 'summary': performance_compute.summary(row.inputs, start, end), 'dependency_warnings': warnings,
        'source_file_export_allowed': current_provider.settings['allow_export']}


def source_bytes(db, row):
    provider = readable_provider(db, row.provider_code, row.fund_id)
    if not provider.settings['allow_export']:
        raise HTTPException(403, 'Current provider entitlement does not permit source file export')
    staged = db.get(PerformanceImport, row.import_id)
    raw = source_file(staged.file_key)
    if byte_hash(raw).hexdigest() != row.inputs['source']['checksum']:
        raise HTTPException(409, 'Source file failed its captured hash check')
    return raw


def source_file(key):
    try:
        return blobs.get_bytes(key)
    except FileNotFoundError as exc:
        raise HTTPException(410, 'The captured provider file is unavailable; its accepted data and source fingerprint remain retained') from exc
