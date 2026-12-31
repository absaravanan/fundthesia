"""Reuse only the exact context already retained by this report and its origin."""
from datetime import timedelta

from sqlalchemy import select

from db.insight_models import Product
from db.workflow_models import WorkflowRun
from db.workflow_privacy import workflow_is_private
from services.evidence.store import get_many, make_id
from services.workflow.clock import Clock, parse_dt


def retained_context(db, source, *, original_ids, cited_targets, clock):
    stored = (source.sections or {}).get('pack', {}).get('report_context')
    if not isinstance(stored, dict) or stored.get('evidence_id') not in cited_targets:
        return None
    eid = stored['evidence_id']
    evidence = get_many(db, [eid]).get(eid) if eid in original_ids else None
    expected = {k: v for k, v in stored.items() if k != 'evidence_id'}
    if (evidence is None or evidence.kind != 'feature' or evidence.producer != 'code:report-context/v2'
            or evidence.source_item_id is not None or evidence.value != expected
            or evidence.available_at != clock.as_of or evidence.visibility != 'workspace'):
        raise ValueError('Original report context is unavailable, altered or outside its cutoff')
    span = (evidence.span_start, evidence.span_end) if evidence.span_start is not None else None
    if make_id(evidence.kind, evidence.value, evidence.source_item_id, span, evidence.producer,
            evidence.inputs or [], unit=evidence.unit, snapshot=evidence.meta or {},
            visibility=evidence.visibility) != eid:
        raise ValueError('Original report context content identity changed')
    for run_id in (source.run_id, evidence.run_id):
        run = db.get(WorkflowRun, run_id) if run_id else None
        if (run is None or workflow_is_private(db, run_id)
                or Clock.from_dict(run.clock).to_dict() != clock.to_dict()):
            raise ValueError('Original context and repair must share the complete frozen clock')
    days = expected.get('days')
    if (not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 366
            or expected.get('clock_mode') != clock.mode
            or parse_dt(expected.get('period_end')) != clock.as_of
            or parse_dt(expected.get('period_start')) != clock.as_of - timedelta(days=days)
            or source.period != clock.as_of.date().isoformat()):
        raise ValueError('Original report context period does not bind')
    # The feature predates audience fields. Bind those through the originating
    # report, not inferred fields or a newly generated context object.
    origins = db.scalars(select(Product).where(Product.run_id == evidence.run_id,
        Product.namespace == source.namespace, Product.audience == source.audience,
        Product.period == source.period, Product.language == source.language))
    if not any((p.sections or {}).get('pack', {}).get('report_context') == stored
            and eid in (p.evidence_ids or []) for p in origins):
        raise ValueError('Original report context audience/namespace lineage unavailable')
    return evidence
