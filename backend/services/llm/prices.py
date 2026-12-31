"""Price table fallback ($ per million tokens) when the provider reports no cost.

Provider-reported cost (OpenRouter ``usage.cost``) always wins; cached input
tokens are billed at the cached rate.
"""

from __future__ import annotations

import fnmatch

from services.llm.types import Usage

# pattern: (input, cached_input, output)
PRICES: list[tuple[str, tuple[float, float, float]]] = [
    # Conservative maximum listed provider rates, verified 2026-11-17 at
    # https://openrouter.ai/deepseek/deepseek-v4.1-flash-1017 . Actual receipts win.
    ("deepseek/deepseek-v4.1-flash-1017", (0.60, 0.03, 2.40)),
    ("anthropic/claude-haiku-*", (1.0, 0.1, 5.0)),
    ("anthropic/claude-sonnet-*", (3.0, 0.3, 15.0)),
    ("anthropic/claude-opus-*", (5.0, 0.5, 25.0)),
    ("openai/gpt-5-mini*", (0.25, 0.025, 2.0)),
    ("openai/gpt-5-nano*", (0.05, 0.005, 0.4)),
    ("openai/gpt-5*", (1.25, 0.125, 10.0)),
    ("google/gemini-*-flash*", (0.3, 0.03, 2.5)),
    ("google/gemini-*", (1.25, 0.31, 10.0)),
    ("deepseek/*", (0.28, 0.028, 0.42)),
    ("qwen/*", (0.2, 0.02, 0.6)),
    ("local/*", (0.0, 0.0, 0.0)),
    ("fake-*/*", (1.0, 0.1, 2.0)),
    ("fake/*", (1.0, 0.1, 2.0)),  # non-zero so budget tests are meaningful
]
DEFAULT = (3.0, 0.3, 15.0)


def rates(model: str) -> tuple[float, float, float]:
    for pattern, r in PRICES:
        if fnmatch.fnmatch(model, pattern):
            return r
    return DEFAULT


def cost(model: str, usage: Usage, *, batch: bool = False) -> tuple[float, str]:
    if usage.cost_usd is not None:
        return float(usage.cost_usd), "provider"
    if not usage.observed:
        return 0.0, "unknown"
    inp, cached, out = rates(model)
    uncached = max(usage.input_tokens - usage.cached_tokens, 0)
    c = (uncached * inp + usage.cached_tokens * cached + usage.output_tokens * out) / 1e6
    if batch:
        c *= 0.5
    return round(c, 8), "price_table"


def estimate(model: str, input_tokens: int, max_output_tokens: int) -> float:
    inp, _, out = rates(model)
    return (input_tokens * inp + max_output_tokens * out) / 1e6


def known(model: str) -> bool:
    return any(fnmatch.fnmatch(model, pattern) for pattern, _ in PRICES)


def snapshot(model: str, *, batch: bool = False) -> dict:
    """Freeze the fallback rates used at observation time, per million tokens."""
    inp, cached, out = rates(model)
    return {"input": inp, "cached_input": cached, "output": out,
            "batch_multiplier": 0.5 if batch else 1.0, "currency": "USD", "version": "inclusive-output-v1"}
