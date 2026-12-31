"""Permission-bound research presentation over existing domain objects."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from db.background_models import BackgroundTask
from db.base import SessionLocal
from services.auth import Principal, current_principal

router = APIRouter(prefix='/intel', tags=['intel'])


@router.get('/navigation-summary')
def navigation_summary(p: Principal = Depends(current_principal)):
    from api.publication import drafts
    from db.chat_models import ChatTurn, Conversation
    from db.platform_models import Schedule, ScheduleRun
    with SessionLocal() as db:
        active = db.scalar(select(func.count()).select_from(BackgroundTask).where(
            BackgroundTask.user_id == p.user_id,
            BackgroundTask.parent_task_id.is_(None),
            BackgroundTask.status.in_(('queued', 'running', 'cancel_requested'))))
        active += db.scalar(select(func.count()).select_from(ChatTurn).join(Conversation,
            Conversation.id == ChatTurn.conversation_id).where(Conversation.user_id == p.user_id,
                Conversation.archived_at.is_(None), ChatTurn.status == 'running'))
        active += db.scalar(select(func.count()).select_from(ScheduleRun).join(Schedule,
            Schedule.schedule_id == ScheduleRun.schedule_id).where(Schedule.owner_user_id == p.user_id,
                Schedule.target_kind == 'agent', ScheduleRun.status.in_(('queued', 'running', 'retrying', 'cancel_requested'))))
    # Reuse the actual review endpoint projection and its selected-draft policy.
    reviews = drafts(review=True, p=p) if p.at_least('operator') else []
    return {'active_tasks': active, 'review_drafts': len(reviews), 'review_drafts_more': len(reviews) == 100}


@router.get('/monitoring-summary')
def monitoring_summary(as_of: str | None = None, p: Principal = Depends(current_principal)):
    from api.intel.watch import watches
    from services.workspaces.runtime import resolved_settings
    page = watches(status=None, as_of=as_of, watch_id=None, with_history=True, p=p)
    items = []
    for row in page['items']:
        matching = row['kind'] in ('rule', 'watch', 'insight')
        items.append({'id': row['id'], 'type': 'finding_match' if matching else 'follow_up', 'title': row['text'],
            'definition': row['rule'] or {}, 'lifecycle': 'archived' if row['status'] == 'closed' else 'active' if row['status'] == 'open' else 'resolved',
            'result': ('Match found' if row['status'] == 'confirmed' else 'Contradicting match' if row['status'] == 'refuted' else 'No recorded match') if matching else row['status'],
            'privacy': 'private' if row['owner'] else 'workspace', 'last_check': None, 'next_check': None,
            'timing_note': 'Check execution time is not recorded here. Monitor creation does not start collection or delivery.',
            'due_at': row['due_at'], 'evidence': row['matched'],
            'url': '/intel/watch?view=findings&watch_id=' + row['id']})
    with SessionLocal() as db:
        settings = resolved_settings(db, allow_archived=True)
        portfolio = any(view['capability'] == 'portfolio' and view.get('enabled', True) for view in settings['views'])
    conditions = []
    if portfolio:
        from api.intel.investment_monitoring import monitors
        conditions = monitors(fund_id=None, as_of=as_of, limit=500, before=None, paged=False,
            cursor=None, current_only=True, include_history=False, p=p)
        for row in conditions:
            latest = row.get('latest_evaluation') or {}
            items.append({'id': row['id'], 'type': 'structured_condition', 'title': row['title'],
                'definition': row.get('description') or row.get('condition'), 'lifecycle': row['state'],
                'result': latest.get('result') or ('Evaluation unavailable under current source access' if row.get('latest_evaluation_unavailable') else 'Not evaluated'), 'privacy': row['visibility'],
                'last_check': latest.get('recorded_at'), 'next_check': None,
                'cadence_due_at': (row.get('schedule') or {}).get('cadence_due_at'),
                'timing_note': 'Cadence is a target; the next worker check is not guaranteed.',
                'evidence': latest.get('evidence_ids') or [],
                'due_at': row.get('due_at'), 'url': '/intel/watch?view=conditions&monitor_id=' + row['id']})
    return {'items': items, 'structured_enabled': portfolio, 'history_unavailable': page['history_unavailable'],
        'bounded': len(page['items']) == 500 or len(conditions) == 500,
        'qualification': 'Presentation adapters retain original evaluators, histories and permissions. Matches are not confirmed conditions.'}


@router.get('/investigation-progress')
def investigation_progress(thread_id: str | None = Query(default=None, max_length=200),
        as_of: str | None = None, limit: int = Query(default=51, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=10000), p: Principal = Depends(current_principal)):
    from api.common import parse_as_of
    from services.chat.progress import summaries
    with SessionLocal() as db:
        return {'items': summaries(db, p, parse_as_of(as_of), historical=as_of is not None,
            thread_id=thread_id, limit=limit, offset=offset),
            'qualification': 'Native execution states are preserved. Historical in-progress states use saved start/end timestamps; execution details retain their own history.'}


@router.get('/journey-baseline')
def journey_baseline(as_of: str | None = None, p: Principal = Depends(current_principal)):
    from api.common import parse_as_of
    from db.chat_models import ChatMessage, Conversation
    from db.insight_models import Insight
    from db.publication_models import InsightDraft
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        contexts = select(Conversation.id).join(ChatMessage, ChatMessage.conversation_id == Conversation.id).where(
            Conversation.user_id == p.user_id, Conversation.created_at <= at,
            ChatMessage.created_at <= at, ChatMessage.role == 'context',
            ChatMessage.result.has_key('research_context')).distinct()
        drafts = select(InsightDraft.id).where(InsightDraft.owner_id == p.user_id,
            InsightDraft.created_at <= at, InsightDraft.origin_conversation_id.in_(contexts))
        published = select(func.count()).select_from(InsightDraft).join(Insight,
            Insight.id == InsightDraft.published_insight_id).where(InsightDraft.id.in_(drafts), Insight.available_at <= at)
        return {'as_of': at.isoformat(), 'scope': 'Your own workspace investigations only',
            'contextual_investigations': db.scalar(select(func.count()).select_from(contexts.subquery())),
            'saved_finding_drafts_from_context': db.scalar(select(func.count()).select_from(drafts.subquery())),
            'published_selected_findings': db.scalar(published),
            'time_to_understand': None, 'evidence_inspection': None, 'action_predictability': None,
            'privacy_understanding': None, 'monitor_semantics_understanding': None,
            'numeric_targets': None,
            'qualification': 'Derived workflow counts are a baseline, not evidence of research value or comprehension. '
                'Time to understanding, evidence inspection and the three comprehension measures need observed usability sessions. '
                'No numeric target is set before those measurements. Saved reports and investment revisions have separate lifecycles and are not counted as finding drafts.'}
