"""Research-facing summaries; native execution identities and handlers stay intact."""
from fastapi import HTTPException
from sqlalchemy import select

from db.background_models import BackgroundTask
from db.chat_models import ChatMessage, ChatTurn, Conversation
from db.platform_models import Schedule, ScheduleRun

ACTIVE = ('queued', 'running', 'retrying', 'cancel_requested')


def stage(status, ended, cutoff, historical, started=None):
    if historical and (ended is None or ended > cutoff):
        return 'running' if started and started <= cutoff else 'queued'
    return status


def summaries(db, principal, cutoff, *, historical=False, thread_id=None, limit=51, offset=0):
    from api.conversations import message_dict
    from services.evidence.access import require_workflow_sources
    bound = limit + offset
    items = []
    tasks = select(BackgroundTask).where(BackgroundTask.user_id == principal.user_id,
        BackgroundTask.parent_task_id.is_(None), BackgroundTask.created_at <= cutoff)
    if thread_id:
        tasks = tasks.where(BackgroundTask.thread_id == thread_id)
    for row in db.scalars(tasks.order_by(BackgroundTask.created_at.desc(), BackgroundTask.id.desc()).limit(bound)):
        chat = db.get(Conversation, row.thread_id) if row.thread_id else None
        title = chat.title if chat and chat.user_id == principal.user_id and not chat.archived_at else 'Research investigation'
        outcome = (row.args or {}).get('question') or (row.args or {}).get('prompt') or (row.args or {}).get('brief')
        if title == 'Research investigation' and isinstance(outcome, str):
            title = outcome[:120]
        state = stage(row.status, row.ended_at, cutoff, historical, row.started_at)
        summary = row.summary if state not in ACTIVE else None
        try:
            require_workflow_sources(db, row.workflow_run_id)
        except HTTPException as exc:
            if exc.status_code not in (403, 404):
                raise
            summary = 'Supporting inputs are unavailable under current access. Open the task for details.'
        items.append({'id': row.id, 'execution_type': 'background_task', 'title': title,
            'requested_outcome': outcome[:400] if isinstance(outcome, str) else 'Complete the requested research and retain its result.',
            'status': state, 'investigation_status': state, 'summary': summary or ('Stopped before completing; open details.' if state in ('failed', 'timed_out') else None),
            'created_at': row.created_at, 'conversation_url': '/intel/ask/' + chat.id if chat and not chat.archived_at else None,
            'result_url': '/intel/tasks/' + row.id, 'cancel_path': '/system/tasks/' + row.id + '/cancel' if state in ACTIVE and not historical and not principal.read_only else None,
            'details': {'kind': row.kind, 'target': row.target, 'workflow_run_id': row.workflow_run_id}})
    turns = select(ChatTurn, Conversation).join(Conversation, Conversation.id == ChatTurn.conversation_id).where(
        Conversation.user_id == principal.user_id, Conversation.archived_at.is_(None), ChatTurn.created_at <= cutoff)
    if thread_id:
        turns = turns.where(ChatTurn.conversation_id == thread_id)
    for turn, chat in db.execute(turns.order_by(ChatTurn.created_at.desc(), ChatTurn.id.desc()).limit(bound)):
        state = stage(turn.status, turn.ended_at, cutoff, historical, turn.created_at)
        answer = None
        if state not in ACTIVE:
            answer = db.scalar(select(ChatMessage).where(ChatMessage.conversation_id == chat.id,
                ChatMessage.role == 'assistant', ChatMessage.result['turn_id'].astext == turn.id,
                ChatMessage.created_at <= cutoff).order_by(ChatMessage.created_at.desc()).limit(1))
        projected = message_dict(answer) if answer else {}
        result = projected.get('result') or {}
        display_state = 'awaiting_input' if result.get('interrupt') else 'partial' if result.get('abstained') or result.get('stopped') else state
        items.append({'id': turn.id, 'execution_type': 'conversation_turn', 'title': chat.title,
            'requested_outcome': 'Continue the private investigation with the configured supervisor.',
            'status': state, 'investigation_status': display_state, 'summary': ('The investigation stopped before producing a complete answer. Open the conversation to continue.' if result.get('stopped') else
                'A complete supported response is unavailable; inspect the conversation for missing inputs.' if result.get('abstained') else (projected.get('content') or '')[:600] or None),
            'created_at': turn.created_at, 'conversation_url': '/intel/ask/' + chat.id, 'result_url': '/intel/ask/' + chat.id,
            'cancel_path': '/conversations/' + chat.id + '/turns/' + turn.id + '/cancel' if state == 'running' and not historical and not principal.read_only else None,
            'details': {'kind': 'conversation', 'target': chat.agent_id}})
    schedules = select(ScheduleRun, Schedule).join(Schedule, Schedule.schedule_id == ScheduleRun.schedule_id).where(
        Schedule.owner_user_id == principal.user_id, Schedule.target_kind == 'agent', ScheduleRun.created_at <= cutoff)
    if thread_id:
        schedules = schedules.where(ScheduleRun.result['conversation_id'].astext == thread_id)
    for run, schedule in db.execute(schedules.order_by(ScheduleRun.created_at.desc(), ScheduleRun.run_id.desc()).limit(bound)):
        state = stage(run.status, run.finished_at, cutoff, historical, run.started_at)
        result = run.result or {} if state not in ACTIVE else {}
        chat = db.get(Conversation, result.get('conversation_id')) if result.get('conversation_id') else None
        cid = chat.id if chat and chat.user_id == principal.user_id and not chat.archived_at else None
        items.append({'id': run.run_id, 'execution_type': 'scheduled_review', 'title': schedule.name,
            'requested_outcome': str((schedule.target_args or {}).get('prompt_template') or 'Review the selected fund')[:400],
            'status': state, 'investigation_status': 'awaiting_input' if result.get('awaiting_approval') else 'partial' if result.get('abstained') else state,
            'summary': result.get('summary') or ('Stopped before completing; inspect the retained execution.' if state in ('failed', 'dead') else None),
            'created_at': run.created_at, 'conversation_url': '/intel/ask/' + cid if cid else None,
            'result_url': '/intel/ask/' + cid if cid else None,
            'cancel_path': '/system/schedules/runs/' + run.run_id + '/cancel' if state in ACTIVE and not historical and not principal.read_only and principal.at_least('operator') else None,
            'details': {'kind': 'schedule', 'schedule_id': schedule.schedule_id, 'target': schedule.target}})
    items.sort(key=lambda item: (item['created_at'], item['execution_type'], item['id']), reverse=True)
    return items[offset:offset + limit]
