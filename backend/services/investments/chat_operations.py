"""Chat adapters over the existing typed, authorized product endpoints.

The request-local application overrides only authentication with the already
bound execution principal. Endpoint dependencies, contracts and service checks
are unchanged. No credential, network request or global override is created.
"""
import copy
import importlib
import json
from contextlib import AsyncExitStack
from urllib.parse import quote, urlencode

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.dependencies.utils import solve_dependencies
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute, request_response
from pydantic import Field
from starlette.requests import Request

from db.base import SessionLocal
from infra.workspace import current_scope
from services.agents_v2.tools.base import Req, ToolError
from services.auth import current_identity, current_principal, workspace_principal
from services.investments import access
from services.workspaces.capabilities import path_capability, require_tool

MODULES = (
    'portfolio', 'investment_metrics', 'investment_reviews', 'investment_monitoring',
    'investment_relevance', 'investment_reports', 'investment_valuation', 'investment_workflows',
    'investment_scenarios', 'investment_risk', 'investment_performance', 'theses', 'entity_research', 'reports',
)
SYSTEM_MODULES = ('research_evaluation', 'forecast_evaluation', 'workflow_measurement', 'schedules')
# Product console configuration only; account credentials and arbitrary code/ops are excluded.
OTHER_MODULES = ('console', 'knowledge', 'management', 'workspaces')
WORKSPACE_OPERATIONS = {'get_workspace', 'edit_workspace', 'configuration', 'revisions', 'draft', 'publish_configuration'}
OPERATION_PURPOSES = {
    'portfolio.funds.get': 'Find permitted fund names and resolve a fund choice without asking users for technical IDs',
    'portfolio.portfolio_summary.get': 'Accepted holdings, exposure, concentration, weights and missing price FX NAV coverage',
    'investment_monitoring.create_item.post': 'Create a finding-linked private review item, accountable follow-up, assignee and due date',
    'investment_monitoring.review_items.get': 'Read accountable review items and finding-linked follow-ups',
    'investment_reports.preview.post': 'Preview a selected private committee report or investment review brief',
    'investment_reports.save.post': 'Save a frozen selected private committee report or investment review brief',
    'workspaces.configuration.get': 'Read workspace modules, navigation, settings and runtime configuration',
}


class OperationCall(Req):
    operation_id: str = Field(min_length=1, max_length=250)
    path: dict[str, str] = Field(default_factory=dict, max_length=20)
    query: dict = Field(default_factory=dict, max_length=40)
    body: dict | list | None = None
    attachment_id: str | None = Field(default=None, min_length=1, max_length=200)


def routes():
    result = {}
    modules = [f'api.intel.{name}' for name in MODULES]
    modules += [f'api.system.{name}' for name in SYSTEM_MODULES]
    modules += [f'api.{name}' for name in OTHER_MODULES]
    for module in modules:
        for route in importlib.import_module(module).router.routes:
            if not isinstance(route, APIRoute):
                continue
            if module == 'api.workspaces' and route.name not in WORKSPACE_OPERATIONS:
                continue
            for method in sorted(route.methods - {'HEAD', 'OPTIONS'}):
                key = f'{module.rsplit(".", 1)[-1]}.{route.name}.{method.lower()}'
                if key in result:
                    raise RuntimeError('Ambiguous chat operation identity')
                result[key] = (method, route)
    return result


def readonly(method, route):
    return method == 'GET' or (method == 'POST' and (
        route.path.endswith(('/preview', '/dry-run', '/dry-run-page'))
        and '/workflow-previews/' not in route.path))


def lookup(identifier):
    selected = routes().get(identifier)
    if selected is None:
        raise ToolError('Unknown portfolio operation; discover its exact ID first', code='invalid_args', retry='change_request')
    return selected


def dependency_access(route, principal):
    """Reuse only known, pure authorization dependencies before discovery/HITL."""
    pending, checks = [route.dependant], []
    while pending:
        dependency = pending.pop()
        pending.extend(dependency.dependencies)
        call = dependency.call
        module, name = getattr(call, '__module__', ''), getattr(call, '__name__', '')
        if module == 'api.common' and name in ('writer', 'operator'):
            call(p=principal)
            checks.append('not_read_only' if name == 'writer' else 'role:operator')
        elif module == 'services.auth.permissions' and name == 'check':
            import inspect
            call(p=principal)
            permission = inspect.getclosurevars(call).nonlocals.get('name')
            if permission:
                checks.append('permission:' + permission)
    return sorted(set(checks))


def authorize(ctx, method, route):
    scope = current_scope()
    if (scope.workspace_id, scope.user_id) != (ctx.principal.workspace_id, ctx.principal.user_id):
        raise HTTPException(403, 'Operation execution scope differs from its owner')
    with SessionLocal() as db:
        principal = workspace_principal(db, ctx.principal, scope.workspace_id)
        if not readonly(method, route):
            access.live(ctx.as_of.isoformat() if ctx.clock.is_replay else None)
            if principal.read_only:
                raise HTTPException(403, 'Read-only users cannot apply portfolio actions')
            if route.path.startswith('/workspaces/') and principal.role != 'admin':
                raise HTTPException(403, 'Workspace configuration changes require its administrator')
        if route.path.startswith('/workspaces/') and route.name == 'revisions' and principal.role != 'admin':
            raise HTTPException(403, 'Workspace configuration history requires its administrator')
        dependency_access(route, principal)
    require_tool('portfolio')
    capability = path_capability(route.path)
    if capability:
        require_tool(capability)
    return principal


def describe(ctx, identifier=None, search='', offset=0, limit=30):
    items = []
    selected = {identifier: lookup(identifier)} if identifier else routes()
    for key, (method, route) in selected.items():
        purpose = OPERATION_PURPOSES.get(key, '')
        searchable = f'{key} {route.path} {route.summary or ""} {route.name} {purpose}'.casefold()
        searchable = searchable.replace('_', ' ').replace('-', ' ').replace('/', ' ').replace('.', ' ')
        if search and not all(term in searchable for term in search.casefold().replace('_', ' ').replace('-', ' ').split()):
            continue
        try:
            principal = authorize(ctx, method, route)
        except (HTTPException, ToolError):
            continue
        item = {'operation_id': key, 'method': method, 'path': route.path,
            'read_only': readonly(method, route), 'approval_required': not readonly(method, route),
            'access': {'dependency_checks': dependency_access(route, principal),
                'service_checks': 'Original endpoint policy; selected fund, record, visibility and configuration may require additional authority'},
            'description': route.description or purpose or route.summary or route.name.replace('_', ' ')}
        if identifier:
            schema = get_openapi(title='Portfolio operation', version='1', routes=[route])
            item['request'] = schema['paths'][route.path][method.lower()]
            item['definitions'] = schema.get('components', {}).get('schemas', {})
            if key == 'knowledge.upload.post':
                item['attachment_contract'] = {
                    'attachment_id': 'Required: an owned private chat attachment; original bytes are forwarded.',
                    'body': None,
                    'query': 'Explicit kind (file or document) and visibility (private or workspace) are required. Filename defaults to the attachment filename.',
                }
            if key.startswith('schedules.'):
                from services.investments.agent_schedules import AgentReviewInput
                item['agent_target_args'] = AgentReviewInput.model_json_schema()
                item['event_trigger_contract'] = 'Optional trigger_topics filters committed events for the selected fund before invoking the supervisor. Empty means timer-based. Event triggers require max_concurrency=1 and use the existing schedule cadence; no matching new events means zero LLM calls.'
        items.append(item)
    return {'operations': items[offset:offset + limit], 'total': len(items),
        'next_offset': offset + limit if offset + limit < len(items) else None,
        'instructions': 'Discover an operation ID, request its schema, supply path/query/body exactly. '
            'Use portfolio_read for read-only operations and portfolio_action for approved changes. '
            'All existing endpoint validation and authority apply. No trading operations.'}


def prepare(ctx, request, *, write):
    method, original = lookup(request.operation_id)
    if readonly(method, original) == write:
        raise ToolError('Use the matching read/action tool for this operation', code='invalid_args', retry='change_request')
    principal = authorize(ctx, method, original)
    if 'workspace_id' in request.path and request.path['workspace_id'] != ctx.principal.workspace_id:
        raise HTTPException(403, 'Chat operations remain in the selected workspace')
    if original.path.startswith('/manage/') and request.path.get('resource'):
        from api.management import access as management_access
        with SessionLocal() as db:
            management_access(db, request.path['resource'], principal, write=write)
    if set(request.path) != set(original.param_convertors):
        raise HTTPException(422, 'Supply exactly the path parameters in the discovered schema')
    path = original.path
    for key, value in request.path.items():
        if not value or '/' in value or '\\' in value or value in ('.', '..'):
            raise HTTPException(422, 'Path identifiers must be single nonempty record IDs')
        path = path.replace('{'+key+'}', quote(value, safe=''))
    query = dict(request.query)
    if ctx.clock.is_replay:
        query['as_of'] = ctx.as_of.isoformat()
    if len(json.dumps(request.model_dump(), default=str)) > 1500000:
        raise HTTPException(422, 'Operation selection exceeds the supported request size')
    if request.operation_id == 'knowledge.upload.post':
        from services.chat import attachments
        if not request.attachment_id or request.body is not None:
            raise HTTPException(422, 'Knowledge upload requires an owned attachment_id and no JSON body')
        if query.get('kind') not in ('file', 'document') or query.get('visibility') not in ('private', 'workspace'):
            raise HTTPException(422, 'Explicitly select the uploaded knowledge kind and visibility')
        with SessionLocal() as db:
            row = attachments.get(db, request.attachment_id)
            query.setdefault('filename', row.filename)
    elif request.attachment_id:
        from services.chat import attachments
        if not isinstance(request.body, dict):
            raise HTTPException(422, 'An attached CSV requires an object body and a csv_text field in the operation schema')
        annotation = original.body_field.field_info.annotation if original.body_field else None
        fields = getattr(annotation, 'model_fields', {})
        if 'csv_text' not in fields:
            raise HTTPException(422, 'This operation does not accept an attached CSV')
        with SessionLocal() as db:
            row = attachments.get(db, request.attachment_id)
            if not (row.filename or '').lower().endswith('.csv'):
                raise HTTPException(422, 'Select a CSV attachment for this operation')
            from services.files import blobs
            try:
                text = blobs.get_bytes(row.blob_key).decode('utf-8-sig')
            except UnicodeDecodeError:
                raise HTTPException(422, 'CSV attachment must use UTF-8') from None
            request.body = {**request.body, 'csv_text': text}
            if 'filename' in fields:
                request.body['filename'] = row.filename
    app = FastAPI()
    # Reauthorize both before dependency validation and at actual execution.
    def identity():
        return authorize(ctx, method, original)
    app.dependency_overrides = {current_principal: identity, current_identity: identity}
    route = copy.copy(original)
    route.dependency_overrides_provider = app
    route.app = request_response(route.get_route_handler())
    app.router.routes = [route]
    return app, route, method, path, query, principal


async def preflight(ctx, selection):
    """Validate contracts and dependency permissions without executing the endpoint."""
    request = OperationCall.model_validate(selection)
    app, route, method, path, query, _ = prepare(ctx, request, write=True)
    payload = json.dumps(request.body).encode() if request.body is not None else b''
    scope = {'type': 'http', 'method': method, 'path': path, 'raw_path': path.encode(),
        'root_path': '', 'query_string': urlencode(query, doseq=True).encode(),
        'headers': [(b'content-type', b'application/json')], 'path_params': request.path,
        'app': app, 'scheme': 'http', 'server': ('chat.local', 80)}
    async def receive():
        return {'type': 'http.request', 'body': payload, 'more_body': False}
    async with AsyncExitStack() as stack:
        scope.update(fastapi_inner_astack=stack, fastapi_function_astack=stack, fastapi_middleware_astack=stack)
        solved = await solve_dependencies(request=Request(scope, receive), dependant=route.dependant,
            body=request.body, dependency_overrides_provider=app, async_exit_stack=stack,
            embed_body_fields=route._embed_body_fields)
        if solved.errors:
            raise HTTPException(422, 'Arguments do not match the selected operation schema: '+str(solved.errors)[:1500])
    if request.operation_id == 'investment_reports.save.post':
        # A rejected report preview must never become an approval request.
        # Use the same deterministic service; this does not save anything.
        from services.investments import reports
        from services.investments.report_contracts import InvestmentReportSelection, SaveInvestmentReport
        body = SaveInvestmentReport.model_validate(request.body)
        selection = InvestmentReportSelection.model_validate(body.model_dump(exclude={
            'expected_preview_hash', 'consent_shared_selection', 'idempotency_key'}))
        with SessionLocal() as db:
            prepared = reports.preview(db, selection, authorize(ctx, method, route))
            if prepared['blockers']:
                raise HTTPException(422, {'message': 'Resolve report preview blockers before requesting save approval',
                    'blockers': prepared['blockers']})
            if prepared['preview_hash'] != body.expected_preview_hash:
                raise HTTPException(409, 'Report preview changed; preview the selection again before approval')



async def execute(ctx, request, *, write=False):
    app, route, method, path, query, _ = prepare(ctx, request, write=write)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://chat.local') as client:
        if request.operation_id == 'knowledge.upload.post':
            from services.chat import attachments
            from services.files import blobs
            with SessionLocal() as db:
                attachment = attachments.get(db, request.attachment_id)
                data = blobs.get_bytes(attachment.blob_key)
                content_type = attachment.content_type or 'application/octet-stream'
            response = await client.request(method, path, params=query, content=data,
                headers={'content-type': content_type})
        else:
            response = await client.request(method, path, params=query, json=request.body)
    if response.status_code >= 400:
        try:
            detail = response.json().get('detail', 'Portfolio operation unavailable')
        except (ValueError, AttributeError):
            detail = 'Portfolio operation unavailable'
        raise HTTPException(response.status_code, detail)
    if 'application/json' in response.headers.get('content-type', ''):
        result = response.json()
    elif response.headers.get('content-type', '').startswith(('text/', 'application/csv')):
        result = {'text': response.text, 'content_type': response.headers.get('content-type')}
    else:
        # Binary files remain in the existing authorized endpoint, not model text.
        result = {'download_path': path+'?'+urlencode(query, doseq=True), 'content_type': response.headers.get('content-type'),
            'bytes': len(response.content), 'qualification': 'Download through the authorized product endpoint.'}
    links = []
    if isinstance(result, dict) and isinstance(result.get('id'), str) and result['id'].startswith('ibr_'):
        links = [{'label': 'Open private report' if result.get('visibility') == 'private' else 'Open report',
            'url': '/intel/reports/' + quote(result['id'], safe='')}]
    return {'operation_id': request.operation_id, 'status_code': response.status_code, 'result': result, 'links': links,
        'knowledge_cutoff': ctx.as_of.isoformat(), 'read_only': readonly(method, route)}


def retained_access(db, value):
    """Copied chat-tool payloads retain current source and selected-record rights."""
    import re

    from db.investment_metric_models import ExpectationComparison, ExpectationRevision, MetricObservation
    from db.investment_review_models import InvestmentDecision, ThesisAssumption
    from db.investment_scenario_models import PortfolioScenarioRevision, PortfolioScenarioRun
    from db.investment_valuation_models import ValuationModelRevision, ValuationRun
    from db.types import now
    from services.auth.service import execution_principal
    from services.investments import (
        metrics,
        performance,
        report_retention,
        reports,
        reviews,
        risk,
        scenarios,
        valuation,
    )

    report_retention.require_available(db, value, 'private', artifact='Retained portfolio operation')
    pending, seen, count = [value], set(), 0
    readers = {
        'obs': (MetricObservation, lambda row: metrics.observation_view(row, db)),
        'exp': (ExpectationRevision, lambda row: metrics.expectation_view(row, db)),
        'cmp': (ExpectationComparison, lambda row: metrics.comparison_view(db, row, now())),
        'idr': (InvestmentDecision, lambda row: reviews.revision_view(db, row)),
        'asm': (ThesisAssumption, lambda row: reviews.revision_view(db, row)),
        'vmr': (ValuationModelRevision, lambda row: valuation.model_view(db, row)),
        'vru': (ValuationRun, lambda row: valuation.run_view(db, row)),
        'psr': (PortfolioScenarioRevision, lambda row: scenarios.revision_view(db, row)),
        'psu': (PortfolioScenarioRun, lambda row: scenarios.run_view(db, row)),
    }
    while pending:
        item = pending.pop()
        count += 1
        if count > 100000:
            raise HTTPException(404, 'Retained portfolio operation exceeds the access-check bound')
        if isinstance(item, dict):
            if isinstance(item.get('inputs'), dict):
                report_retention.require_calculation(db, item['inputs'], 'private')
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, str) and re.fullmatch(r'kb_[0-9a-f]{32}', item) and item not in seen:
            from db.knowledge_models import KnowledgeItem
            from services.auth.permissions import permission
            permission('console:view_knowledge')(p=execution_principal())
            if db.get(KnowledgeItem, item) is None:
                raise HTTPException(404, 'Retained knowledge selection is unavailable')
            seen.add(item)
        elif isinstance(item, str) and re.fullmatch(r'(?:obs|exp|cmp|idr|asm|vmr|vru|psr|psu|pfr|rds|ibr)_[0-9a-f]{16}', item) and item not in seen:
            seen.add(item)
            prefix = item.split('_')[0]
            if prefix == 'pfr':
                performance.record(db, item)
            elif prefix == 'rds':
                risk.source_check(db, risk.get(db, item, now()), now())
            elif prefix == 'ibr':
                reports.get(db, item, execution_principal(), now())
            else:
                model, render = readers[prefix]
                row = db.get(model, item)
                if row is None:
                    raise HTTPException(404, 'Retained portfolio selection is unavailable')
                render(row)
