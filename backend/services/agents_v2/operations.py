"""Operation registry: one definition → ``as_tool()``, ``as_route()``, ``as_mcp()`` (v3 Operations).

All three call ``policy.invoke`` (authz, tier, budget, HITL, audit). The FastAPI router exposes every operation at
``POST /ops/{name}`` with the request model as body; the MCP server (``mcp_out``) lists read-only and allow-listed
operations. Workflow steps call handlers directly as Python functions.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from langchain_core.tools import StructuredTool

from services.agents_v2.policy import Denied, NeedsApproval, decide, invoke
from services.agents_v2.tools.base import TOOLS, ToolContext, ToolError, ToolSpec, load_all
from services.auth import Principal, current_principal
from services.workflow.clock import Clock


def context_for(principal, *, surface="tool", tier="analyst", clock=None):
    """Every external operation surface resolves the selected workspace runtime."""
    from db.base import SessionLocal
    from infra.workspace import workspace_scope
    from services.workspaces.runtime import resolve
    with workspace_scope(principal.workspace_id, principal.user_id), SessionLocal() as db:
        pack = resolve(db).default_pack
    return ToolContext(clock=clock or Clock.live(), principal=principal, pack=pack, surface=surface, tier=tier)


def ops() -> dict[str, ToolSpec]:
    return load_all()


# ---------------------------------------------------------------------------
# as_tool (LangChain)
# ---------------------------------------------------------------------------


def as_tool(spec: ToolSpec, ctx: ToolContext) -> StructuredTool:
    async def _run(**kwargs: Any) -> str:
        try:
            # StructuredTool supplies nested Pydantic instances. Normalize the
            # full typed request before hashing, scope checks and dispatch.
            arguments = spec.request.model_validate(kwargs).model_dump(mode='json', exclude_unset=True)
            out = await invoke(spec.name, arguments, ctx)
        except NeedsApproval as exc:
            return json.dumps({"error": str(exc), "code": exc.code})
        except ToolError as exc:
            return json.dumps({"error": str(exc), "code": exc.code, "retry": exc.retry})
        return json.dumps(out, default=str)[:60_000]

    return StructuredTool.from_function(coroutine=_run, name=spec.name, description=spec.description,
                                        args_schema=spec.request)


def tools_for(ctx: ToolContext, *, names: list[str] | None = None, always: set[str] | None = None) -> list[StructuredTool]:
    """Every tool the tier allows is bound (so load_tool can enable it), but deferred ones refuse until loaded."""
    from services.agents_v2 import tiers

    load_all()
    out = []
    for spec in TOOLS.values():
        if names is not None and spec.name not in names and spec.family not in names and spec.tier != "core":
            continue
        if tiers.allowed(ctx.tier, spec, drafts=ctx.drafts):
            if always and (spec.name in always or spec.family in always):
                ctx.loaded.add(spec.name)
            out.append(as_tool(spec, ctx))
    return out


# ---------------------------------------------------------------------------
# as_route (FastAPI)
# ---------------------------------------------------------------------------


def as_router() -> APIRouter:
    router = APIRouter(prefix="/ops", tags=["operations"])

    @router.get("")
    def catalog(p: Principal = Depends(current_principal)) -> list[dict]:
        return [s.card() for s in ops().values()]

    @router.post("/approval/{name}")
    def approve(name: str, body: dict = Body(default_factory=dict), p: Principal = Depends(current_principal)):
        from services.agents_v2 import approvals
        from services.agents_v2.scope import check

        if name not in ops():
            raise HTTPException(404, "unknown operation")
        ctx = context_for(p, surface="route",
                          tier="operator" if p.at_least("operator") else "analyst")
        decision = decide(ops()[name], ctx, args=body)
        if not decision.allowed or p.read_only:
            raise HTTPException(403, decision.reason or "read-only principal")
        try:
            check(ctx, body)
            ops()[name].request.model_validate(body)
        except Exception as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"approval_token": approvals.issue(name, body, p.user_id), "expires_in_seconds": 600}

    @router.post("/{name}")
    async def call(name: str, body: dict = Body(default_factory=dict), approved: bool = False, approval_token: str | None = None,
                   as_of: str | None = None,
                   p: Principal = Depends(current_principal)) -> dict:
        if name not in ops():
            raise HTTPException(404, f"unknown operation {name}")
        from api.common import parse_as_of
        clock = Clock.replay(parse_as_of(as_of)) if as_of and 'investment_research' in ops()[name].tags else None
        ctx = context_for(p, surface="route", tier="operator" if p.at_least("operator")
                          else "analyst", clock=clock)
        try:
            from services.agents_v2 import approvals

            authorized = bool(approval_token and approvals.consume(approval_token, name, body, p.user_id))
            if approval_token and not authorized:
                raise Denied("approval expired, consumed, or bound to a different request/resource")
            # A query-string boolean is not a bound approval.
            return await invoke(name, body, ctx, approved=authorized)
        except Denied as exc:
            raise HTTPException(403, str(exc))
        except NeedsApproval as exc:
            raise HTTPException(409, {"needs_approval": True, **exc.payload})
        except ToolError as exc:
            raise HTTPException(422, {"error": str(exc), "code": exc.code, "retry": exc.retry})

    return router


# ---------------------------------------------------------------------------
# as_mcp (MCP out)
# ---------------------------------------------------------------------------


def as_mcp(principal: Principal, *, name: str = "fundthesia"):
    """An MCP server exposing read-only (or allow-listed) operations for BIT's own agents."""
    from mcp.server.fastmcp import FastMCP

    server = FastMCP(name)
    for spec in ops().values():
        if not (spec.mcp if spec.mcp is not None else spec.read_only):
            continue

        def make(s: ToolSpec):
            async def handler(arguments: dict) -> str:
                ctx = context_for(principal, surface="mcp", tier="analyst")
                try:
                    out = await invoke(s.name, arguments or {}, ctx)
                except ToolError as exc:
                    return json.dumps({"error": str(exc), "code": exc.code})
                return json.dumps(out, default=str)[:60_000]

            return handler

        server.add_tool(make(spec), name=spec.name, description=spec.description)
    return server


async def call_as(surface: str, name: str, args: dict[str, Any], principal: Principal, *, tier: str = "analyst",
                  approved: bool = False, approval_token: str | None = None) -> dict[str, Any]:
    """Programmatic entry used by tests and the MCP envelope: same policy path as the other surfaces."""
    ctx = context_for(principal, surface=surface, tier=tier)
    return await invoke(name, args, ctx, approved=approved, approval_token=approval_token)
