"""Adapt legacy catalog type declarations into the workspace's entity vocabulary."""
from services.config import store
from services.workspaces.settings import EntityDefinition


def effective(db, settings):
    result = {}
    for row in store.list_objects(db, kind="entity_type"):
        body = row.body
        fields = {}
        for key, value in (body.get("fields") or {}).items():
            if isinstance(value, str):
                mapped = {"list": "array", "bool": "boolean", "float": "number", "int": "integer"}.get(value, value)
                value = {"type": mapped, **({"items": {"type": "string"}} if mapped == "array" else {})}
            fields[key] = value
        definition = EntityDefinition(id=row.key, name=body.get("title") or body.get("name") or row.key,
            plural=body.get("plural") or (body.get("title") or body.get("name") or row.key) + "s",
            node_kind=body.get("kg_node"), fields=fields).model_dump(mode="json")
        if row.key in result and result[row.key] != definition:
            raise store.ConfigError(f"entity type {row.key} has conflicting catalog definitions; use one shared definition")
        result[row.key] = definition
    for definition in settings["entity_types"]:
        previous = result.get(definition["id"], {})
        result[definition["id"]] = {**previous, **definition,
            "node_kind": definition.get("node_kind") or previous.get("node_kind"),
            "fields": {**previous.get("fields", {}), **definition["fields"]}}
    return list(result.values())


def classification(db, node, definitions, catalog=None):
    declared = (node.attrs or {}).get("entity_type")
    if not declared:
        if catalog is None:
            catalog = {row.body.get("id", row.key): row.body.get("type") for row in store.list_objects(db, kind="entity")}
        declared = catalog.get(node.id)
    if declared and any(item["id"] == declared for item in definitions):
        return declared
    return node.kind
