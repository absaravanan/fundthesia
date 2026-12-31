"""Transactional delivery intents; transports run only after publication commits.

External transports are at-least-once. An expired dispatch lease is uncertain and is retried
with the same idempotency key; receivers may deduplicate that key.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert

from db.base import SessionLocal
from db.types import new_id, now, sha256
from db.workflow_models import DeliveryIntent
from infra.jobs.policy import PermanentJobError


def _published(db, insight_id, revision):
    from db.insight_models import Insight
    from services.verify.gate import require_publishable
    insight = db.get(Insight, insight_id)
    if insight is None or insight.status != "published" or insight.revision != revision:
        raise PermissionError("delivery requires the current published insight")
    latest = db.scalar(select(Insight.id).where(Insight.story_id == insight.story_id).order_by(Insight.revision.desc()).limit(1))
    if latest != insight.id:
        raise PermissionError("delivery revision has been superseded")
    require_publishable(db, insight, as_of=now())
    return insight


def _authorize_execution(envelope, audience):
    from db.workspace_models import Workspace
    from infra.jobs.execution import bind_execution
    from infra.workspace import workspace_id
    from services.auth.service import SERVICE_USER_ID, execution_principal
    from services.workspaces import active_config
    if envelope is None:
        raise PermissionError("delivery has no execution authorization")
    with bind_execution(envelope), SessionLocal() as db:
        p = execution_principal()
        config = active_config(db, db.get(Workspace, workspace_id()))
        if p.read_only or not p.at_least("operator") or audience not in p.audiences:
            raise PermissionError("delivery actor no longer has permission")
        if audience not in {a["id"] for a in config.body["audiences"]}:
            raise PermissionError("delivery audience is unavailable")
        if p.user_id == SERVICE_USER_ID and (not config.body["publication"]["scheduled_publication"] or config.body["publication"]["review_required"]):
            raise PermissionError("automatic delivery requires the active publication policy")


def enqueue(db, *, namespace: str, insight_id: str, revision: int, audience: str,
            channel: str, title: str, body: str, data: dict, alert_id: str | None = None,
            due_at=None) -> str | None:
    if namespace.startswith("replay:"):
        return None
    if channel == "inbox":
        raise ValueError("Inbox must commit in the publication transaction")
    if channel not in ("email", "slack", "webhook"):
        raise ValueError(f"unsupported delivery channel {channel}")
    from infra.jobs.execution import capture_execution
    from services.evidence import store as evidence
    from services.insights.products.alert import audience_presentation, render
    insight = _published(db, insight_id, revision)
    execution = capture_execution()
    _authorize_execution(execution, audience)
    # The transport receives the shared artifact, never caller-supplied prose,
    # arbitrary metadata or private chat provenance.
    title, body = render(insight, audience, evidence.get_many(db, insight.evidence_ids), presentation=audience_presentation(db, audience))
    key = sha256([namespace, insight_id, revision, audience, channel])
    db.execute(insert(DeliveryIntent).values(
        id=new_id("delivery"), key=key, alert_id=alert_id, namespace=namespace, channel=channel,
        audience=audience, payload={"title": title, "body": body, "data": {"insight_id": insight_id, "revision": revision}},
        insight_id=insight_id, revision=revision, execution=execution, due_at=due_at or now(),
    ).on_conflict_do_nothing(index_elements=["key"]))
    return key


def dispatch(limit: int = 50) -> dict:
    from services import delivery

    stats = {"sent": 0, "uncertain": 0, "cancelled": 0}
    for _ in range(limit):
        with SessionLocal() as db:
            row = db.execute(select(DeliveryIntent).where(
                DeliveryIntent.due_at <= now(),
                or_(DeliveryIntent.status.in_(("pending", "uncertain")),
                    (DeliveryIntent.status == "running") & (DeliveryIntent.lease_expires_at <= now())),
            ).order_by(DeliveryIntent.due_at).limit(1).with_for_update(skip_locked=True)).scalar_one_or_none()
            if row is None:
                break
            try:
                if row.namespace.startswith("replay:"):
                    raise PermissionError("replay cannot deliver externally")
                _authorize_execution(row.execution, row.audience)
                _published(db, row.insight_id, row.revision)
            except (PermissionError, ValueError, PermanentJobError) as exc:
                row.status = "cancelled"
                row.error = f"delivery authorization rejected: {type(exc).__name__}"
                db.commit()
                stats["cancelled"] += 1
                continue
            token = new_id("attempt")
            row.status, row.attempt_token = "running", token
            row.attempts += 1
            row.lease_expires_at = now() + timedelta(seconds=120)
            rid, key, channel, audience, payload = row.id, row.key, row.channel, row.audience, dict(row.payload)
            db.commit()
        error = None
        try:
            if channel == "webhook":
                ok = delivery.webhook_send(audience, {**payload, "idempotency_key": key})
            else:
                ok = delivery.apprise_send(audience, payload["title"], payload["body"], channel=channel)
        except Exception as exc:  # noqa: BLE001 - uncertain delivery must remain retryable
            ok, error = False, type(exc).__name__
        with SessionLocal() as db:
            row = db.execute(select(DeliveryIntent).where(DeliveryIntent.id == rid)
                             .with_for_update()).scalar_one()
            if row.attempt_token != token or row.status == "cancelled":
                continue
            row.status = "sent" if ok else "uncertain"
            row.sent_at = now() if ok else None
            row.error = None if ok else (error or "transport returned no acknowledgement; may be unconfigured")
            row.due_at = now() + timedelta(seconds=min(3600, 30 * 2 ** min(row.attempts, 7)))
            db.commit()
            stats[row.status] += 1
    return stats
