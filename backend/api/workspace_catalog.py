"""Administrator lifecycle for workspace-shared runtime configuration."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select

from api.workspaces import Input, authorize
from db.base import SessionLocal
from db.config_models import CONFIG_KINDS, ConfigObject
from services.auth import Principal, current_identity
from services.config import lifecycle, store

router = APIRouter(prefix="/workspaces/{workspace_id}/catalog", tags=["workspaces"])


class Draft(Input):
    expected_revision: int = Field(ge=1)
    expected_active_version: int | None = Field(default=None, ge=1)
    pack: str = Field(pattern=r"^(?:_global|[a-z][a-z0-9_-]{0,63})$")
    kind: str
    key: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$")
    body: dict
    change_note: str = Field(default="", max_length=2000)


class Checks(Input):
    expected_revision: int = Field(ge=1)
    sample: int = Field(default=10, ge=0, le=30)


class Publish(Input):
    expected_revision: int = Field(ge=1)
    # IDs and exact content hashes are the concrete, reviewed release.
    drafts: dict[str, str] = Field(min_length=1, max_length=50)


class DeliverySettings(Input):
    expected_revision: int = Field(ge=1)
    email: list[str] | None = Field(default=None, max_length=20)
    slack: list[str] | None = Field(default=None, max_length=20)
    webhook_url: str | None = Field(default=None, max_length=2048)
    webhook_secret: str | None = Field(default=None, max_length=4000)


@router.get("/delivery/{audience}")
def delivery_settings(workspace_id: str, audience: str, identity: Principal = Depends(current_identity)):
    from db.auth_models import Audience
    with SessionLocal() as db:
        workspace, _ = _authorize(db, identity, workspace_id)
        from services.workspaces import active_config
        if audience not in {a["id"] for a in active_config(db, workspace).body["audiences"]}:
            raise HTTPException(404, "audience not found")
        row = db.get(Audience, audience)
        return {"configured": list((row.delivery if row else {}) or {})}


@router.put("/delivery/{audience}")
def save_delivery(workspace_id: str, audience: str, body: DeliverySettings, identity: Principal = Depends(current_identity)):
    from urllib.parse import urlparse

    from db.auth_models import Audience
    from infra.connectors.secrets import encrypt_value
    from services import audit
    from services.workspaces import active_config
    with SessionLocal() as db:
        workspace, p = _authorize(db, identity, workspace_id, body.expected_revision)
        definition = next((a for a in active_config(db, workspace).body["audiences"] if a["id"] == audience), None)
        if definition is None:
            raise HTTPException(404, "audience not found")
        updates = body.model_dump(exclude_none=True, exclude={"expected_revision"})
        for value in [*(body.email or []), *(body.slack or [])]:
            if len(value) > 4000 or not urlparse(value).scheme:
                raise HTTPException(422, "delivery URLs require a scheme")
        if body.webhook_url and (urlparse(body.webhook_url).scheme not in ("https", "http") or not urlparse(body.webhook_url).hostname):
            raise HTTPException(422, "webhook URL must use HTTP or HTTPS")
        row = db.get(Audience, audience)
        if row is None:
            row = Audience(key=audience, name=definition["name"])
            db.add(row)
        destinations = dict(row.delivery or {})
        for key, value in updates.items():
            if not value:
                destinations.pop(key, None)
            else:
                destinations[key] = encrypt_value(value)
        row.delivery = destinations
        audit.record(db, actor=p.actor, action="workspace.delivery.configure", target=audience, detail={"fields": sorted(updates)})
        db.commit()
        return {"configured": list(row.delivery)}


def _authorize(db, identity, wid, revision=None):
    workspace, principal = authorize(db, identity, wid, manage=True)
    if revision is not None and workspace.active_revision != revision:
        raise HTTPException(409, "shared settings changed; reload and run checks again")
    return workspace, principal


def _row(db, identifier):
    row = db.get(ConfigObject, identifier)
    if row is None:
        raise HTTPException(404, "configuration not found")
    return row


_CREDENTIAL_KEYS = frozenset({"password", "token", "api_key", "apikey", "secret", "client_secret", "access_token", "refresh_token", "private_key", "authorization"})


def _credentials(value, *, redact=False):
    """Credentials belong to encrypted connections, never versioned config."""
    if isinstance(value, list):
        return [_credentials(item, redact=redact) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key.lower().replace("-", "_") in _CREDENTIAL_KEYS and item:
            if not redact:
                raise HTTPException(422, "store connector credentials through encrypted connection settings")
            result[key] = "[credential redacted]"
        else:
            result[key] = _credentials(item, redact=redact)
    return result


def serialize(row, *, detail=False):
    result = {"id": row.id, "pack": row.pack, "kind": row.kind, "key": row.key, "version": row.version,
              "status": row.status, "body_hash": row.body_hash, "parent_version": row.parent_version,
              "change_note": row.change_note, "author": row.author}
    if detail:
        result.update(body=_credentials(row.body, redact=True), checks=row.eval_result or {})
    return result


@router.get("")
def catalog(workspace_id: str, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        workspace, _ = _authorize(db, identity, workspace_id)
        return {"revision": workspace.active_revision, "kinds": list(CONFIG_KINDS),
                "objects": [serialize(row) for row in store.list_objects(db, status=None)]}


@router.get("/objects/{identifier}")
def object_detail(workspace_id: str, identifier: str, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        _authorize(db, identity, workspace_id)
        row = _row(db, identifier)
        active = lifecycle._active(db, row)
        return {**serialize(row, detail=True), "diff": lifecycle._diff(_credentials(active.body, redact=True) if active else None, _credentials(row.body, redact=True))}


@router.get("/schemas/{kind}")
def schema(workspace_id: str, kind: str, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        _authorize(db, identity, workspace_id)
        if kind not in CONFIG_KINDS:
            raise HTTPException(404, "configuration kind not found")
        return store.schema_for(kind)


@router.post("/drafts", status_code=201)
def propose(workspace_id: str, body: Draft, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        _, p = _authorize(db, identity, workspace_id, body.expected_revision)
        store.lock_pack(db, body.pack)
        try:
            active = store.get_active(db, body.pack, body.kind, body.key, fallback_global=False)
        except store.ConfigNotFound:
            active = None
        if (active.version if active else None) != body.expected_active_version:
            raise HTTPException(409, "active configuration changed; reload before creating a new draft")
        _credentials(body.body)
        try:
            row = store.propose(db, pack=body.pack, kind=body.kind, key=body.key, body=body.body,
                                author=p.actor, change_note=body.change_note)
        except store.ConfigError as exc:
            raise HTTPException(422, str(exc)) from exc
        db.commit()
        return serialize(row, detail=True)


@router.post("/objects/{identifier}/checks")
async def check(workspace_id: str, identifier: str, body: Checks, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        _, p = _authorize(db, identity, workspace_id, body.expected_revision)
        row = _row(db, identifier)
        if row.status not in ("draft", "shadow"):
            raise HTTPException(409, "checks require a draft")
    result = await lifecycle.dry_run([identifier], sample=body.sample, principal=p)
    with SessionLocal() as db:
        _authorize(db, identity, workspace_id, body.expected_revision)
        row = _row(db, identifier)
        row.eval_result = {**(row.eval_result or {}), "workspace_revision": body.expected_revision}
        db.commit()
    return result


@router.post("/publish")
def publish(workspace_id: str, body: Publish, identity: Principal = Depends(current_identity)):
    with SessionLocal() as db:
        _, p = _authorize(db, identity, workspace_id, body.expected_revision)
        rows = list(db.scalars(select(ConfigObject).where(ConfigObject.id.in_(body.drafts))))
        if len(rows) != len(body.drafts):
            raise HTTPException(404, "configuration not found")
        for row in rows:
            if row.body_hash != body.drafts[row.id] or (row.eval_result or {}).get("workspace_revision") != body.expected_revision:
                raise HTTPException(409, "review and check the exact draft under the active workspace settings")
            _credentials(row.body)
        try:
            result = lifecycle.publish(db, list(body.drafts), mode="active", actor=p.actor, require_checks=True)
        except (store.ConfigError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        if result.get("blocked"):
            raise HTTPException(409, result["blocked"])
        db.commit()
        return result
