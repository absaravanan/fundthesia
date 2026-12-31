"""Validation for optional, workspace-owned technical module profiles."""
import jsonschema

STACK = {"type": "object", "properties": {
    "models": {"type": "array", "maxItems": 200, "items": {"type": "object", "required": ["id"], "properties": {
        "id": {"type": "string", "minLength": 1}, "lab": {"type": ["string", "null"]},
        "scores": {"type": "object", "additionalProperties": {"type": "number"}},
        "usd_in": {"type": ["number", "null"], "minimum": 0}, "usd_out": {"type": ["number", "null"], "minimum": 0},
        "comparison": {"type": "object"}, "licence": {"type": "string"}, "license": {"type": "string"}}}},
    "primary_benchmark": {"type": "string"}, "blend": {"type": "object"}, "budget": {"type": "object"}, "eval": {"type": "object"}}}
THEMES = {"type": "object", "additionalProperties": {"type": "array", "maxItems": 100, "items": {
    "type": "object", "required": ["ticker", "direction"], "properties": {
        "ticker": {"type": "string", "minLength": 1}, "direction": {"type": "string"}, "note": {"type": "string"}}}}}


def validate(key, table):
    if key == "monitor":
        from services.workspaces.monitor import MonitorSettings
        MonitorSettings.model_validate(table)
    elif key in ("stack_profile", "theme_map"):
        jsonschema.Draft202012Validator(STACK if key == "stack_profile" else THEMES).validate(table)
