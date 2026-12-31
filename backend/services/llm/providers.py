"""Provider adapters. Config stays provider-neutral; translation happens here.

* ``OpenRouterProvider``: OpenAI-compatible chat completions (interactive, cross-family).
* ``FakeProvider``: scripted responses for tests and the offline demo (model ``fake/*``).
* Anthropic Message Batches live in ``batches.py`` (backfills).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from services.llm.roles import ModelSettings
from services.llm.types import Usage


class ProviderError(RuntimeError):
    """Transient or provider-side failure; the gateway tries fallback models."""


class ProviderInFlightBudgetExhausted(ProviderError):
    """Definitive pre-generation refusal; retry only through controlled recovery."""


class ProviderAccountBlocked(ProviderError):
    """Definitive pre-generation account rejection; requires operator recovery."""


@dataclass
class ProviderRequest:
    settings: ModelSettings
    model: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] | None = None
    json_mode: bool = False


@dataclass
class ProviderResponse:
    content: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = "stop"
    usage: Usage = field(default_factory=Usage)
    latency_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


def apply_cache_control(messages: list[dict[str, Any]], model: str) -> list[dict[str, Any]]:
    """Anthropic prompt caching behind OpenRouter: mark the system prompt (and the last
    long user block) ephemeral. Other families cache automatically or not at all."""
    if not model.startswith("anthropic/"):
        return messages
    out = []
    for i, m in enumerate(messages):
        content = m.get("content")
        cacheable = m["role"] == "system" or (i == len(messages) - 1 and isinstance(content, str) and len(content) > 4000)
        if cacheable and isinstance(content, str) and content:
            m = {**m, "content": [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]}
        out.append(m)
    return out


REASONING_BY_DEFAULT = ("deepseek/deepseek-v4", "google/gemini-3")
# These endpoints refuse effort "none" (HTTP 400 "Reasoning is mandatory"); the smallest effort is used instead.
REASONING_MANDATORY = ("anthropic/claude-sonnet-5", "anthropic/claude-opus-5")


class OpenRouterProvider:
    name = "openrouter"

    def __init__(self, api_key: str, base_url: str, transport: httpx.AsyncBaseTransport | None = None):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.transport = transport
        self.account_blocked_reason: str | None = None

    def require_available(self) -> None:
        if self.account_blocked_reason:
            raise ProviderAccountBlocked(self.account_blocked_reason)

    def _payload(self, req: ProviderRequest) -> dict[str, Any]:
        s = req.settings
        body: dict[str, Any] = {
            "model": req.model,
            "messages": apply_cache_control(req.messages, req.model),
            "max_tokens": s.max_output_tokens,
            "temperature": s.temperature,
            "usage": {"include": True},
        }
        if s.reasoning.effort != "none" or s.reasoning.max_tokens:
            r: dict[str, Any] = {}
            if s.reasoning.max_tokens:
                r["max_tokens"] = s.reasoning.max_tokens
            elif s.reasoning.effort != "none":
                r["effort"] = s.reasoning.effort
            body["reasoning"] = r
        elif req.model.startswith(REASONING_MANDATORY):
            body['reasoning'] = {'effort': 'low'}
        elif req.model.startswith(REASONING_BY_DEFAULT):
            # Omitting "none" leaves these models' reasoning default active: the tokens are billed and count against
            # max_tokens, so a writer with a 6k budget returned nothing but reasoning (Sonnet 5.5, 18 Nov 2026).
            body['reasoning'] = {'effort': 'none'}
        if req.tools:
            body["tools"] = req.tools
        if req.json_mode and not req.tools:
            body["response_format"] = {"type": "json_object"}
        return body

    async def complete(self, req: ProviderRequest) -> ProviderResponse:
        self.require_available()
        if not self.api_key:
            raise ProviderError("OPENROUTER_API_KEY not configured")
        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=req.settings.timeout_s, transport=self.transport) as client:
                r = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}", "X-Title": "fundthesia"},
                    json=self._payload(req),
                )
        except httpx.HTTPError as exc:
            raise ProviderError(f"transport: {exc}") from exc
        if r.status_code == 402:
            try:
                error = r.json().get("error")
                metadata = error.get("metadata") if isinstance(error, dict) else None
            except (ValueError, AttributeError):
                error, metadata = None, None
            if (isinstance(error, dict) and error.get("code") == 402 and isinstance(metadata, dict)
                    and metadata.get("reason") == "in_flight_budget_exhausted"
                    and metadata.get("limit_source") == "openrouter_in_flight_budget"):
                # Exact provider contract: no generation occurred. Do not latch
                # the account circuit or dispatch another model against it.
                raise ProviderInFlightBudgetExhausted(f"http 402: {r.text[:300]}")
        # Do not treat moderation/other 403 responses as account exhaustion.
        account_rejection = r.status_code in (401, 402) or (
            r.status_code == 403 and any(marker in r.text.lower() for marker in
                ("key limit", "key_limit", "credit limit", "insufficient credits", "spending limit")))
        if account_rejection:
            self.account_blocked_reason = f"http {r.status_code}: {r.text[:300]}"
            raise ProviderAccountBlocked(self.account_blocked_reason)
        if r.status_code >= 500 or r.status_code == 429:
            raise ProviderError(f"http {r.status_code}: {r.text[:300]}")
        if r.status_code >= 400:
            raise ProviderError(f"http {r.status_code}: {r.text[:300]}")
        data = r.json()
        if data.get("error"):
            raise ProviderError(str(data["error"])[:300])
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        u = data.get("usage") or {}
        details = u.get("prompt_tokens_details") or {}
        cdetails = u.get("completion_tokens_details") or {}
        usage = Usage(
            observed="prompt_tokens" in u and "completion_tokens" in u,
            input_tokens=int(u.get("prompt_tokens") or 0),
            output_tokens=int(u.get("completion_tokens") or 0),
            cached_tokens=int(details.get("cached_tokens") or 0),
            reasoning_tokens=int(cdetails.get("reasoning_tokens") or 0),
            cost_usd=float(u["cost"]) if u.get("cost") is not None else None,
        )
        tool_calls = [
            {"id": tc.get("id"), "name": tc["function"]["name"],
             "args": _loads(tc["function"].get("arguments") or "{}")}
            for tc in (msg.get("tool_calls") or [])
        ]
        return ProviderResponse(
            content=msg.get("content") or "", tool_calls=tool_calls, finish_reason=choice.get("finish_reason"),
            usage=usage, latency_ms=int((time.monotonic() - t0) * 1000), raw={"id": data.get("id")},
        )


def _loads(s: str) -> Any:
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return {"__unparsed__": s}


Script = Callable[[ProviderRequest], ProviderResponse | str | dict]


class FakeProvider:
    """Deterministic provider. ``script`` maps a request to a response (str → content, dict → JSON content)."""

    name = "fake"

    def __init__(self, script: Script | None = None):
        self.script = script or (lambda req: "ok")
        self.calls: list[ProviderRequest] = []

    async def complete(self, req: ProviderRequest) -> ProviderResponse:
        self.calls.append(req)
        out = self.script(req)
        if isinstance(out, ProviderResponse):
            return out
        content = json.dumps(out) if isinstance(out, (dict, list)) else str(out)
        n_in = sum(len(str(m.get("content", ""))) for m in req.messages) // 4
        return ProviderResponse(content=content, usage=Usage(input_tokens=n_in, output_tokens=len(content) // 4))
