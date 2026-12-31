"""JSON Schemas per config kind (v3: 15 kinds + agent specs).

Schemas are deliberately open (``additionalProperties`` allowed) so packs can carry
domain fields, but every field the harness reads is typed here. Markdown kinds are
validated on their front-matter; the body text is free.
"""

from __future__ import annotations

from typing import Any

_str = {"type": "string"}
_num = {"type": "number"}
_int = {"type": "integer"}
_bool = {"type": "boolean"}
_obj = {"type": "object"}
_strs = {"type": "array", "items": _str}

LLM_SECTION: dict[str, Any] = {
    "type": "object",
    "properties": {
        "profile": _str,
        "model": _str,
        "fallback_models": _strs,
        "reasoning": {"type": "object", "properties": {"effort": {"enum": ["none", "low", "medium", "high"]},
                                                         "max_tokens": _int}},
        "max_output_tokens": _int,
        "max_context_tokens": _int,
        "temperature": _num,
        "timeout_s": _num,
        "batch": _bool,
        "max_tool_rounds": _int,
    },
    "additionalProperties": False,
}

MARKDOWN_KINDS = {"prompt", "skill", "digest", "insight_type", "agent"}


def _md(front: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["front", "text"],
        "properties": {"front": front, "text": _str},
    }


SCHEMAS: dict[str, dict[str, Any]] = {
    "pack": {
        "type": "object",
        "required": ["name"],
        "properties": {
            "name": _str, "title": _str, "owner": _str, "description": _str,
            "status": {"enum": ["draft", "shadow", "active", "retired"]},
            "audiences": _strs,
            "model_overrides": {"type": "object", "additionalProperties": LLM_SECTION},
            "shadow_days": _int,
        },
    },
    "entity_type": {
        "type": "object",
        "required": ["name", "fields"],
        "properties": {"name": _str, "description": _str, "fields": {"type": "object"},
                       "kg_node": {"enum": ["fund", "mandate", "position", "instrument", "issuer",
                                            "private_company", "lab", "person", "theme", "thesis", "pillar", "org"]}},
    },
    "entity": {
        "type": "object",
        "required": ["id", "type", "name"],
        "properties": {
            "id": _str, "type": _str, "name": _str, "aliases": _strs, "tier": _int,
            "identities": {"type": "object", "additionalProperties": {"anyOf": [_str, _strs]}},
            "channels": {"type": "array", "items": _obj},
            "tickers": _strs,
        },
    },
    "source": {
        "type": "object",
        "required": ["id", "connector_type"],
        "properties": {
            "id": _str, "connector_type": _str, "entity": _str, "config": _obj, "streams": _strs,
            "schedule": _str, "enabled": _bool, "trust": {"enum": ["official", "press", "social", "aggregator"]},
        },
    },
    "insight_type": _md({
        "type": "object",
        "required": ["id", "version", "schema"],
        "properties": {"id": _str, "version": _int, "schema": _obj, "reader": _str, "examples": {"type": "array"},
                       "default_tier": _int, "audiences": _strs},
    }),
    "prompt": _md({
        "type": "object",
        "required": ["id", "version"],
        "properties": {"id": _str, "version": _int, "schema": _str, "owner": _str, "eval_suite": _str,
                       "role": _str, "status": _str},
    }),
    "skill": _md({
        "type": "object",
        "required": ["id", "version"],
        "properties": {"id": _str, "version": _int, "owner": _str, "eval_suite": _str, "requires_tools": _strs,
                       "description": _str,
                       # the skill's output contract: a response-model name or an inline JSON Schema
                       "schema": {"anyOf": [_str, _obj]}},
    }),
    "rules": {
        "type": "object",
        "required": ["id", "table"],
        "properties": {"id": _str, "version": _int, "table": _obj, "description": _str},
    },
    "exposure": {
        "type": "object",
        "required": ["entity", "edges"],
        "properties": {
            "entity": _str,
            "edges": {"type": "array", "items": {
                "type": "object", "required": ["ticker", "direction"],
                "properties": {"ticker": _str, "direction": {"enum": ["long", "short", "supplier", "customer",
                                                                       "competitor", "investor", "partner"]},
                               "weight": _num, "disclosed": _bool, "note": _str}}},
        },
    },
    "thesis": {
        "type": "object",
        "required": ["id", "title"],
        "properties": {
            "id": _str, "title": _str, "about": _strs, "stance": {"enum": ["long", "short", "watch"]},
            "pillars": {"type": "array", "items": {"type": "object", "required": ["id", "text"],
                                                    "properties": {"id": _str, "text": _str, "falsifier": _str}}},
            "falsifiers": _strs,
        },
    },
    "preset": {
        "type": "object",
        "required": ["name", "steps"],
        "properties": {
            "name": _str, "description": _str,
            "clock": {"type": "object", "properties": {"mode": {"enum": ["live", "replay"]}, "window_days": _int, "ingest_before_clock": _bool}},
            "caps": {"type": "object", "properties": {"max_fan_out": _int, "max_rounds": _int, "budget_usd": _num}},
            "schedule": _str,
            "steps": {"type": "array", "minItems": 1, "items": {
                "type": "object", "required": ["id"],
                "properties": {"id": _str, "block": _str, "depends_on": _strs, "input_from": {"anyOf": [_str, _strs]},
                               "fan_out": _bool, "params": _obj, "critical": _bool}}},
        },
    },
    "block": {
        "type": "object",
        "required": ["block", "impl"],
        "properties": {
            "block": _str, "input": _str, "output": _str, "description": _str,
            "impl": {"type": "object", "required": ["kind"], "properties": {
                "kind": {"enum": ["deterministic", "llm", "agent"]}, "fn": _str, "agent": _str, "prompt": _str,
                "mode": {"enum": ["inline", "compile", "repair"]}, "fallback": _str, "llm": LLM_SECTION}},
            "budget_usd": _num, "cache": {"enum": ["by_input_hash", "none"]}, "reads_untrusted": _bool,
            "infrastructure": _bool,
            "output_schema": _obj,  # JSON Schema; output that breaks it is schema drift (repair mode)
            "repair": {"type": "object", "properties": {"source": _str, "agent": _str}},
        },
    },
    "model_profile": {
        "type": "object",
        "required": ["model"],
        "properties": {"model": _str, "fallback_models": _strs, "reasoning": LLM_SECTION["properties"]["reasoning"],
                       "max_output_tokens": _int, "max_context_tokens": _int, "temperature": _num,
                       "timeout_s": _num, "batch": _bool, "max_tool_rounds": _int, "provider": _str},
    },
    "digest": _md({
        "type": "object",
        "required": ["id", "audience"],
        "properties": {"id": _str, "version": _int, "audience": _str, "cadence": _str, "sections": _strs,
                       "language": _str, "max_items": _int},
    }),
    "alert_rule": {
        "type": "object",
        "required": ["id", "audience"],
        "properties": {"id": _str, "audience": _str, "min_tier": _int, "insight_types": _strs, "entities": _strs,
                       "channels": _strs, "quiet_hours": _obj, "max_per_day": _int},
    },
    "agent": _md({
        "type": "object",
        "required": ["id", "trust_tier"],
        "properties": {
            "id": _str, "description": _str, "trust_tier": {"enum": ["reader", "analyst", "writer", "operator"]},
            "model_role": _str, "prompt": _str, "response_format": _str, "tools": _strs, "max_tool_rounds": _int,
            "budget_usd": _num, "interrupt_on": _obj, "skills": _strs, "llm": LLM_SECTION, "subagents": _strs,
            "memory": {"type": "array", "items": {"enum": ["lessons", "preferences"]}},
            "mcp": _strs, "config_drafts": _bool, "rubric": _str,
            "planning": {"enum": ["off", "optional", "required"]}, "hooks": _strs,
            "plan_nudge_limit": _int, "goal_turn_limit": _int,
        },
    }),
}


def schema_for(kind: str) -> dict[str, Any]:
    try:
        return SCHEMAS[kind]
    except KeyError:
        raise KeyError(f"unknown config kind {kind!r}")
