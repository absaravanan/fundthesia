"""Response cache. Key includes the *resolved* settings, so a model or effort change never hits an
old entry. Prompts are date-free (enforced by the prompt registry), so identical evidence hits.
Only parsed successes are stored."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from db.llm_models import LLMCache
from db.types import now, sha256
from infra.workspace import current_scope
from services.llm.roles import ModelSettings


def cache_key(settings: ModelSettings, prompt_ref: str, messages: list[dict[str, Any]],
              schema_name: str | None = None, tools: list[dict[str, Any]] | None = None, *, context: dict | None = None) -> str:
    s = settings.as_dict()
    s.pop("timeout_s", None)  # transport detail, not semantics
    s.pop("batch", None)      # batch and live return the same completion
    if settings.model == 'deepseek/deepseek-v4.1-flash-1017' and settings.reasoning.effort == 'none' and not settings.reasoning.max_tokens:
        s['provider_reasoning_contract'] = 'explicit-none/v1'
    scope = current_scope()
    payload = {"workspace": scope.workspace_id, "owner": scope.user_id, "configuration_revision": scope.configuration_revision, "config_pins": scope.config_pins, "settings": s, "prompt": prompt_ref, "messages": messages, "schema": schema_name,
                   "tools": tools or []}
    if context:
        payload["context"] = context
    return sha256(payload)


def get(db: Session, key: str) -> LLMCache | None:
    row = db.get(LLMCache, key)
    if row is not None:
        row.hits += 1
    return row


def put(db: Session, key: str, *, role: str, model: str, prompt_ref: str, response: dict[str, Any],
        usage: dict[str, Any]) -> None:
    if db.get(LLMCache, key) is None:
        db.add(LLMCache(key=key, role=role, model=model, prompt_ref=prompt_ref, response=response, usage=usage,
                        created_at=now()))
