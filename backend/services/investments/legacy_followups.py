"""Explicit handoff from legacy finding watches to accountable human research."""
from fastapi import HTTPException
from sqlalchemy import select

from db.insight_models import FollowUp
from db.investment_monitor_models import ResearchReviewItem
from db.types import canonical_json, new_id, now, sha256
from services.insights.watch_history import watches_at
from services.investments import access, metrics, reviews, workqueue

QUALIFICATION = ('Legacy finding match. Watch statuses and keyword criteria are not validated financial conditions. '
    'The assignment preserves selected watch context; it does not create a structured monitor, confirm evidence or change the original watch.')


def snapshot(row):
    payload = reviews.json_value({key: getattr(row, key) for key in ('id', 'kind', 'text', 'rule', 'entities', 'owner',
        'status', 'due_at', 'insight_id', 'matched_insight_id', 'created_at', 'closed_at', 'reopened_at')})
    if len(canonical_json(payload)) > 40000:
        raise HTTPException(422, 'Legacy watch context exceeds the bounded assignment capture; shorten the watch before assigning')
    return {'source': payload, 'source_revision': sha256(payload), 'qualification': QUALIFICATION}


def selected(db, identifier, cutoff=None):
    rows, unknown = watches_at(db, cutoff, status='all', watch_id=identifier, limit=1)
    if not rows:
        raise HTTPException(404, 'Legacy follow-up is unavailable or has no retained state at this cutoff')
    return snapshot(rows[0])


def assign(db, identifier, body, principal):
    access.writer(db, principal, capability_path='/intel/watch', role='operator' if body.visibility == 'workspace' else 'analyst')
    access.writer(db, principal)
    source = db.scalar(select(FollowUp).where(FollowUp.id == identifier).with_for_update())
    if source is None:
        raise HTTPException(404, 'Legacy follow-up is unavailable')
    if source.owner is not None and (source.owner != principal.user_id or body.visibility != 'private'):
        raise HTTPException(422, 'A personal watch can only create its owner’s private research review')
    old, digest = metrics.retry(db, ResearchReviewItem, body, principal)
    if old:
        if not old.legacy_follow_up or old.legacy_follow_up['source']['id'] != identifier:
            raise HTTPException(409, 'This request key belongs to another research review')
        return workqueue.project(db, old)
    frozen = snapshot(source)
    if frozen['source_revision'] != body.expected_source_revision:
        raise HTTPException(409, 'The legacy watch changed; reload its selected context before assigning')
    access.node(db, body.fund_id, 'fund')
    workqueue.assert_assignee(db, body.assignee_id, body.visibility, principal)
    generation = 'legacy-watch:' + sha256([identifier, frozen['source_revision'], body.fund_id, body.visibility, principal.user_id])
    if db.scalar(select(ResearchReviewItem.id).where(ResearchReviewItem.generation_key == generation).limit(1)):
        raise HTTPException(409, 'This selected watch revision already has a research review for this fund and audience')
    row = ResearchReviewItem(id=new_id('rri'), fund_id=body.fund_id, title=('Review finding match: ' + source.text)[:200],
        description=body.rationale + '\n\n' + QUALIFICATION, assignee_id=body.assignee_id, due_at=body.due_at,
        priority=body.priority, source_kind='legacy_follow_up', legacy_follow_up=frozen,
        finding_id=None, published_review_id=None, occurrence_id=None, monitor_id=None, evidence_ids=[],
        owner_id=principal.user_id, visibility=body.visibility, generation_key=generation, recorded_at=now(),
        idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, 'investment_review_items')
    workqueue.notify_assignment(db, row)
    return workqueue.project(db, row)
