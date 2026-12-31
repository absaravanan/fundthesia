"""Explicit research panels for configured Directory record types."""
from fastapi import HTTPException

from services.workspaces.entities import definitions
from services.workspaces.entity_types import classification
from services.workspaces.settings import ResearchPanels


def resolve(db, node):
    _, types = definitions(db)
    kind = classification(db, node, types)
    definition = next((item for item in types if item["id"] == kind), None)
    if definition is None:
        raise HTTPException(404, "record type is not configured in Directory")
    return ResearchPanels.model_validate(definition.get("research") or {}).model_dump()
