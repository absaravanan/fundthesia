"""The tool contract (TOOLS §1, Trading-R1 shape) and the registry.

    @tool("kg_exposure_path", family="kg", request=ExposureReq, evidence=True, as_of_aware=True,
          description="Exposure paths from a lab or person to listed tickers ... Not for prices.")
    def kg_exposure_path(ctx: ToolContext, req: ExposureReq) -> ToolResult: ...

Handlers are plain functions; workflow steps call them directly. Agents, API routes and MCP reach them
only through the dispatcher and the policy layer (``operations.py``).
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from services.workflow.clock import Clock

Family = Literal["core", "data", "kg", "insight", "compute", "web", "rules", "action", "connector", "workflow",
                 "schedule", "bg", "config"]
TRUST_ALL = frozenset({"analyst", "writer", "operator"})
TRUST_OPERATOR = frozenset({"operator"})


class Req(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provenance(BaseModel):
    source: str
    subject: str | None = None
    view: str | None = None
    as_of: str
    available_at: str | None = None
    method: str | None = None


class ToolError(Exception):
    def __init__(self, message: str, code: str | None = None, retry: str | None = None):
        super().__init__(message)
        self.code = code
        self.retry = retry  # later | never | change_request


@dataclass
class ToolResult:
    data: Any
    provenance: Provenance
    inputs: list[str] = field(default_factory=list)  # ev-ids this result was computed from
    source_item_id: str | None = None
    summary: Any = None  # optional compact view when the complete result is retained as evidence


@dataclass
class ToolContext:
    clock: Clock
    principal: Any  # services.auth.Principal
    run_id: str | None = None
    thread_id: str | None = None
    agent_id: str | None = None
    tier: str = "analyst"
    pack: str = "frontier"
    loaded: set[str] = field(default_factory=set)  # deferred tools loaded this run
    calls: dict[str, list[str]] = field(default_factory=dict)  # loop guard
    plan: list[dict] = field(default_factory=list)  # current step plan (restored from graph state by PlanningMiddleware)
    evidence_seen: set[str] = field(default_factory=set)  # ev- ids retained this run (shared with AgentRun.ev_ids)
    surface: str = "tool"  # tool | route | mcp | bg
    depth: int = 0
    drafts: bool = False  # AgentSpec ``config_drafts``: draft-only config writes allowed for an analyst
    mcp_categories: frozenset[str] = frozenset()  # MCP server categories bound to this agent by its spec

    @property
    def as_of(self) -> datetime:
        return self.clock.as_of

    def prov(self, source: str, *, subject: str | None = None, view: str | None = None,
             available_at: datetime | str | None = None, method: str | None = None) -> Provenance:
        av = available_at.isoformat() if isinstance(available_at, datetime) else available_at
        return Provenance(source=source, subject=subject, view=view, as_of=self.as_of.isoformat(), available_at=av,
                          method=method)


@dataclass
class ToolSpec:
    name: str
    family: str
    description: str
    request: type[Req]
    handler: Callable[[ToolContext, Any], ToolResult | Any]
    display_name: str = ""
    tier: Literal["core", "deferred"] = "deferred"
    read_only: bool = True
    async_: bool = False
    evidence: bool = False
    as_of_aware: bool = False
    trust_tiers: frozenset[str] = TRUST_ALL
    provider: str = "fundthesia"
    cost: Literal["free", "metered", "paid"] = "free"
    cache_ttl: str | None = None
    concurrency_safe: bool = True
    max_calls: int | None = None
    mcp: bool | None = None  # None: expose on MCP iff read_only
    hitl: bool | None = None  # None: interrupt iff not read_only
    draft_only: bool = False  # writes only config drafts (never live config): open to analysts with ``drafts``
    tags: tuple[str, ...] = ()
    capability: str | None = None
    private_evidence_output: bool = False
    offload_large_results: bool = True

    @property
    def is_async_handler(self) -> bool:
        return inspect.iscoroutinefunction(self.handler)

    def card(self) -> dict[str, Any]:
        return {"name": self.name, "display_name": self.display_name or self.name.replace("_", "."),
                "family": self.family, "tier": self.tier, "description": self.description,
                "read_only": self.read_only, "evidence": self.evidence, "as_of_aware": self.as_of_aware,
                "trust_tiers": sorted(self.trust_tiers), "provider": self.provider, "cost": self.cost,
                "schema": self.request.model_json_schema(), "capability": self.capability}


TOOLS: dict[str, ToolSpec] = {}


def tool(name: str, *, family: str, request: type[Req], description: str, **kw: Any):
    if len(description) < 30:
        raise ValueError(f"tool {name}: description must say when (not) to use it (>= 30 chars)")

    def deco(fn):
        TOOLS[name] = ToolSpec(name=name, family=family, description=description, request=request, handler=fn, **kw)
        return fn

    return deco


TOOL_MODULES = ["core", "market", "filings", "labs", "news", "kg", "insight", "compute", "web", "rules", "action",
                "platform", "bg", "config", "mcp", "investments", "portfolio_chat", "user_input", "research", "issuer"]
_loaded = False


def load_all() -> dict[str, ToolSpec]:
    global _loaded
    if not _loaded:
        import importlib

        for m in TOOL_MODULES:
            importlib.import_module(f"services.agents_v2.tools.{m}")
        _loaded = True
    return TOOLS


def get(name: str) -> ToolSpec:
    load_all()
    if name not in TOOLS:
        raise ToolError(f"unknown tool {name}", code="unknown_tool", retry="never")
    return TOOLS[name]
