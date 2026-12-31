"""LangChain chat-model wrapper so agents (create_agent / deepagents) route through the gateway.

Budgets, cache, cost metering, truncation rules and ``llm_calls`` logging are therefore
identical for steps and agents. An ``Abstain`` from the gateway surfaces as an AIMessage
with ``response_metadata.abstain`` so the agent loop stops cleanly (BudgetMiddleware
turns it into a partial answer).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field

from services.llm import gateway
from services.llm.roles import ModelSettings
from services.llm.types import Abstain


def to_openai_messages(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        role = {"human": "user", "ai": "assistant", "system": "system", "tool": "tool"}.get(m.type, "user")
        content = m.content if isinstance(m.content, str) else "".join(
            p.get("text", "") if isinstance(p, dict) else str(p) for p in m.content)
        d: dict[str, Any] = {"role": role, "content": content}
        if isinstance(m, AIMessage) and m.tool_calls:
            d["tool_calls"] = [{"id": tc["id"], "type": "function",
                                "function": {"name": tc["name"], "arguments": json.dumps(tc["args"], sort_keys=True)}}
                               for tc in m.tool_calls]
        if isinstance(m, ToolMessage):
            d["tool_call_id"] = m.tool_call_id
        out.append(d)
    return out


class GatewayChatModel(BaseChatModel):
    profile: str = "orchestrator"
    prompt_ref: str = "agent@1"
    ref: dict[str, Any] = Field(default_factory=dict)
    resolved: ModelSettings | None = None
    tier: str = "analyst"
    tools_schema: list[dict[str, Any]] | None = None

    model_config = {"arbitrary_types_allowed": True}

    @property
    def _llm_type(self) -> str:
        return "frontier-gateway"

    def bind_tools(self, tools: Sequence[Any], *, tool_choice: Any = None, **kwargs: Any) -> GatewayChatModel:
        schemas = [t if isinstance(t, dict) and "function" in t else convert_to_openai_tool(t) for t in tools]
        return self.model_copy(update={"tools_schema": schemas})

    def _generate(self, messages: list[BaseMessage], stop: list[str] | None = None,
                  run_manager: CallbackManagerForLLMRun | None = None, **kwargs: Any) -> ChatResult:
        import asyncio

        return asyncio.run(self._agenerate(messages, stop=stop, **kwargs))

    async def _agenerate(self, messages: list[BaseMessage], stop: list[str] | None = None,
                         run_manager: AsyncCallbackManagerForLLMRun | None = None, **kwargs: Any) -> ChatResult:
        res = await gateway.chat(self.profile, to_openai_messages(messages), prompt_ref=self.prompt_ref,
                                 tools=self.tools_schema, ref=self.ref, settings=self.resolved, tier=self.tier)
        if isinstance(res, Abstain):
            msg = AIMessage(content=f"[abstained: {res.reason}] {res.detail}",
                            response_metadata={"abstain": res.reason, "degraded": res.degraded})
            return ChatResult(generations=[ChatGeneration(message=msg)])
        tool_calls = [{"id": tc.get("id") or f"call_{i}", "name": tc["name"], "args": tc.get("args") or {}}
                      for i, tc in enumerate(res.tool_calls)]
        msg = AIMessage(content=res.content, tool_calls=tool_calls,
                        response_metadata={"model": res.model, "cost_usd": res.cost_usd, "cache_hit": res.cache_hit,
                                           "call_id": res.call_id},
                        usage_metadata={"input_tokens": res.usage.input_tokens,
                                        "output_tokens": res.usage.output_tokens,
                                        "total_tokens": res.usage.input_tokens + res.usage.output_tokens})
        return ChatResult(generations=[ChatGeneration(message=msg)])
