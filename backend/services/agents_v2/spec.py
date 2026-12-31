"""AgentSpec registry: agents are ``agent`` config objects (markdown front-matter + system prompt), per pack, with a
``_global`` fallback. Loading validates the hard limits (readers tool-less, judges cross-family)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from db.base import SessionLocal
from services.config.store import ConfigError, ConfigNotFound, ConfigView


@dataclass
class AgentSpec:
    id: str
    trust_tier: str
    system: str
    model_role: str = "orchestrator"
    prompt: str | None = None
    response_format: str | None = None
    tools: list[str] = field(default_factory=list)  # always-loaded tools or families
    max_tool_rounds: int = 8
    budget_usd: float = 0.25
    interrupt_on: dict[str, Any] = field(default_factory=dict)
    skills: list[str] = field(default_factory=list)
    llm: dict[str, Any] = field(default_factory=dict)
    subagents: list[str] = field(default_factory=list)
    rubric: str | None = None
    memory: list[str] = field(default_factory=list)  # lessons | preferences (writers get lessons by default)
    mcp: list[str] = field(default_factory=list)  # MCP server categories this agent may use (progressive discovery)
    config_drafts: bool = False  # may write config drafts (pack_builder); publishing stays operator + HITL
    planning: str | None = None  # off | optional | required; None = tier default (planning.default_mode)
    hooks: list[str] | None = None  # None = defaults for the planning mode (hooks.defaults)
    plan_nudge_limit: int = 2  # stop-hook continues per turn
    goal_turn_limit: int = 6  # max goal continuation turns this agent may run
    version: int = 0
    pack: str = "_global"

    @property
    def prompt_ref(self) -> str:
        return f"agent:{self.id}@{self.version}"

    @property
    def planning_mode(self) -> str:
        from services.agents_v2 import planning
        return self.planning or planning.default_mode(self.trust_tier, self.max_tool_rounds)

    @property
    def hook_names(self) -> list[str]:
        from services.agents_v2 import hooks
        if self.hooks is not None:
            return list(self.hooks)
        return hooks.defaults(self.planning_mode, has_goal_tools=self.trust_tier in ("analyst", "operator"))


def from_body(body: dict[str, Any], *, version: int = 0, pack: str = "_global") -> AgentSpec:
    f = body["front"]
    spec = AgentSpec(id=f["id"], trust_tier=f["trust_tier"], system=body.get("text", ""),
                     model_role=f.get("model_role", "orchestrator"), prompt=f.get("prompt"),
                     response_format=f.get("response_format"), tools=list(f.get("tools") or []),
                     max_tool_rounds=int(f.get("max_tool_rounds", 8)), budget_usd=float(f.get("budget_usd", 0.25)),
                     interrupt_on=dict(f.get("interrupt_on") or {}), skills=list(f.get("skills") or []),
                     llm=dict(f.get("llm") or {}), subagents=list(f.get("subagents") or []), rubric=f.get("rubric"),
                     memory=list(f.get("memory") or []), mcp=list(f.get("mcp") or []),
                     config_drafts=bool(f.get("config_drafts", False)), planning=f.get("planning"),
                     hooks=list(f["hooks"]) if f.get("hooks") is not None else None,
                     plan_nudge_limit=int(f.get("plan_nudge_limit", 2)), goal_turn_limit=int(f.get("goal_turn_limit", 6)),
                     version=version, pack=pack)
    if spec.planning not in (None, "off", "optional", "required"):
        raise ConfigError(f"agent {spec.id}: planning must be off, optional or required")
    if spec.trust_tier == "reader" and spec.planning not in (None, "off"):
        raise ConfigError(f"agent {spec.id}: readers stay tool-less, so planning is off")
    if spec.hooks is not None:
        from services.agents_v2 import hooks as hooks_mod
        try:
            hooks_mod.validate(spec.hooks)
        except ValueError as exc:
            raise ConfigError(f"agent {spec.id}: {exc}")
    if not 0 <= spec.plan_nudge_limit <= 5:
        raise ConfigError(f"agent {spec.id}: plan_nudge_limit must be 0-5")
    if spec.trust_tier == "reader" and (spec.tools or spec.max_tool_rounds or spec.mcp):
        raise ConfigError(f"agent {spec.id}: readers stay tool-less")
    if spec.config_drafts and spec.trust_tier not in ("analyst", "operator"):
        raise ConfigError(f"agent {spec.id}: config_drafts is for analyst or operator agents")
    return spec


def load(agent_id: str, pack: str | None = None) -> AgentSpec:
    with SessionLocal() as db:
        from services.workspaces.runtime import resolve
        pack = pack or resolve(db).default_pack
        view = ConfigView(db=db, pack=pack)
        try:
            row = view.get("agent", agent_id)
        except ConfigNotFound:
            raise KeyError(f"unknown agent {agent_id}")
        return from_body(row.body, version=row.version, pack=row.pack)


def roster(pack: str | None = None) -> list[AgentSpec]:
    with SessionLocal() as db:
        from services.workspaces.runtime import resolve
        pack = pack or resolve(db).default_pack
        view = ConfigView(db=db, pack=pack)
        rows = {r.key: r for r in view.list("agent")}
        g = ConfigView(db=db, pack="_global")
        for r in g.list("agent"):
            rows.setdefault(r.key, r)
    return [from_body(r.body, version=r.version, pack=r.pack) for r in rows.values()]
