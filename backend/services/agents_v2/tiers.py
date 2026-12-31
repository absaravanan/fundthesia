"""Trust tiers (HARNESS §3.4), enforced in the policy layer — not in prompts.

| tier     | tools                                                                    |
|----------|--------------------------------------------------------------------------|
| reader   | none (untrusted text in, capped JSON out)                                |
| analyst  | read-only tools (data, kg, insight, compute, web, rules, read ops, bg)   |
| writer   | ``evidence`` + ``compose_citations`` (+ core control); never raw docs     |
| operator | everything, side effects behind HITL or deterministic route rules        |

An agent whose spec sets ``config_drafts: true`` (``pack_builder``) may call the
tools flagged ``draft_only`` (``config_propose``, ``pack_create``, ``block_compile``, ``block_repair``). They only
ever write drafts; publishing stays operator tier + HITL + eval gate. Analysts also have the explicit
background-task operations and ``draft_investment_decision``. That investment operation can create only a new
owner-private, agent-labelled draft; it cannot revise submitted decisions, share, approve or notify.
"""

from __future__ import annotations

from services.agents_v2.tools.base import ToolSpec

TIERS = ("reader", "writer", "analyst", "operator")
RANK = {t: i for i, t in enumerate(TIERS)}
WRITER_TOOLS = {"evidence", "compose_citations", "update_plan", "calc", "insight_get", "rules_explain"}
ANALYST_WRITES = {"bg_spawn", "bg_cancel", "draft_investment_decision", "portfolio_action"}


def allowed(tier: str, spec: ToolSpec, *, drafts: bool = False) -> bool:
    if tier == "reader":
        return False
    if tier == "writer":
        return spec.name in WRITER_TOOLS
    if tier == "analyst":
        if spec.read_only and "analyst" in spec.trust_tiers:
            return True
        return spec.name in ANALYST_WRITES or (drafts and spec.draft_only)
    if tier == "operator":
        return True
    return False


def at_most(tier: str, ceiling: str) -> bool:
    """True if ``tier`` is not more privileged than ``ceiling`` (a spawned agent cannot outrank its spawner)."""
    return RANK.get(tier, 99) <= RANK.get(ceiling, -1)


def visible(tier: str, spec: ToolSpec, loaded: set[str], always: set[str], *, drafts: bool = False) -> bool:
    """Small visible surface: core tier + the agent's always-loaded families; the rest via load_tool."""
    if not allowed(tier, spec, drafts=drafts):
        return False
    return spec.tier == "core" or spec.name in loaded or spec.name in always or spec.family in always
