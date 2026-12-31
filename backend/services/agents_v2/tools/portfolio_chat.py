"""Every portfolio product surface is discoverable and invokable by the existing chat supervisor."""
from fastapi import HTTPException
from pydantic import Field

from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool
from services.investments import chat_operations


class CatalogRequest(Req):
    operation_id: str | None = None
    search: str = Field(default='', max_length=200)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=100)


@tool('portfolio_operations', family='compute', tier='core', max_calls=24, request=CatalogRequest, capability='portfolio',
    description='Discover all typed portfolio, thesis, monitoring, evaluation and configuration operations available from chat. Select an operation_id to get its exact request schema before calling portfolio_read or portfolio_action.')
def catalog(ctx: ToolContext, req: CatalogRequest):
    return ToolResult(data=chat_operations.describe(ctx, identifier=req.operation_id, search=req.search, offset=req.offset, limit=req.limit), provenance=ctx.prov('product operation catalog'))


def control_summary(data):
    result = data.get('result')
    summary = {'operation_id': data.get('operation_id'), 'status_code': data.get('status_code'), 'links': data.get('links', [])}
    if isinstance(result, dict):
        for key in ('id', 'status', 'preview_hash', 'blockers', 'sample', 'visibility', 'next_cursor'):
            if key in result:
                summary[key] = result[key]
    return summary


def fail(exc):
    raise ToolError(str(exc.detail), code={403: 'forbidden', 404: 'not_found', 409: 'conflict', 422: 'invalid_args'}.get(exc.status_code, 'unavailable'), retry='change_request') from exc


@tool('portfolio_read', family='compute', tier='core', max_calls=40, request=chat_operations.OperationCall, capability='portfolio',
    evidence=True, private_evidence_output=True, as_of_aware=True, tags=('investment_research',),
    description='Invoke an exact discovered read-only portfolio operation with its typed path/query/body. Supports holdings, expectations, models, scenarios, reports, monitoring, evaluations and console reads. Existing source and role checks apply.')
async def read(ctx: ToolContext, req: chat_operations.OperationCall):
    try:
        data = await chat_operations.execute(ctx, req)
    except HTTPException as exc:
        fail(exc)
    from db.base import SessionLocal
    from services.investments.report_retention import evidence_ids
    with SessionLocal() as db:
        chat_operations.retained_access(db, data)
    return ToolResult(data=data, summary=control_summary(data), inputs=sorted(evidence_ids(data)), provenance=ctx.prov('authorized portfolio product operation'))


@tool('portfolio_action', family='action', tier='core', max_calls=40, request=chat_operations.OperationCall, capability='portfolio',
    read_only=False, hitl=True, mcp=False, evidence=True, private_evidence_output=True,
    as_of_aware=True, tags=('investment_research',),
    description='Apply an exact discovered portfolio product action after user approval in this chat. Endpoint validation, role, source, current revision and idempotency rules are unchanged. Includes imports, drafts, reports, monitoring, assignments and authorized configuration. Never trades.')
async def action(ctx: ToolContext, req: chat_operations.OperationCall):
    try:
        data = await chat_operations.execute(ctx, req, write=True)
    except HTTPException as exc:
        fail(exc)
    from db.base import SessionLocal
    from services.investments.report_retention import evidence_ids
    with SessionLocal() as db:
        chat_operations.retained_access(db, data)
    return ToolResult(data=data, summary=control_summary(data), inputs=sorted(evidence_ids(data)), provenance=ctx.prov('approved portfolio product action'))
