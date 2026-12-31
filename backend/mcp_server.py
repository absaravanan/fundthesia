"""Fundthesia MCP server (MCP out, ARCHITECTURE §4.10): read-only operations for outside agents (Aion, a PM's Claude
Code), served over streamable HTTP through the same policy layer as the UI and the agents.

    python mcp_server.py            # MCP_HOST / MCP_PORT (default 0.0.0.0:8765), endpoint /mcp

Hardening (RC44):

* **auth** — every request carries ``Authorization: Bearer <api token>``; the token's user is the principal, so an
  MCP client can do no more than that user (reviewer tokens stay read-only);
* **envelope** — every tool returns ``{ok, data, coverage_gaps, as_of, evidence_ids}`` (errors: ``ok=false`` and
  ``error``/``code``);
* **cap_rows** — list results are capped (``MCP_CAP_ROWS``, default 50; a call may pass ``cap_rows`` ≤
  ``MCP_MAX_ROWS``), and the cut is reported as a coverage gap;
* **deny-prefix** — internal and admin operations (config, packs, background tasks, workflows, schedules,
  connectors, actions, control tools) are never listed or callable, whatever their read-only flag;
* **host guard** — the ``Host`` header must be in ``MCP_ALLOWED_HOSTS`` and a browser ``Origin`` in
  ``MCP_ALLOWED_ORIGINS`` (DNS-rebinding protection); everything else gets 421 / 403;
* **read-only** — only read-only (or explicitly allow-listed) operations, each declared with ``readOnlyHint``.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from typing import Any

from services.agents_v2.operations import context_for
from services.agents_v2.policy import invoke
from services.agents_v2.tools.base import ToolError, ToolSpec, load_all
from services.auth import Principal
from services.workflow.clock import Clock

DENY_PREFIXES = ("action_", "config_", "pack_", "bg_", "workflow_", "schedule_", "connector_", "block_", "mcp_",
                 "load_", "list_tools", "update_plan", "task", "ask_user", "compose_citations")
EV = re.compile(r"ev-(?:[0-9a-f]{64}|[0-9a-f]{8})(?![0-9a-f])")


def cap_rows_default() -> int:
    return int(os.getenv("MCP_CAP_ROWS", "50"))


def max_rows() -> int:
    return int(os.getenv("MCP_MAX_ROWS", "200"))


def allowed_hosts() -> set[str]:
    return {h.strip().lower() for h in os.getenv("MCP_ALLOWED_HOSTS", "localhost,127.0.0.1,mcp").split(",")
            if h.strip()}


def allowed_origins() -> set[str]:
    return {o.strip().rstrip("/") for o in os.getenv("MCP_ALLOWED_ORIGINS", "").split(",") if o.strip()}


def denied(name: str) -> bool:
    return any(name == p or name.startswith(p) for p in DENY_PREFIXES)


def exposed() -> list[ToolSpec]:
    return [s for s in load_all().values()
            if (s.mcp if s.mcp is not None else s.read_only) and not denied(s.name)]


def _cap(value: Any, n: int, gaps: list[dict[str, Any]], where: str = "data") -> Any:
    if isinstance(value, list):
        if len(value) > n:
            gaps.append({"source": where, "reason": f"truncated to {n} of {len(value)} rows (cap_rows)"})
        return [_cap(v, n, gaps, f"{where}[{i}]") for i, v in enumerate(value[:n])]
    if isinstance(value, dict):
        return {k: _cap(v, n, gaps, f"{where}.{k}") for k, v in value.items()}
    return value


def envelope(out: dict[str, Any], *, as_of: str, cap_rows: int) -> dict[str, Any]:
    gaps: list[dict[str, Any]] = []
    data = out.get("data")
    if isinstance(data, dict) and isinstance(data.get("coverage_gaps"), list):
        gaps.extend(data["coverage_gaps"])
    data = _cap(data, cap_rows, gaps)
    ev = [out["ev_id"]] if out.get("ev_id") else []
    ev += [e for e in dict.fromkeys(EV.findall(json.dumps(data, default=str))) if e not in ev]
    if out.get("offloaded"):
        gaps.append({"source": "data", "reason": "result too large; narrow the request"})
    return {"ok": True, "data": data, "coverage_gaps": gaps, "as_of": as_of, "evidence_ids": ev[:100]}


async def call(name: str, arguments: dict[str, Any] | None, principal: Principal) -> dict[str, Any]:
    """The MCP call path: deny-prefix → policy layer (surface ``mcp``, audit row) → envelope."""
    clock = Clock.live()
    as_of = clock.as_of.isoformat()
    args = dict(arguments or {})
    raw_cap = args.pop("cap_rows", cap_rows_default())
    if isinstance(raw_cap, bool) or not isinstance(raw_cap, int) or raw_cap < 1:
        return {"ok": False, "error": "cap_rows must be a positive integer", "code": "invalid_args",
                "data": None, "coverage_gaps": [], "as_of": as_of, "evidence_ids": []}
    cap = min(raw_cap, max_rows())
    if denied(name) or name not in {s.name for s in exposed()}:
        return {"ok": False, "error": f"{name} is not exposed over MCP", "code": "denied", "data": None,
                "coverage_gaps": [], "as_of": as_of, "evidence_ids": []}
    ctx = context_for(principal, clock=clock, surface="mcp", tier="analyst")
    try:
        out = await invoke(name, args, ctx)
    except ToolError as exc:
        return {"ok": False, "error": str(exc), "code": exc.code, "retry": exc.retry, "data": None,
                "coverage_gaps": [], "as_of": as_of, "evidence_ids": []}
    return envelope(out, as_of=as_of, cap_rows=cap)


def principal_for_header(authorization: str | None, workspace_id: str | None = None) -> Principal | None:
    from fastapi import HTTPException

    from db.base import SessionLocal
    from db.workspace_models import Workspace
    from services.auth import principal_for_token, workspace_principal

    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    with SessionLocal() as db:
        identity = principal_for_token(db, authorization[7:].strip())
        if identity is None:
            return None
        try:
            p = workspace_principal(db, identity, workspace_id or identity.workspace_id)
        except HTTPException:
            return None
        workspace = db.get(Workspace, p.workspace_id)
        return p if workspace.runtime_ready else None


def build_server():
    """Low-level MCP server: tool list from the operation registry (request models as input schemas)."""
    import mcp.types as types
    from mcp.server.lowlevel import Server

    server = Server("fundthesia")

    @server.list_tools()
    async def _list() -> list[types.Tool]:
        out = []
        for s in exposed():
            schema = s.request.model_json_schema()
            schema.setdefault("properties", {})["cap_rows"] = {"type": "integer", "minimum": 1,
                                                               "maximum": max_rows()}
            out.append(types.Tool(name=s.name, description=s.description, inputSchema=schema,
                                  annotations=types.ToolAnnotations(title=s.display_name or s.name,
                                                                    readOnlyHint=s.read_only,
                                                                    destructiveHint=not s.read_only,
                                                                    openWorldHint=s.family == "web")))
        return out

    @server.call_tool(validate_input=False)
    async def _call(name: str, arguments: dict[str, Any]) -> list[types.TextContent]:
        req = server.request_context.request
        principal = principal_for_header(req.headers.get("authorization") if req is not None else None,
                                         req.headers.get("x-workspace-id") if req is not None else None)
        if principal is None:
            res = {"ok": False, "error": "missing or invalid bearer token", "code": "unauthorised", "data": None,
                   "coverage_gaps": [], "as_of": Clock.live().as_of.isoformat(), "evidence_ids": []}
        else:
            res = await call(name, arguments, principal)
        return [types.TextContent(type="text", text=json.dumps(res, default=str)[:200_000])]

    return server


class GuardMiddleware:
    """Host / origin guard and bearer-token check in front of the MCP transport (pure ASGI)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        host = headers.get("host", "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in allowed_hosts():
            return await _reply(send, 421, {"error": f"host {host!r} not allowed"})
        origin = headers.get("origin")
        if origin and origin.rstrip("/") not in allowed_origins():
            return await _reply(send, 403, {"error": "origin not allowed"})
        if scope.get("path", "").rstrip("/") == "/health":
            return await _reply(send, 200, {"ok": True})
        principal = principal_for_header(headers.get("authorization"), headers.get("x-workspace-id"))
        if principal is None:
            return await _reply(send, 401, {"error": "missing or invalid bearer token"})
        from infra.workspace import WorkspaceAuthority, workspace_scope
        with workspace_scope(principal.workspace_id, principal.user_id, authority=WorkspaceAuthority.for_principal(principal)):
            return await self.app(scope, receive, send)


async def _reply(send, status: int, body: dict[str, Any]) -> None:
    raw = json.dumps(body).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode())]})
    await send({"type": "http.response.body", "body": raw})


def build_app():
    """Starlette app: ``/mcp`` streamable HTTP (stateless, JSON responses) behind :class:`GuardMiddleware`."""
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.applications import Starlette
    from starlette.routing import Mount

    security = TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                         allowed_hosts=[f"{h}:*" for h in allowed_hosts()] + sorted(allowed_hosts()),
                                         allowed_origins=sorted(allowed_origins()))
    manager = StreamableHTTPSessionManager(app=build_server(), stateless=True, json_response=True,
                                           security_settings=security)

    async def handle(scope, receive, send):
        await manager.handle_request(scope, receive, send)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with manager.run():
            yield

    app = Starlette(routes=[Mount("/mcp", app=handle)], lifespan=lifespan)
    return GuardMiddleware(app)


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run(build_app(), host=os.getenv("MCP_HOST", "0.0.0.0"), port=int(os.getenv("MCP_PORT", "8765")))
