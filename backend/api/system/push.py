"""Push receivers (WebSub, Hugging Face webhooks). Answer 202 fast; the sync job does the work."""

from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from db.base import SessionLocal
from infra import push


async def signed_workspace(request: Request):
    from infra.workspace import workspace_scope
    from services.auth.service import workspace_service
    wid = request.path_params.get("workspace_id") or "frontier"
    header = request.headers.get("x-workspace-id")
    if header and header != wid:
        raise HTTPException(400, "workspace context mismatch")
    try:
        with workspace_scope(wid), workspace_service(wid):
            yield
    except PermissionError as exc:
        raise HTTPException(404, "workspace not found") from exc


router = APIRouter(prefix="/system/push", tags=["push"], dependencies=[Depends(signed_workspace)])


@router.get("/websub")
def websub_verify(request: Request, hub_mode: Literal["subscribe", "unsubscribe"] = Query(alias="hub.mode"), hub_topic: str = Query(alias="hub.topic"),
                  hub_challenge: str = Query(alias="hub.challenge"),
                  hub_lease: int | None = Query(default=None, alias="hub.lease_seconds", gt=0, le=31536000),
                  verification: str | None = None) -> Response:
    with SessionLocal() as db:
        sub = push.websub_subscription(db, hub_topic)
        if sub is None:
            raise HTTPException(404, "unknown topic")
        if request.path_params.get("workspace_id"):
            try:
                push.verify_shared_secret(push.verification_token(sub.secret, hub_topic), verification)
            except push.SignatureError as exc:
                raise HTTPException(403, str(exc)) from exc
        sub.status = "active" if hub_mode == "subscribe" else "unsubscribed"
        if hub_mode == "subscribe" and hub_lease:
            from datetime import datetime, timedelta, timezone

            sub.lease_expires_at = datetime.now(timezone.utc) + timedelta(seconds=hub_lease)
        db.commit()
    return Response(content=hub_challenge, media_type="text/plain")


@router.post("/websub", status_code=202)
async def websub_deliver(request: Request, topic: str = Query(...)) -> dict:
    body = await request.body()
    with SessionLocal() as db:
        sub = push.websub_subscription(db, topic)
        if sub is None:
            raise HTTPException(404, "unknown topic")
        try:
            push.verify_hub_signature(sub.secret, body, request.headers.get("x-hub-signature-256")
                                      or request.headers.get("x-hub-signature"))
        except push.SignatureError as exc:
            raise HTTPException(403, str(exc))
        fresh = push.record(db, channel="websub", delivery_id=push.delivery_id_for(body, None), topic=topic,
                            connection_id=sub.connection_id, payload={"bytes": len(body)})
        db.commit()
        conn = sub.connection_id
    if fresh:
        await push.enqueue_sync(conn)
    return {"accepted": True, "duplicate": not fresh}


@router.post("/hf", status_code=202)
async def hf_webhook(request: Request, connection_id: str | None = None) -> dict:
    body = await request.body()
    data = await request.json()
    repo = (data.get("repo") or {}).get("name", "")
    org = repo.split("/")[0] if repo else None
    with SessionLocal() as db:
        from sqlalchemy import select

        from db.platform_models import Connection

        if request.path_params.get("workspace_id"):
            from infra.connectors.secrets import decrypt_all
            conn = db.get(Connection, connection_id) if connection_id else None
            if conn is None or conn.connector_type != "huggingface" or not conn.is_enabled:
                raise HTTPException(404, "webhook connection not found")
            secret = decrypt_all(conn.secrets).get("webhook_secret", "")
        else:
            # Existing unqualified installations retain their legacy secret,
            # confined to Frontier. New URLs always use a connection secret.
            secret = os.getenv("HF_WEBHOOK_SECRET", "")
            conn = next((c for c in db.scalars(select(Connection).where(
                Connection.connector_type == "huggingface", Connection.is_enabled.is_(True)))
                if org and org in (c.config.get("authors") or [])), None)
        if not secret:
            raise HTTPException(503, "HF webhooks not configured")
        try:
            push.verify_shared_secret(secret, request.headers.get("x-webhook-secret"))
        except push.SignatureError as exc:
            raise HTTPException(403, str(exc)) from exc
        if conn is None or not org or org not in (conn.config.get("authors") or []):
            raise HTTPException(404, "webhook repository not configured")
        fresh = push.record(db, channel="hf_webhook", delivery_id=push.delivery_id_for(body, request.headers.get("x-request-id")),
                            topic=repo, connection_id=conn.connection_id if conn else None,
                            payload={"event": data.get("event"), "repo": repo})
        db.commit()
        cid = conn.connection_id if conn else None
    if fresh:
        await push.enqueue_sync(cid)
    return {"accepted": True, "duplicate": not fresh}
