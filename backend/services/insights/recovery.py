"""Exact unchanged-finding recovery; never rewrite the original finding's origin."""
from sqlalchemy import select

from db.insight_models import Story, SuppressionLog
from db.platform_models import SourceItem
from db.types import sha256
from services.evidence.snapshots import as_of
from services.evidence.store import get_many
from services.insights import suppress
from services.verify.ledger import insight_payload, payload_matches
from services.workflow.clock import parse_dt

RULE = 'recovery:unchanged_finding'
OPERATIONAL = {'provider_account_blocked', 'provider_in_flight_budget_exhausted'}


def stable_payload(ins):
    payload = insight_payload(ins)
    payload['features'] = dict(payload.get('features') or {})
    payload['features'].pop('audience_selection', None)
    return sha256(payload)


def evidence_binding(db, ins, clock, namespace):
    """All stored quotes must still bind to the same eligible immutable bytes."""
    story = db.get(Story, ins.story_id)
    if (ins.namespace != namespace or story is None or story.namespace != namespace
            or story.last_seen_at > clock.as_of or not ins.available_at or ins.available_at > clock.as_of
            or ins.status not in ('verified', 'caveated', 'published')
            or (ins.field_status or {}).get('claim') not in ('publishable', 'caveated')
            or not payload_matches(db, ins)):
        return None
    for key in ('research_decision', 'support_review'):
        call = ((ins.features or {}).get(key) or {}).get('call') or {}
        at = parse_dt(call.get('as_of'))
        if not call.get('call_id') or at is None or at > clock.as_of:
            return None
    evidence = get_many(db, ins.evidence_ids)
    if set(evidence) != set(ins.evidence_ids or []):
        return None
    bindings = {}
    for eid, ev in evidence.items():
        if ev.available_at is None or ev.available_at > clock.as_of:
            return None
        if ev.kind != 'quote':
            continue
        item = db.get(SourceItem, ev.source_item_id) if ev.source_item_id else None
        snapshot = as_of(db, item, clock) if item else None
        if (snapshot is None or not clock.visible(snapshot) or not isinstance(ev.value, str)
                or ev.value not in (snapshot.text or '')
                or (ev.meta or {}).get('source_content_hash') != snapshot.content_hash):
            return None
        bindings[eid] = {'source_id': snapshot.item_id, 'content_hash': snapshot.content_hash,
                         'text_digest': sha256(snapshot.text or ''), 'quote_digest': sha256(ev.value)}
    return bindings or None


def record_reuse(ctx, db, ins, draft, *, citations, takes):
    if (ins.claim.strip() != draft['claim'].strip() or ins.type != draft['type']
            or sorted(ins.entities or []) != sorted(draft.get('entities') or [])
            or set(ins.evidence_ids or []) != set(draft.get('evidence_ids') or [])
            or ins.citations != citations):
        return None
    binding = evidence_binding(db, ins, ctx.clock, ctx.namespace)
    assessment, review = draft.get('research_decision') or {}, draft.get('judge') or {}
    if binding is None or review.get('verdict') not in ('supported', 'qualified'):
        return None
    expected_status = 'caveated' if review['verdict'] == 'qualified' else 'publishable'
    if (ins.field_status or {}).get('claim') != expected_status:
        return None  # A changed qualification needs a new finding revision, not reuse.
    for value in (assessment, review):
        call = value.get('call') or {}
        if (not call.get('call_id') or call.get('run_id') != ctx.run_id
                or parse_dt(call.get('as_of')) != ctx.clock.as_of):
            return None
    return suppress.log(db, unit_kind='insight', unit_id=ins.id, step=ctx.step_id, rule=RULE,
        reason='Exact unchanged supported finding reused for fresh audience routing; origin retained', run_id=ctx.run_id,
        detail={'version': 'unchanged-recovery/v1', 'origin_run_id': ins.run_id, 'revision': ins.revision,
                'namespace': ctx.namespace, 'clock': ctx.clock.to_dict(), 'payload_digest': stable_payload(ins),
                'evidence': binding, 'assessment': assessment, 'review': review,
                'takes': takes, 'falsifier': draft.get('falsifier') or draft.get('output', {}).get('falsifier')})


def reuse_for(db, ins, run_id, clock, namespace):
    rows = db.scalars(select(SuppressionLog).where(SuppressionLog.run_id == run_id,
        SuppressionLog.unit_id == ins.id, SuppressionLog.rule == RULE).order_by(SuppressionLog.created_at.desc()))
    for row in rows:
        detail = row.detail or {}
        if (detail.get('namespace') != namespace or detail.get('clock') != clock.to_dict()
                or detail.get('origin_run_id') != ins.run_id or detail.get('revision') != ins.revision
                or detail.get('payload_digest') != stable_payload(ins)):
            continue
        review = detail.get('review') or {}
        if review.get('verdict') not in ('supported', 'qualified'):
            continue
        expected_status = 'caveated' if review['verdict'] == 'qualified' else 'publishable'
        if (ins.field_status or {}).get('claim') != expected_status:
            continue
        if any(not (value.get('call') or {}).get('call_id')
               or (value.get('call') or {}).get('run_id') != run_id
               or parse_dt((value.get('call') or {}).get('as_of')) != clock.as_of
               for value in (detail.get('assessment') or {}, review)):
            continue
        binding = evidence_binding(db, ins, clock, namespace)
        if binding and detail.get('evidence') == binding:
            return row
    return None
