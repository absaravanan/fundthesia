"""Model settings resolution (v3 "Model settings per block and per agent").

Most specific wins: global profile → pack override → block/agent ``llm`` section →
per-run override. The result is clipped by the admin policy (``config/policy.yaml``):
model allow-list per tier, hard caps on output tokens, reasoning tokens and cost per
call; readers stay tool-less; judges must come from another family than the writer.
"""

from __future__ import annotations

import fnmatch
import os
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

POLICY_FILE = Path(__file__).resolve().parents[2] / "config" / "policy.yaml"

DEFAULT_PROFILES: dict[str, dict[str, Any]] = {
    # Fallbacks when no model_profile config exists (fresh DB, unit tests).
    "triage": {"model": "deepseek/deepseek-v4.1-flash-1017", "max_output_tokens": 1500, "temperature": 0},
    "extract": {"model": "deepseek/deepseek-v4.1-flash-1017", "max_output_tokens": 3000, "temperature": 0},
    "writer": {"model": "deepseek/deepseek-v4.1-flash-1017", "max_output_tokens": 4000, "temperature": 0.2},
    "orchestrator": {"model": "deepseek/deepseek-v4.1-flash-1017", "max_output_tokens": 4000, "max_tool_rounds": 12},
    "judge_a": {"model": "deepseek/deepseek-v4.1-flash-1017", "max_output_tokens": 1500, "temperature": 0},
    "judge_b": {"model": "deepseek/deepseek-v4.1-flash-1017", "max_output_tokens": 1500, "temperature": 0},
    "embed": {"model": "local/bge-small-en-v1.5"},
}


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class Reasoning:
    effort: str = "none"
    max_tokens: int | None = None


@dataclass(frozen=True)
class ModelSettings:
    profile: str
    model: str
    fallback_models: tuple[str, ...] = ()
    reasoning: Reasoning = field(default_factory=Reasoning)
    max_output_tokens: int = 2000
    max_context_tokens: int = 120_000
    temperature: float = 0.0
    timeout_s: float = 90.0
    batch: bool = False
    max_tool_rounds: int = 0
    provider: str = "openrouter"

    @property
    def family(self) -> str:
        return model_family(self.model)

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["fallback_models"] = list(self.fallback_models)
        return d


def model_family(model: str) -> str:
    prefix = model.split("/", 1)[0].lower() if "/" in model else model.lower()
    aliases = {"meta-llama": "meta", "mistralai": "mistral", "x-ai": "xai", "moonshotai": "moonshot"}
    return aliases.get(prefix, prefix)


@lru_cache(maxsize=1)
def load_policy(path: str | None = None) -> dict[str, Any]:
    p = Path(path) if path else POLICY_FILE
    if not p.exists():
        return {"allow": {"*": ["*"]}, "caps": {}}
    return yaml.safe_load(p.read_text()) or {}


def _merge(base: dict[str, Any], over: dict[str, Any] | None) -> dict[str, Any]:
    if not over:
        return base
    out = dict(base)
    for k, v in over.items():
        if v is None or k == "profile":
            continue
        if k == "reasoning" and isinstance(v, dict):
            out["reasoning"] = {**(out.get("reasoning") or {}), **v}
        else:
            out[k] = v
    return out


def _env_override(profile: str, d: dict[str, Any]) -> dict[str, Any]:
    model = os.getenv(f"LLM_MODEL_{profile.upper()}")
    return {**d, "model": model} if model else d


def resolve(
    profile: str,
    *,
    profile_body: dict[str, Any] | None = None,
    pack_override: dict[str, Any] | None = None,
    block_llm: dict[str, Any] | None = None,
    run_override: dict[str, Any] | None = None,
    tier: str = "reader",
    policy: dict[str, Any] | None = None,
) -> ModelSettings:
    """Resolve and clip. ``block_llm.profile`` (if any) replaces ``profile`` before the merge."""
    if block_llm and block_llm.get("profile"):
        profile = block_llm["profile"]
        profile_body = None
    base = dict(profile_body or DEFAULT_PROFILES.get(profile) or {})
    if not base.get("model"):
        raise PolicyError(f"model profile {profile!r} has no model")
    d = _env_override(profile, base)
    d = _merge(d, pack_override)
    d = _merge(d, block_llm)
    d = _merge(d, run_override)
    settings = ModelSettings(
        profile=profile,
        model=d["model"],
        fallback_models=tuple(d.get("fallback_models") or ()),
        reasoning=Reasoning(**(d.get("reasoning") or {})),
        max_output_tokens=int(d.get("max_output_tokens", 2000)),
        max_context_tokens=int(d.get("max_context_tokens", 120_000)),
        temperature=float(d.get("temperature", 0.0)),
        timeout_s=float(d.get("timeout_s", 90)),
        batch=bool(d.get("batch", False)),
        max_tool_rounds=int(d.get("max_tool_rounds", 0)),
        provider=d.get("provider", "openrouter"),
    )
    return clip(settings, tier=tier, policy=policy if policy is not None else load_policy())


def _allowed(model: str, tier: str, policy: dict[str, Any]) -> bool:
    allow = policy.get("allow") or {"*": ["*"]}
    patterns = list(allow.get(tier, [])) + list(allow.get("*", []))
    return any(fnmatch.fnmatch(model, p) for p in patterns)


def clip(s: ModelSettings, *, tier: str, policy: dict[str, Any]) -> ModelSettings:
    if not _allowed(s.model, tier, policy):
        raise PolicyError(f"model {s.model} is not allowed for tier {tier}")
    fallbacks = tuple(m for m in s.fallback_models if _allowed(m, tier, policy))
    caps = policy.get("caps") or {}
    max_out = min(s.max_output_tokens, int(caps.get("max_output_tokens", s.max_output_tokens)))
    reasoning = s.reasoning
    if reasoning.max_tokens and caps.get("max_reasoning_tokens"):
        reasoning = replace(reasoning, max_tokens=min(reasoning.max_tokens, int(caps["max_reasoning_tokens"])))
    rounds = 0 if tier == "reader" else min(s.max_tool_rounds, int(caps.get("max_tool_rounds", 50)))
    return replace(s, fallback_models=fallbacks, max_output_tokens=max_out, reasoning=reasoning,
                   max_tool_rounds=rounds)


def max_cost_per_call(policy: dict[str, Any] | None = None) -> float | None:
    caps = (policy if policy is not None else load_policy()).get("caps") or {}
    v = caps.get("max_cost_per_call_usd")
    return float(v) if v is not None else None


def judge_family_must_differ(policy: dict[str, Any] | None = None) -> bool:
    """Admin policy ``judge.require_distinct_family`` (default true). Off lets a cost-first deployment judge with the
    writer's own model family; the judge still runs as a separate, typed call."""
    judge = (policy if policy is not None else load_policy()).get("judge") or {}
    return bool(judge.get("require_distinct_family", True))


def same_family_forbidden(a: str, b: str) -> bool:
    return judge_family_must_differ() and model_family(a) == model_family(b)


def check_judge_family(judge: ModelSettings, writer: ModelSettings) -> None:
    if judge_family_must_differ() and judge.family == writer.family:
        raise PolicyError(
            f"judge {judge.model} ({judge.family}) must come from a different model family than writer "
            f"{writer.model}"
        )
