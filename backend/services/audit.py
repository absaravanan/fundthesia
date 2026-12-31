"""Hash-chained audit log (HARNESS §3.5 governance records).

Every row stores ``prev_hash`` and ``row_hash = sha256(prev_hash | canonical row)``;
``verify_chain`` recomputes the chain end to end. A Postgres advisory lock
serialises appends so ``seq`` has no gaps.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from db.config_models import AuditLog
from db.types import canonical_json, new_id, now, sha256
from infra.workspace import current_scope

_LOCK = 74_2026_15


def _row_payload(row: AuditLog) -> dict[str, Any]:
    payload = {
        "seq": row.seq, "ts": row.ts.isoformat() if row.ts else None, "actor": row.actor, "action": row.action,
        "surface": row.surface, "target": row.target, "detail": row.detail, "outcome": row.outcome,
    }
    if row.payload_version >= 2:
        payload.update(workspace_id=row.workspace_id, owner_id=row.owner_id, payload_version=row.payload_version)
    return payload


def record(db: Session, *, actor: str, action: str, target: str | None = None, detail: dict | None = None,
           surface: str = "internal", outcome: str = "ok") -> AuditLog:
    scope = current_scope()
    # Directory operations can create/modify a workspace independently of the
    # current research context. These service callers have already authorized
    # the target; mark only this newly appended row for the scope guard.
    selected = (detail or {}).get("workspace_id") if action.startswith("workspace.") else scope.workspace_id
    selected = selected or scope.workspace_id
    db.execute(text("select pg_advisory_xact_lock(:k)"), {"k": int(sha256("audit:" + selected)[:15], 16)})
    last = db.connection().execute(select(AuditLog.seq, AuditLog.row_hash).where(AuditLog.workspace_id == selected)
                                   .order_by(AuditLog.seq.desc()).limit(1)).first()
    owner = scope.user_id
    if owner is None:
        import re
        match = re.search(r"(?:^user:|@user:)(.+)$", actor)
        owner = match.group(1) if match else None
    # These actions carry only their service-selected resource identifiers and
    # revision/grant metadata. Tool arguments and other working records stay private.
    if action.startswith(("workspace.", "config.", "insight.")):
        owner = None
    row = AuditLog(
        id=new_id("aud"), workspace_id=selected, owner_id=owner, payload_version=2, seq=(last.seq + 1) if last else 1, ts=now(), actor=actor, action=action,
        surface=surface, target=target, detail=detail or {}, outcome=outcome,
        prev_hash=last.row_hash if last else "",
    )
    row.row_hash = sha256(row.prev_hash + "|" + canonical_json(_row_payload(row)))
    db.info.setdefault("directory_audits", set()).add(row.id)
    db.add(row)
    db.flush()
    return row


def verify_chain(db: Session) -> tuple[bool, int | None]:
    """Returns (ok, first_bad_seq)."""
    prev = ""
    # The verifier reads private payloads internally but returns only integrity
    # and the bad sequence number. It never returns private audit contents.
    rows = db.connection().execute(select(AuditLog.__table__).where(AuditLog.workspace_id == current_scope().workspace_id)
                                   .order_by(AuditLog.seq)).mappings()
    for fields in rows:
        row = SimpleNamespace(**fields)
        if row.prev_hash != prev or row.row_hash != sha256(prev + "|" + canonical_json(_row_payload(row))):
            return False, row.seq
        prev = row.row_hash
    return True, None


def count(db: Session, action: str | None = None) -> int:
    q = select(func.count()).select_from(AuditLog)
    if action:
        q = q.where(AuditLog.action == action)
    return db.execute(q).scalar_one()
