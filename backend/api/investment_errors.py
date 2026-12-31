"""Stable investment error envelopes with backward-compatible safe detail messages."""
import re
from typing import Any

from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

DOMAIN_PATH = re.compile(r'^/api/(?:workspaces/[^/]+/)?(?:intel/(?:investments|portfolio|reports)(?:/|$)|system/quality/(?:research|forecasts|workflow)(?:/|$))')
CODES = {400: 'invalid_request', 401: 'authentication_required', 403: 'operation_forbidden',
         404: 'resource_unavailable', 405: 'method_not_allowed', 409: 'revision_conflict',
         413: 'payload_too_large', 422: 'invalid_input', 429: 'rate_limited',
         503: 'temporarily_unavailable'}


class InvestmentFieldError(BaseModel):
    field: str
    message: str
    code: str


class InvestmentError(BaseModel):
    code: str
    message: str
    retryable: bool
    detail: str | list[dict[str, Any]] | dict[str, Any]
    field_errors: list[InvestmentFieldError] = Field(default_factory=list)
    current_revision: int | str | None = None


def applies(path):
    return bool(DOMAIN_PATH.match(path))


def http_response(path, exc):
    if not applies(path):
        return JSONResponse({'detail': exc.detail}, status_code=exc.status_code, headers=exc.headers)
    detail = exc.detail
    # Services can supply an explicit public code/revision when they know them.
    structured = detail if isinstance(detail, dict) else {}
    message = detail if isinstance(detail, str) else structured.get('message', 'The investment request could not be completed')
    body = InvestmentError(code=structured.get('code', CODES.get(exc.status_code, 'request_failed')),
        message=message, retryable=exc.status_code in (429, 503), detail=detail,
        current_revision=structured.get('current_revision'))
    return JSONResponse(body.model_dump(exclude_none=True), status_code=exc.status_code, headers=exc.headers)


async def handle_http(request, exc):
    if not applies(request.url.path):
        return await http_exception_handler(request, exc)
    return http_response(request.url.path, exc)


async def handle_validation(request, exc: RequestValidationError):
    if not applies(request.url.path):
        return await request_validation_exception_handler(request, exc)
    details, fields = [], []
    for error in exc.errors():
        # Never copy input, ctx, request body or a Pydantic documentation URL.
        location = list(error.get('loc', ()))
        message = error.get('msg', 'Invalid value')
        code = error.get('type', 'invalid_value')
        details.append({'loc': location, 'msg': message, 'type': code})
        field = '.'.join(str(part) for part in location[1:] if isinstance(part, (str, int)))
        fields.append(InvestmentFieldError(field=field, message=message, code=code))
    body = InvestmentError(code='invalid_input', message='Check the highlighted request fields',
        retryable=False, detail=details, field_errors=fields)
    return JSONResponse(body.model_dump(exclude_none=True), status_code=422)


ERROR_RESPONSES = {status: {'model': InvestmentError, 'description': description}
                   for status, description in ((400, 'Invalid request'), (401, 'Authentication required'),
                       (403, 'Operation forbidden'), (404, 'Resource unavailable'),
                       (409, 'Revision or idempotency conflict'), (413, 'Payload too large'),
                       (422, 'Invalid fields or incompatible inputs'), (429, 'Rate limited'),
                       (503, 'Temporarily unavailable'))}


def install(app):
    app.add_exception_handler(HTTPException, handle_http)
    app.add_exception_handler(RequestValidationError, handle_validation)
