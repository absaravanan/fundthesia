"""Manager-readable evidence for the exact frozen forecast captures on a finding."""
from fastapi import HTTPException
from sqlalchemy import or_, select

from db.forecast_evaluation_models import ForecastEvaluationCohort as Cohort
from db.forecast_evaluation_models import ForecastEvaluationProtocol as Protocol
from db.types import now
from services.auth.permissions import permissions
from services.evals import forecast, research
from services.investments import access, economic


def context(db, finding_id, fund_id, principal, cutoff):
    research.readable(db)
    access.node(db, fund_id, 'fund')
    economic.finding(db, finding_id, cutoff)
    if cutoff > now():
        raise HTTPException(422, 'Forecast context cannot use a future knowledge cutoff')
    query = select(Protocol).join(Cohort, Cohort.protocol_id == Protocol.id).where(
        Protocol.fund_id == fund_id, Protocol.recorded_at <= cutoff, Cohort.recorded_at <= cutoff,
        or_(Protocol.visibility == 'workspace', Protocol.owner_id == principal.user_id),
        or_(Cohort.visibility == 'workspace', Cohort.owner_id == principal.user_id),
        Cohort.inputs['forecasts'].contains([{'finding_id': finding_id}]))
    items = []
    for row in db.scalars(query.order_by(Protocol.recorded_at.desc(), Protocol.id.desc()).limit(20)):
        try:
            detail = forecast.detail(db, row.id, cutoff)
        except HTTPException as exc:
            if exc.status_code in (404, 410):
                continue
            raise
        cohort, result = detail['cohort'], detail['result']
        settings = detail['protocol']['settings']
        captures = [entry for entry in cohort['inputs']['forecasts'] if entry['finding_id'] == finding_id]
        metrics = result['inputs']['metrics'] if result else None
        items.append({'protocol_id': row.id, 'title': settings['title'], 'visibility': row.visibility,
            'mode': settings['mode'], 'split': settings['split'], 'source': settings['source'],
            'forecast_channel': settings.get('forecast_channel', 'published'), 'horizon_days': settings['horizon_days'],
            'sample_inputs': cohort['inputs']['sample_inputs'], 'outcome_cutoff': settings['outcome_cutoff'],
            'matched_captures': [{key: entry[key] for key in ('id', 'ticker', 'direction', 'p', 'frozen_at')} for entry in captures],
            'status': 'finalized' if result else 'awaiting_outcomes',
            'metrics': {key: metrics.get(key) for key in ('eligible_forecasts', 'resolved_forecasts', 'unknown_outcomes',
                'resolved_story_clusters', 'brier', 'reference_brier', 'observed_event_rate', 'interval_eligible', 'interval_reason', 'intervals')} if metrics else None,
            'qualifications': result['inputs']['qualifications'] if result else [],
            'market_input_warning': result.get('current_status', {}).get('message') if result else None})
    return {'finding_id': finding_id, 'fund_id': fund_id, 'knowledge_cutoff': cutoff,
        'items': items, 'can_open_console': 'console:view_evals' in permissions(principal),
        'scope': 'Up to 20 visible frozen evaluations containing this exact finding; source access is checked at read time. Inclusion does not establish predictive skill.'}
