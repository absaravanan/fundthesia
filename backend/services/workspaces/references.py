"""Prevent deleting definitions that still interpret saved workspace records."""
from sqlalchemy import or_, select

from infra.workspace import workspace_id


def _exists(db, table, predicate):
    # Numeric/boolean metadata only: configuration validation must include other
    # members' private records without exposing any of their content or IDs.
    db.check_scope()
    db.flush()
    return db.connection().execute(select(select(table.c.workspace_id).where(
        table.c.workspace_id == workspace_id(), predicate).exists())).scalar_one()


def audience_used(db, identifier):
    from db.base import Base
    from db.insight_models import Insight
    from db.session_models import WorkspaceMember
    for table in Base.metadata.tables.values():
        if "workspace_id" in table.c and "audience" in table.c and _exists(db, table, table.c.audience == identifier):
            return True
    return (_exists(db, Insight.__table__, Insight.__table__.c.audience_takes.has_key(identifier)) or  # noqa: W601
            _exists(db, WorkspaceMember.__table__, WorkspaceMember.__table__.c.audiences.contains([identifier])))


def entity_type_used(db, identifier):
    from db.kg_models import Node
    from services.config import store
    nodes = Node.__table__
    if _exists(db, nodes, or_(nodes.c.kind == identifier, nodes.c.attrs["entity_type"].astext == identifier)):
        return True
    return any(row.body.get("type") == identifier for row in store.list_objects(db, kind="entity"))


def settings_transition(db, before, after):
    from services.workspaces import WorkspaceError
    for identifier in {item["id"] for item in before["audiences"]} - {item["id"] for item in after["audiences"]}:
        if audience_used(db, identifier):
            raise WorkspaceError("an audience used by saved records or member grants cannot be removed; keep its stable identifier")
    for identifier in {item["id"] for item in before["entity_types"]} - {item["id"] for item in after["entity_types"]}:
        if entity_type_used(db, identifier):
            raise WorkspaceError("an entity type used by saved records cannot be removed; retire its entities instead")


def retiring_catalog(db, row):
    from db.insight_models import Extraction, Insight
    from services.config import store
    used = False
    if row.kind == "entity_type":
        used = entity_type_used(db, row.key)
    elif row.kind == "insight_type":
        used = (_exists(db, Insight.__table__, Insight.__table__.c.type == row.key) or
                _exists(db, Extraction.__table__, Extraction.__table__.c.insight_type == row.key))
        if not used:
            from services.workspaces.runtime import resolved_settings
            settings = resolved_settings(db)
            used = any(row.key in [*audience["insight_types"], *(item for values in audience["lanes"].values() for item in values)] for audience in settings["audiences"])
        used = used or any(obj.body.get("table", {}).get("insight_type") == row.key for obj in store.list_objects(db, kind="rules"))
    if used:
        raise store.ConfigError("a definition used by saved records or active settings cannot be retired; publish a compatible revision")
