"""JSON Schema for configured entity fields, with a small form metadata extension."""
import json
import re

import jsonschema


def fields_schema(fields):
    if len(fields) > 64:
        raise ValueError("an entity type supports at most 64 custom fields")
    properties, required = {}, []
    for key, spec in fields.items():
        if not re.fullmatch(r"[a-z][A-Za-z0-9_]{0,63}", key) or not isinstance(spec, dict):
            raise ValueError("entity fields need stable identifiers and schema objects")
        spec = dict(spec)
        if spec.get("type", "string") not in {"string", "number", "integer", "boolean", "object", "array"}:
            raise ValueError("unsupported entity field type")
        spec.setdefault("type", "string")
        if isinstance(spec.get("required"), bool):
            if spec.pop("required"):
                required.append(key)
        properties[key] = spec
    schema = {"type": "object", "properties": properties, "required": required, "additionalProperties": False}
    encoded = json.dumps(schema, allow_nan=False)
    if len(encoded) > 65536:
        raise ValueError("entity field definitions are too large")

    def references(value):
        if isinstance(value, dict):
            if "$ref" in value or "$dynamicRef" in value:
                raise ValueError("entity field definitions must be self-contained")
            for child in value.values():
                references(child)
        elif isinstance(value, list):
            for child in value:
                references(child)
    references(schema)
    try:
        jsonschema.Draft202012Validator.check_schema(schema)
    except jsonschema.SchemaError as exc:
        raise ValueError("invalid entity field schema") from exc
    return schema


def validate_fields(definition, values):
    if len(json.dumps(values, allow_nan=False)) > 131072:
        raise ValueError("entity field values are too large")
    errors = list(jsonschema.Draft202012Validator(fields_schema(definition), format_checker=jsonschema.FormatChecker()).iter_errors(values))
    if errors:
        first = errors[0]
        path = ".".join(str(part) for part in first.path) or "fields"
        raise ValueError(f"{path}: {first.message}")
