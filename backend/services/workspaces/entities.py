"""Shared typed entities with immutable field/name snapshots and stale-edit checks."""
from datetime import timedelta

from sqlalchemy import select

from db.kg_models import Claim, Node
from db.types import new_id, now, sha256
from db.workspace_models import Workspace
from infra.workspace import workspace_id
from services.workspaces import WorkspaceConflict, WorkspaceError, active_config
from services.workspaces.entity_schema import validate_fields

SNAPSHOT_PROP = "workspace.entity_snapshot"


def definitions(db):
    workspace = db.get(Workspace, workspace_id())
    revision = active_config(db, workspace)
    from services.workspaces.entity_types import effective
    from services.workspaces.runtime import settings_body
    return revision.version, effective(db, settings_body(workspace, revision))


def snapshots(db, entity_ids, as_of=None):
    query = select(Claim).where(Claim.entity_id.in_(entity_ids), Claim.prop == SNAPSHOT_PROP)
    if as_of is not None:
        query = query.where(Claim.first_seen <= as_of, Claim.recorded_at <= as_of)
    rows = db.scalars(query.order_by(Claim.recorded_at.desc(), Claim.id.desc()))
    result = {}
    for row in rows:
        result.setdefault(row.entity_id, row)
    return result


def enrich_register(db, rows, as_of=None):
    history = snapshots(db, [row["id"] for row in rows], as_of)
    for row in rows:
        snapshot = history.get(row["id"])
        if snapshot:
            row.update(name=snapshot.value["name"], fields=snapshot.value["fields"], historical_metadata=True)
        else:
            row.update(fields={}, historical_metadata=False)
    return rows


def record_snapshot(db, node, *, name, fields, actor, at=None):
    previous = snapshots(db, [node.id]).get(node.id)
    timestamp = at or now()
    if previous and timestamp <= previous.recorded_at:
        timestamp = previous.recorded_at + timedelta(microseconds=1)
    for old in db.scalars(select(Claim).where(Claim.entity_id == node.id, Claim.prop == SNAPSHOT_PROP, Claim.status == "active")):
        old.status, old.locked = "superseded", False
    db.add(Claim(id=new_id("clm"), entity_id=node.id, prop=SNAPSHOT_PROP, value={"name": name, "fields": fields},
                 first_seen=timestamp, last_seen=timestamp, retrieved_at=timestamp, recorded_at=timestamp,
                 source_id="workspace:entity_settings", reliability="A", confidence=100, locked=True, author=actor))


def project(db, node, *, as_of=None, configuration_revision=None, snapshot_records=None, status_records=None, type_records=None, catalog=None):
    from services.kg import register
    from services.workspaces.entity_types import classification
    version, types = type_records if type_records is not None else definitions(db)
    revision = configuration_revision or version
    kind = classification(db, node, types, catalog=catalog)
    definition = next((item for item in types if item["id"] == kind), None)
    snapshot = (snapshot_records if snapshot_records is not None else snapshots(db, [node.id], as_of)).get(node.id)
    result = {"id": node.id, "kind": kind, "node_kind": node.kind, "name": node.name,
              "fields": {key: value for key, value in (node.attrs or {}).items() if definition and key in definition["fields"]},
              "status": (status_records.get(node.id) if status_records is not None else register.current_status(db, node.id, as_of)) or "candidate",
              "historical_metadata": bool(snapshot)}
    if snapshot:
        result.update(name=snapshot.value["name"], fields=snapshot.value["fields"])
    # Include changes from every existing register writer and settings activation.
    result["revision"] = sha256({"node": [node.id, node.kind, node.name, node.attrs, node.redirect_to],
                                 "status": result["status"], "snapshot": snapshot.id if snapshot else None,
                                 "settings": revision, "definition": definition})
    return result


def project_many(db, nodes, *, as_of=None):
    from services.config import store
    from services.kg import register
    type_records = definitions(db)
    revision, _ = type_records
    catalog = {row.body.get("id", row.key): row.body.get("type") for row in store.list_objects(db, kind="entity")}
    history = snapshots(db, [node.id for node in nodes], as_of)
    statuses = {row["id"]: row["status"] for row in register.register_as_of(db, as_of, statuses=("core", "watch", "candidate", "retired"))}
    return [project(db, node, as_of=as_of, configuration_revision=revision, snapshot_records=history, status_records=statuses,
                    type_records=type_records, catalog=catalog) for node in nodes]


def save(db, *, entity_id, kind, name, status, fields, configuration_revision, actor,
         expected_revision=None, create=False):
    from services.kg import register
    from services.workspaces.runtime import resolve
    workspace = db.get(Workspace, workspace_id())
    # Serialize entity edits with settings activation, then lock this entity.
    db.refresh(workspace, with_for_update=True)
    version, types = definitions(db)
    if configuration_revision != version:
        raise WorkspaceConflict("entity settings changed; reload before saving")
    definition = next((item for item in types if item["id"] == kind), None)
    if definition is None:
        raise WorkspaceError("select a configured workspace entity type")
    try:
        validate_fields(definition["fields"], fields)
    except ValueError as exc:
        raise WorkspaceError(str(exc)) from exc
    node = db.get(Node, entity_id, with_for_update=True)
    if node is None and not entity_id.startswith(kind + ":"):
        raise WorkspaceError("entity identifier must begin with its type and a colon")
    if node is not None:
        current = project(db, node)
        if current["kind"] != kind or node.redirect_to:
            raise WorkspaceConflict("entity identifier is already used")
        if create:
            if all(current[key] == value for key, value in (("name", name), ("status", status), ("fields", fields))):
                return current
            raise WorkspaceConflict("entity identifier already exists")
        if expected_revision != current["revision"]:
            raise WorkspaceConflict("shared entity changed; reload before saving")
    elif not create:
        raise LookupError("entity not found")
    timestamp = now()
    previous_name = node.name if node is not None else None
    node = register.upsert_node(db, id=entity_id, kind=definition.get("node_kind") or kind, name=name, status=status, actor=actor,
                                pack=resolve(db).default_pack, recorded_at=timestamp,
                                rationale="Save shared workspace entity", snapshot_metadata=False)
    node.attrs = {**(node.attrs or {}), "entity_type": kind}
    if previous_name and previous_name != name:
        attrs = dict(node.attrs or {})
        aliases = list(attrs.get("aliases") or [])
        node.attrs = {**attrs, "aliases": list(dict.fromkeys([*aliases, previous_name]))}
    record_snapshot(db, node, name=name, fields=fields, actor=actor, at=timestamp)
    register.log(db, action="entity.update" if not create else "entity.create", args={"id": node.id, "kind": kind},
                 actor=actor, rationale="Shared entity metadata saved")
    db.flush()
    return project(db, node)
