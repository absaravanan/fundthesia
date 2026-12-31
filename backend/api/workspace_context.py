"""Bind authenticated HTTP requests to an immutable storage/retrieval context."""
import re

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from api.investment_errors import http_response
from infra.workspace import WorkspaceAuthority, workspace_scope


def _directory_route(path):
    # Directory/setup/restore endpoints remain usable before runtime activation
    # and after archival. Match their registered routes rather than domain prefixes.
    from api import workspace_catalog, workspaces

    return any(route.path_regex.fullmatch(path.removeprefix("/api").rstrip("/"))
               for router in (workspaces.router, workspace_catalog.router) for route in router.routes)


def _request_authority(identity, selected, path, method):
    from db.base import SessionLocal
    from services.auth import workspace_principal
    from services.workspaces.capabilities import archived_read

    with SessionLocal() as db:
        return WorkspaceAuthority.for_principal(workspace_principal(db, identity, selected, active=not archived_read(path, method)))


class WorkspaceContextMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        # Authentication and signed ingestion hooks have their own identities.
        if scope["type"] != "http" or not path.startswith("/api/") or path.startswith(("/api/auth/", "/api/system/push/")) or re.match(r"^/api/workspaces/[^/]+/system/push/", path) or scope.get("method") == "OPTIONS":
            return await self.app(scope, receive, send)
        request = Request(scope, receive)
        from services.auth import current_identity
        try:
            identity = await run_in_threadpool(current_identity, request=request,
                       authorization=request.headers.get("authorization"), x_token=request.headers.get("x-token"))
            match = re.match(r"^/api/workspaces/([^/]+)(?:/|$)", path)
            route_workspace = match.group(1) if match else None
            header = request.headers.get("x-workspace-id")
            if route_workspace and header and route_workspace != header:
                raise HTTPException(400, "workspace context mismatch")
        except HTTPException as exc:
            return await http_response(path, exc)(scope, receive, send)
        selected = route_workspace or header or identity.workspace_id or "_unassigned"
        with workspace_scope(selected, identity.user_id):
            # Establish in the ASGI context: ContextVar writes in a synchronous
            # dependency do not propagate back from FastAPI's threadpool.
            try:
                authority = None if _directory_route(path) else await run_in_threadpool(_request_authority, identity, selected, path, scope.get("method"))
            except HTTPException as exc:
                return await http_response(path, exc)(scope, receive, send)
            with workspace_scope(selected, identity.user_id, authority=authority):
                await self.app(scope, receive, send)
