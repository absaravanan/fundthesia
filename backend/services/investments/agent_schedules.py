"""Explicit owner-bound recurring supervisor reviews on the existing scheduler."""
from typing import Literal

from pydantic import Field
from sqlalchemy import func, or_, select

from db.base import SessionLocal
from db.chat_models import ChatMessage, Conversation
from db.types import now, sha256
from services.agents_v2.tools.base import Req
from services.investments.chat_context import PortfolioContext, resolve


class AgentReviewInput(Req):
    prompt_template: str = Field(min_length=10, max_length=8000)
    fund_id: str = Field(min_length=1, max_length=200)
    budget_usd: float = Field(default=0.6, gt=0, le=2)
    trigger_topics: list[Literal['portfolio.snapshot_accepted', 'monitor.evaluated']] = Field(default_factory=list, max_length=2)


def select_events(db, schedule, body):
    """Filter committed domain events before paying for an agent run.

    Context messages reserve immutable IDs with the owned chat. A failed run
    retries that same chat; a later fire cannot consume its events again.
    """
    from db.investment_models import PortfolioSnapshot
    from db.investment_monitor_models import InvestmentEvent, MonitorDefinition, MonitorEvaluation
    from db.platform_models import Schedule
    parent = db.get(Schedule, schedule['schedule_id'], with_for_update=True)
    if parent is None or parent.max_concurrency != 1:
        raise ValueError('Event-triggered supervisor schedules require max_concurrency=1')
    reserved = select(func.jsonb_array_elements_text(ChatMessage.result['trigger_event_ids'])).where(
        ChatMessage.role == 'context', ChatMessage.result['agent_schedule_id'].astext == parent.schedule_id)
    markers = db.scalars(select(InvestmentEvent).where(
        InvestmentEvent.topic.in_(body.trigger_topics), InvestmentEvent.recorded_at >= parent.created_at,
        InvestmentEvent.recorded_at <= now(),
        InvestmentEvent.id.not_in(reserved)).order_by(InvestmentEvent.recorded_at, InvestmentEvent.id))
    selected = []
    for event in markers:
        if event.topic == 'portfolio.snapshot_accepted':
            source = db.get(PortfolioSnapshot, event.source_id)
        else:
            evaluation = db.get(MonitorEvaluation, event.source_id)
            source = db.get(MonitorDefinition, evaluation.monitor_id) if evaluation else None
        if source is not None and source.fund_id == body.fund_id:
            selected.append({'id': event.id, 'topic': event.topic, 'source_id': event.source_id})
        if len(selected) == 50:
            break
    return selected


def validate(target, args):
    from services.agents_v2 import spec
    from services.workspaces.capabilities import require_tool
    from services.workspaces.runtime import resolve as runtime
    body = AgentReviewInput.model_validate(args)
    require_tool('portfolio')
    with SessionLocal() as db:
        configured = runtime(db)
        if target != configured.default_agent:
            raise ValueError('Recurring portfolio work must use the configured supervisor')
        supervisor = spec.load(target, configured.default_pack)
        if not supervisor.subagents:
            raise ValueError('The configured supervisor has no specialists')
        resolve(db, PortfolioContext(fund_id=body.fund_id))
    return body


def usage(db, result):
    from db.llm_models import LLMCall
    identifier = result.get('run_id')
    if not identifier:
        return {'cost_usd': None, 'tokens_in': None, 'tokens_out': None}
    cost, tokens_in, tokens_out = db.execute(select(
        func.coalesce(func.sum(LLMCall.cost_usd), 0),
        func.coalesce(func.sum(LLMCall.input_tokens), 0),
        func.coalesce(func.sum(LLMCall.output_tokens), 0)).where(or_(
            LLMCall.run_id == identifier, LLMCall.run_id.startswith(identifier + ':', autoescape=True)))).one()
    return {'cost_usd': float(cost), 'tokens_in': int(tokens_in), 'tokens_out': int(tokens_out)}


async def execute(schedule, run):
    from infra.workspace import current_scope
    from services.agents_v2.runner import run_agent
    from services.auth.service import execution_principal
    from services.workspaces.runtime import default_pack
    principal = execution_principal()
    if principal.user_id != schedule.get('owner_user_id') or current_scope().user_id != principal.user_id:
        raise PermissionError('Scheduled supervisor review must execute as its authorized owner')
    body = validate(schedule['target'], schedule.get('target_args') or {})
    cid = 'chat_schedule_' + sha256([schedule['schedule_id'], run['run_id']])[:24]
    with SessionLocal() as db:
        context = resolve(db, PortfolioContext(fund_id=body.fund_id))
        chat = db.get(Conversation, cid)
        if chat is None:
            triggers = select_events(db, schedule, body) if body.trigger_topics else []
            if body.trigger_topics and not triggers:
                return {'summary': 'No new permitted events for the selected fund', 'skipped': True,
                    'trigger_event_ids': [], 'cost_usd': 0, 'tokens_in': 0, 'tokens_out': 0}
            chat = Conversation(id=cid, user_id=principal.user_id,
                title='Scheduled portfolio review', audience=principal.audiences[0],
                agent_id=f'{default_pack()}/{schedule["target"]}')
            db.add(chat)
            db.flush()
            db.add(ChatMessage(id='msg_schedule_context_'+sha256(cid)[:24], conversation_id=cid,
                role='context', content='Selected portfolio context', result={'portfolio_context': context,
                    'agent_schedule_id': schedule['schedule_id'], 'trigger_event_ids': [event['id'] for event in triggers],
                    'trigger_events': triggers}))
            db.add(ChatMessage(id='msg_schedule_user_'+sha256(cid)[:24], conversation_id=cid,
                role='user', content=body.prompt_template))
            db.flush()
        trigger_context = db.get(ChatMessage, 'msg_schedule_context_'+sha256(cid)[:24])
        trigger_data = trigger_context.result or {}
        previous = db.scalar(select(ChatMessage).where(ChatMessage.conversation_id == cid,
            ChatMessage.role == 'assistant').order_by(ChatMessage.created_at.desc()).limit(1))
        if previous:
            return {'summary': 'Scheduled review already retained', 'conversation_id': cid,
                'awaiting_approval': bool((previous.result or {}).get('interrupt')),
                'agent_run_id': (previous.result or {}).get('run_id'),
                'trigger_event_ids': trigger_data.get('trigger_event_ids', []), **usage(db, previous.result or {})}
        db.commit()
    result = await run_agent(schedule['target'], 'Explicit selected fund context: '+str(context)+
        '\nCommitted triggering events: '+str(trigger_data.get('trigger_events', []))+'\n'+body.prompt_template,
        principal=principal, pack=default_pack(), thread_id=cid, budget_usd=body.budget_usd, automatic=True)
    with SessionLocal() as db:
        # Recheck current authority before retaining a model result.
        execution_principal()
        mid = 'msg_schedule_result_'+sha256(cid)[:24]
        if db.get(ChatMessage, mid) is None:
            db.add(ChatMessage(id=mid, conversation_id=cid, role='assistant', content=result.get('answer') or '', result=result))
        accounting = usage(db, result)
        db.get(Conversation, cid).updated_at = now()
        db.commit()
    return {'summary': 'Portfolio review awaits input/approval' if result.get('interrupt') else 'Portfolio review response retained',
        'conversation_id': cid, 'agent_run_id': result.get('run_id'), **accounting, 'awaiting_approval': bool(result.get('interrupt')), 'abstained': result.get('abstained'),
        'trigger_event_ids': trigger_data.get('trigger_event_ids', []),
        'artifacts': [{'kind': 'conversation', 'url': f'/intel/ask/{cid}'}]}
