"""Transactional source-change markers; private identifiers stay owner scoped."""
from sqlalchemy import select

from db.investment_monitor_models import InvestmentEvent
from db.types import new_id, now


def emit(db, topic, row, *, owner_id=None, visibility=None):
    existing = db.scalar(select(InvestmentEvent).where(InvestmentEvent.topic == topic, InvestmentEvent.source_id == row.id))
    if existing:
        return existing
    event = InvestmentEvent(id=new_id("iev"), topic=topic, source_id=row.id, owner_id=owner_id if owner_id is not None else getattr(row, "owner_id", None),
        visibility=visibility or getattr(row, "visibility", "workspace"), recorded_at=getattr(row, "recorded_at", None) or now())
    db.add(event)
    db.flush()
    return event


CONSUMER_VERSION = 'investment-monitor-inputs/v1'
# Result markers must never trigger another monitoring pass themselves.
MONITOR_INPUT_TOPICS = ('metric_observation', 'event_observation', 'portfolio.snapshot_accepted',
                        'expectation.revised', 'thesis.revised', 'thesis.published')


def consume_monitor_inputs(db, monitor, cutoff, *, version=CONSUMER_VERSION):
    """A receipt belongs to one monitor/version, not a global acknowledgement.

    The caller holds the monitor parent lock and commits receipts with the saved
    evaluation. A failed transaction leaves both uncommitted. Other monitors can
    still consume the same event; private receipt visibility follows the monitor.
    """
    from db.investment_monitor_models import InvestmentEventReceipt
    seen = select(InvestmentEventReceipt.event_id).where(InvestmentEventReceipt.monitor_id == monitor.id,
        InvestmentEventReceipt.consumer_version == version)
    query = select(InvestmentEvent).where(InvestmentEvent.recorded_at <= cutoff,
        InvestmentEvent.topic.in_(MONITOR_INPUT_TOPICS), InvestmentEvent.id.not_in(seen))
    if monitor.visibility == 'workspace':
        query = query.where(InvestmentEvent.visibility == 'workspace')
    # WorkspaceSession narrows personal reads to shared and executing-owner rows.
    for marker in db.scalars(query.order_by(InvestmentEvent.recorded_at, InvestmentEvent.id).limit(500)):
        receipt = InvestmentEventReceipt(id=new_id('ier'), event_id=marker.id, monitor_id=monitor.id,
            consumer_version=version, processed_at=now(), owner_id=monitor.owner_id, visibility=monitor.visibility)
        db.info.setdefault("investment_event_receipts", set()).add(receipt.id)
        db.add(receipt)
    db.flush()
