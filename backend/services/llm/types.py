"""Result types shared by the gateway, steps and agents."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Abstain:
    """A step or block declined to produce output. Never an exception: callers record it and move on."""

    reason: str  # schema | truncated | budget_skip | budget_hold | cache_miss | provider_error | empty_evidence | ...
    detail: str = ""
    degraded: bool = False

    def __bool__(self) -> bool:  # `if result:` is False for abstentions
        return False


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0  # includes reasoning_tokens; cached_tokens is a subset of input_tokens
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float | None = None  # provider-reported cost, if any

    observed: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "cached_tokens": self.cached_tokens, "reasoning_tokens": self.reasoning_tokens,
                "cost_usd": self.cost_usd, "observed": self.observed}


@dataclass
class LLMResult:
    content: str
    parsed: Any = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    cost_usd: float = 0.0
    cache_hit: bool = False
    call_id: str = ""
    model: str = ""
    outcome: str = "ok"

    def __bool__(self) -> bool:
        return True


def is_abstain(x: Any) -> bool:
    return isinstance(x, Abstain)
