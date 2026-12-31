"""Idempotency ledgers (TrendRadar RC25): ``alert_sends UNIQUE(story, audience, rule, period)`` and
``digest_runs UNIQUE(date, digest_key)``. ``claim_*`` returns False if the slot was already taken."""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.types import new_id, now
from db.workflow_models import AlertSend, DigestRun


def claim_alert(db: Session, *, story_id: str, audience: str, rule: str, period: str, insight_id: str | None = None,
                channel: str = "inbox", status: str = "sent", namespace: str = "live:frontier", revision: int = 1) -> bool:
    res = db.execute(
        insert(AlertSend).values(id=new_id("as"), story_id=story_id, audience=audience, rule=rule, period=period,
                                 insight_id=insight_id or story_id, namespace=namespace, revision=revision, channel=channel, status=status, sent_at=now())
        .on_conflict_do_nothing(constraint="uq_alert_sends")
        .returning(AlertSend.id)
    )
    return res.scalar() is not None


def claim_digest(db: Session, *, date: str, digest_key: str, product_id: str | None = None) -> bool:
    res = db.execute(
        insert(DigestRun).values(id=new_id("dr"), date=date, digest_key=digest_key, product_id=product_id,
                                 created_at=now())
        .on_conflict_do_nothing(constraint="uq_digest_runs")
        .returning(DigestRun.id)
    )
    return res.scalar() is not None
