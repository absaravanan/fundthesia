"""Evidence-linked finding comparisons; explicit input revisions, no inferred numbers."""
from fastapi import HTTPException
from sqlalchemy import select

from db.investment_metric_models import ExpectationRevision, MetricObservation
from db.types import now
from services.investments import conditions, economic, metrics
from services.investments.metric_contracts import ComparisonRequest
from services.portfolio.read_models import require_reader


def context(db, finding_id, fund_id, cutoff):
    require_reader(db, fund_id)
    if cutoff > now():
        raise HTTPException(422, 'Finding financial context cannot use a future knowledge cutoff')
    finding = economic.finding(db, finding_id, cutoff)
    if len(finding.evidence_ids or []) > 200:
        raise HTTPException(422, 'Finding evidence exceeds the bounded financial input selection')
    return finding


def observations(db, finding_id, fund_id, page, limit):
    finding = context(db, finding_id, fund_id, page.cutoff)
    query = select(MetricObservation).where(MetricObservation.evidence_id.in_(finding.evidence_ids or []),
        MetricObservation.available_at <= page.cutoff)
    selected = []

    def render(row):
        if (conditions.source(db, row.evidence_id, page.cutoff, 36500) is None
                or conditions.source(db, row.evidence_id, now(), 36500) is None):
            return None
        selected.append(row)
        return metrics.observation_view(row, db)

    result = page.finish(db, query, MetricObservation, render, limit)
    result['items'] = [row for row in result['items'] if row is not None]
    states = metrics.revision_states(db, MetricObservation, selected, page.cutoff)
    result['items'] = [{**row, 'is_current': row['id'] not in states, 'successor_id': states.get(row['id'])} for row in result['items']]
    result['qualification'] = ('Only eligible observations citing this retained finding’s exact evidence IDs are offered. '
        'This linkage does not independently verify entered numbers. Earlier corrected observations remain selectable as historical inputs. '
        'No financial values or source categories are inferred from the finding text; an empty page is not proof of complete coverage.')
    return result


def preview(db, finding_id, fund_id, observation_id, expectation_id, principal, cutoff, fx_conversion=None):
    finding = context(db, finding_id, fund_id, cutoff)
    body = ComparisonRequest(observation_id=observation_id, expectation_id=expectation_id, fx_conversion=fx_conversion)
    observed, expected, supporting = metrics.comparison_inputs(db, body, principal, cutoff, read_only=True)
    if observed.evidence_id not in (finding.evidence_ids or []) or expected.fund_id != fund_id:
        raise HTTPException(422, 'Select an observation tied to this finding’s evidence and an expectation for this fund')
    fx = metrics.checked_comparison_fx(db, body, observed, expected, cutoff)
    result = metrics.calculate_comparison(db, observed, expected, supporting, fx)
    observed_states = metrics.revision_states(db, MetricObservation, [observed], cutoff)
    expected_states = metrics.revision_states(db, ExpectationRevision, [expected], cutoff)
    return {'comparison': result.model_dump(mode='json', exclude={'id'}), 'finding_id': finding_id, 'fund_id': fund_id,
        'observation': {**metrics.observation_view(observed, db), 'is_current': observed.id not in observed_states},
        'expectation': {**metrics.expectation_view(expected, db), 'is_current': expected.id not in expected_states},
        'knowledge_cutoff': cutoff, 'persisted': False,
        'qualification': 'Read-only comparison of explicit retained revisions. Later estimates are retrospective; '
            'financial polarity is configured separately from arithmetic. This check does not change an assumption, conviction or decision.'}
