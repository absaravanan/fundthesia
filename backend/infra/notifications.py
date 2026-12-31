"""Notifications (P6): the Inbox for things agents and the platform want people to know.

Producers:
* agents, through the ``notify_user`` tool (tools/notify_tools.py)
* Scheduler v2 runs (summary / failure per the schedule's ``notify`` config)
* the platform watchdog (quiet sources, failing schedules and connections)
* pipelines, by calling ``notify(...)`` directly

A notification has a markdown ``body`` and an optional structured ``data``
payload the Inbox renders as an insight card:

    {"metrics": [{"label": "New papers", "value": 42, "delta": "+12%", "unit": ""}],
     "links":   [{"label": "Paper", "url": "https://..."}],
     "items":   [{"title": "...", "url": "...", "note": "..."}],
     "table":   {"columns": ["Lab", "Roles"], "rows": [["Anthropic", 312]]},
     "tags":    ["frontier"]}
"""

from __future__ import annotations

import contextvars
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.base import SessionLocal
from db.platform_models import Notification, NotificationReceipt
from infra.workspace import current_scope

KINDS = ("message", "insight", "alert", "digest", "report", "failure")
SEVERITIES = ("info", "success", "warning", "critical")
ALL_USERS = "all"
ADMINS = "admins"

# Set by Scheduler v2 around a run, so notify_user calls are attributed to the
# schedule and reach its audience: {"schedule_id", "run_id", "schedule_name",
# "audience", "user_id"}.
notification_context: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "fi_notification_context", default=None
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _clean_data(data: dict[str, Any] | None) -> dict[str, Any]:
    """Keep the payload small and in the shapes the Inbox renders."""
    data = dict(data or {})
    out: dict[str, Any] = {}
    metrics = [
        {k: m.get(k) for k in ("label", "value", "delta", "unit", "trend") if m.get(k) is not None}
        for m in (data.get("metrics") or [])
        if isinstance(m, dict) and m.get("label") is not None
    ]
    if metrics:
        out["metrics"] = metrics[:12]
    links = [
        {"label": str(link.get("label") or link.get("url")), "url": str(link["url"])}
        for link in (data.get("links") or [])
        if isinstance(link, dict) and str(link.get("url", "")).startswith(("http://", "https://", "/", "#"))
    ]
    if links:
        out["links"] = links[:20]
    items = [
        {k: str(i[k]) for k in ("title", "url", "note") if i.get(k) is not None}
        for i in (data.get("items") or [])
        if isinstance(i, dict) and i.get("title")
    ]
    if items:
        out["items"] = items[:50]
    table = data.get("table")
    if isinstance(table, dict) and isinstance(table.get("columns"), list) and isinstance(table.get("rows"), list):
        out["table"] = {"columns": [str(c) for c in table["columns"]][:12], "rows": [list(r)[:12] for r in table["rows"][:100]]}
    tags = [str(t) for t in (data.get("tags") or []) if t]
    if tags:
        out["tags"] = tags[:10]
    for key, value in data.items():  # anything else is kept under "extra" for drill-down
        if key not in out and key not in ("metrics", "links", "items", "table", "tags"):
            out.setdefault("extra", {})[key] = value
    return out


def notify(
    title: str,
    body: str = "",
    *,
    kind: str = "message",
    severity: str = "info",
    data: dict[str, Any] | None = None,
    user_id: str | None = None,
    audience: str | None = None,
    workspace_id: str | None = None,
    source_kind: str = "system",
    source_ref: str | None = None,
    source_name: str | None = None,
    agent_id: str | None = None,
    schedule_id: str | None = None,
    run_id: str | None = None,
    conversation_id: str | None = None,
    dedupe_key: str | None = None,
    db: Session | None = None,
) -> str | None:
    """Create a notification. With ``dedupe_key``, a repeat is ignored (returns None)."""
    selected_workspace = current_scope().workspace_id
    if workspace_id is not None and workspace_id != selected_workspace:
        raise PermissionError("notification belongs to another workspace")
    workspace_id = selected_workspace
    kind = kind if kind in KINDS else "message"
    severity = severity if severity in SEVERITIES else "info"
    title = (title or "").strip()[:500] or "(untitled)"
    nid = str(uuid.uuid4())
    owns = db is None
    db = db or SessionLocal()
    try:
        stmt = insert(Notification).values(
            notification_id=nid,
            kind=kind,
            severity=severity,
            title=title,
            body=(body or "")[:50000],
            data=_clean_data(data),
            source_kind=source_kind,
            source_ref=source_ref,
            source_name=source_name,
            agent_id=agent_id,
            schedule_id=schedule_id,
            run_id=run_id,
            conversation_id=conversation_id,
            user_id=user_id,
            audience=None if user_id else (audience or ALL_USERS),
            workspace_id=workspace_id,
            dedupe_key=dedupe_key,
            channels={"inbox": "delivered"},
            created_at=utcnow(),
        )
        if dedupe_key:
            stmt = stmt.on_conflict_do_nothing(index_elements=["dedupe_key"])
        res = db.execute(stmt.returning(Notification.notification_id))
        created = res.scalar()
        if owns:
            db.commit()
        else:
            db.flush()
        return created
    except Exception:
        if owns:
            db.rollback()
        raise
    finally:
        if owns:
            db.close()


# ---------------------------------------------------------------------------
# Feed queries
# ---------------------------------------------------------------------------


def audiences_for(*, is_admin: bool, extra: list[str] | None = None) -> list[str]:
    out = [ALL_USERS, *(extra or [])]
    if is_admin:
        out.append(ADMINS)
    return out


PRIVATE_FOLLOW_UP_BODY = "Open your private follow-up to review its current details."


def display_body():
    """Private follow-up prose belongs in its freshly authorized reader, not Inbox copies."""
    from db.investment_monitor_models import ResearchReviewItem
    item = ResearchReviewItem
    private_follow_up = exists(select(item.id).where(
        item.workspace_id == Notification.workspace_id,
        item.id == Notification.source_ref,
        item.visibility == "private",
        Notification.source_kind == "investment_review",
    ).correlate(Notification))
    return case((private_follow_up, PRIVATE_FOLLOW_UP_BODY), else_=Notification.body)


def _visible(user_id: str, audiences: list[str]):
    return or_(
        Notification.user_id == user_id,
        and_(Notification.user_id.is_(None), or_(Notification.audience.is_(None), Notification.audience.in_(audiences))),
    )


def list_feed(
    db: Session,
    *,
    user_id: str,
    audiences: list[str],
    status: str = "inbox",  # inbox | unread | archived | all
    kind: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    query = (
        db.query(Notification, NotificationReceipt, display_body())
        .outerjoin(
            NotificationReceipt,
            and_(
                NotificationReceipt.notification_id == Notification.notification_id,
                NotificationReceipt.user_id == user_id,
            ),
        )
        .filter(_visible(user_id, audiences))
        .filter(or_(Notification.expires_at.is_(None), Notification.expires_at > utcnow()))
    )
    if status == "archived":
        query = query.filter(NotificationReceipt.archived_at.isnot(None))
    elif status in ("inbox", "unread"):
        query = query.filter(or_(NotificationReceipt.archived_at.is_(None), NotificationReceipt.user_id.is_(None)))
        if status == "unread":
            query = query.filter(or_(NotificationReceipt.read_at.is_(None), NotificationReceipt.user_id.is_(None)))
    if kind:
        query = query.filter(Notification.kind == kind)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(Notification.title.ilike(like) | display_body().ilike(like))
    total = query.count()
    rows = (
        query.order_by(
            func.coalesce(NotificationReceipt.pinned, False).desc(),
            Notification.created_at.desc(),
            Notification.notification_id.desc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [serialize(n, r, body=body) for n, r, body in rows], total


def unread_count(db: Session, *, user_id: str, audiences: list[str]) -> int:
    return (
        db.query(func.count(Notification.notification_id))
        .outerjoin(
            NotificationReceipt,
            and_(
                NotificationReceipt.notification_id == Notification.notification_id,
                NotificationReceipt.user_id == user_id,
            ),
        )
        .filter(_visible(user_id, audiences))
        .filter(or_(Notification.expires_at.is_(None), Notification.expires_at > utcnow()))
        .filter(NotificationReceipt.read_at.is_(None), NotificationReceipt.archived_at.is_(None))
        .scalar()
        or 0
    )


def get_visible(db: Session, notification_id: str, *, user_id: str, audiences: list[str]):
    row = (
        db.query(Notification)
        .filter(Notification.notification_id == notification_id)
        .filter(_visible(user_id, audiences))
        .first()
    )
    return row


def update_receipt(
    db: Session,
    notification_id: str,
    *,
    user_id: str,
    read: bool | None = None,
    archived: bool | None = None,
    pinned: bool | None = None,
) -> NotificationReceipt:
    now = utcnow()
    values = {"notification_id": notification_id, "user_id": user_id, "pinned": bool(pinned)}
    changes = {}
    if read is not None:
        values["read_at"] = changes["read_at"] = now if read else None
    if archived is not None:
        values["archived_at"] = changes["archived_at"] = now if archived else None
        if archived:
            values["read_at"] = now
            changes["read_at"] = now if read is not None else func.coalesce(NotificationReceipt.read_at, now)
    if pinned is not None:
        changes["pinned"] = pinned
    statement = insert(NotificationReceipt).values(**values).on_conflict_do_update(
        index_elements=["workspace_id", "notification_id", "user_id"],
        set_=changes or {"pinned": NotificationReceipt.pinned}).returning(NotificationReceipt)
    receipt = db.execute(statement, execution_options={"populate_existing": True}).scalar_one()
    db.commit()
    return receipt


def mark_all_read(db: Session, *, user_id: str, audiences: list[str]) -> int:
    ids = [
        nid
        for (nid,) in db.query(Notification.notification_id)
        .outerjoin(
            NotificationReceipt,
            and_(
                NotificationReceipt.notification_id == Notification.notification_id,
                NotificationReceipt.user_id == user_id,
            ),
        )
        .filter(_visible(user_id, audiences), NotificationReceipt.read_at.is_(None))
        .all()
    ]
    now = utcnow()
    for nid in ids:
        db.execute(
            insert(NotificationReceipt)
            .values(notification_id=nid, user_id=user_id, read_at=now, pinned=False)
            .on_conflict_do_update(index_elements=["notification_id", "user_id"], set_={"read_at": now})
        )
    db.commit()
    return len(ids)


def serialize(n: Notification, r: NotificationReceipt | None = None, *, body: str | None = None) -> dict[str, Any]:
    return {
        "notification_id": n.notification_id,
        "kind": n.kind,
        "severity": n.severity,
        "title": n.title,
        "body": body if body is not None else n.body,
        "data": n.data or {},
        "source_kind": n.source_kind,
        "source_ref": n.source_ref,
        "source_name": n.source_name,
        "agent_id": n.agent_id,
        "schedule_id": n.schedule_id,
        "run_id": n.run_id,
        "conversation_id": n.conversation_id,
        "user_id": n.user_id,
        "audience": n.audience,
        "created_at": n.created_at.isoformat() if n.created_at else None,
        "read_at": r.read_at.isoformat() if r and r.read_at else None,
        "archived_at": r.archived_at.isoformat() if r and r.archived_at else None,
        "pinned": bool(r and r.pinned),
    }
