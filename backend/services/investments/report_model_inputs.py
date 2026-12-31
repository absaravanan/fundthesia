"""Explicit immutable valuation/scenario selection for reports; no live recalculation."""
from fastapi import HTTPException
from sqlalchemy import select

from db.investment_scenario_models import PortfolioScenarioRevision, PortfolioScenarioRun
from db.investment_valuation_models import ValuationModelRevision, ValuationRun
from services.investments import reviews


def choices(db, fund_id, cutoff, *, shared):
    values = {}
    for key, run_type, model_type, revision_column in (
        ('valuation_runs', ValuationRun, ValuationModelRevision, ValuationRun.model_revision_id),
        ('scenario_runs', PortfolioScenarioRun, PortfolioScenarioRevision, PortfolioScenarioRun.scenario_revision_id),
    ):
        query = select(run_type, model_type).join(model_type, revision_column == model_type.id).where(
            model_type.fund_id == fund_id, run_type.recorded_at <= cutoff, run_type.knowledge_cutoff <= cutoff,
            model_type.recorded_at <= cutoff)
        if shared:
            query = query.where(run_type.visibility == 'workspace', model_type.visibility == 'workspace')
        values[key] = [{'id': row.id, 'title': f"{model.title} · {row.result['status']} · {row.recorded_at.isoformat()} · {row.id[-6:]}",
            'snapshot_id': row.inputs['snapshot']['id'], 'sample': row.inputs['sample_inputs'], 'state': row.result['status'],
            'currency': row.inputs['model']['definition']['currency'] if key == 'valuation_runs' else row.inputs['scenario']['definition']['base_currency'],
            'visibility': row.visibility}
            for row, model in db.execute(query.order_by(run_type.recorded_at.desc()).limit(100))]
    return values


def freeze(db, body, inputs, dependencies):
    from services.investments import report_inputs, scenarios, valuation
    shared, cutoff = body.visibility == 'workspace', body.knowledge_cutoff
    inherited_sources = []
    for kind, selected, run_type, service in (
        ('valuation', body.valuation_run_ids, ValuationRun, valuation),
        ('scenario', body.scenario_run_ids, PortfolioScenarioRun, scenarios),
    ):
        key = kind + '_runs'
        inputs[key] = []
        for identifier in selected:
            row = report_inputs.record(db, run_type, identifier, cutoff, shared=shared)
            if row.knowledge_cutoff > cutoff:
                raise HTTPException(422, 'A selected model run uses inputs after the report knowledge cutoff')
            # Hash validation reads the saved result, never the current renderer
            # or current model calculation. The entire original bundle is kept.
            frozen = service.run_view(db, row)
            model = frozen['inputs']['model' if kind == 'valuation' else 'scenario']
            if model['fund_id'] != body.fund_id or frozen['inputs']['snapshot']['fund_id'] != body.fund_id:
                raise HTTPException(422, 'Every selected model run must belong to the report fund')
            if shared and model['visibility'] != 'workspace':
                raise HTTPException(422, 'A shared report requires explicitly shared models and scenario revisions')
            # Previously capturing a source is not permission to share it in a
            # new report after access/retention changed. Recheck its full lineage
            # at this report's cutoff while preserving the run's captured values.
            evidence_ids = [source['id'] for source in frozen['inputs'].get('evidence_bundle', [])]
            evidence_ids.extend(model['definition'].get('evidence_ids', []))
            inherited_prices = [frozen['inputs'].get('price')] if kind == 'valuation' else [position.get('price') for position in frozen['inputs']['positions']]
            for price in inherited_prices:
                if price:
                    if price.get('evidence_id'):
                        evidence_ids.append(price['evidence_id'])
                    if price.get('fx'):
                        evidence_ids.append(price['fx']['evidence_id'])
            if kind == 'valuation' and frozen['inputs'].get('fx'):
                evidence_ids.append(frozen['inputs']['fx']['evidence_id'])
            if kind == 'scenario':
                evidence_ids.extend(position['liquidity']['evidence_id'] for position in frozen['inputs']['positions'] if position.get('liquidity'))
            if kind == 'scenario' and frozen['inputs'].get('risk_dataset'):
                from services.investments import risk
                dataset = risk.get(db, frozen['inputs']['risk_dataset']['id'], cutoff)
                risk.source_check(db, dataset, cutoff, shared=shared)
            inherited_sources.extend(evidence_ids)
            frozen['dependency_status_at_report_cutoff'] = service.run_status(db, row, cutoff)
            frozen['uses_report_snapshot'] = frozen['inputs']['snapshot']['id'] == body.snapshot_id
            inputs[key].append(frozen)
            inputs['sample_inputs'] = inputs['sample_inputs'] or frozen['inputs']['sample_inputs']
            dependencies.append({'kind': kind + '_run', 'id': row.id, 'content_hash': row.content_hash})
            if not frozen['uses_report_snapshot']:
                inputs['limitations'].append('A selected model run uses a different accepted snapshot; it is preserved as historical context and has not been rebased or combined with the report holdings.')

    _, sources = valuation.source_bundle(db, inherited_sources, cutoff, shared, max_nodes=2000)
    dependencies.extend(sources)

def status(db, dependency, cutoff, *, shared):
    from services.investments import scenarios, valuation
    kind = dependency['kind']
    model, service = (ValuationRun, valuation) if kind == 'valuation_run' else (PortfolioScenarioRun, scenarios)
    row = db.get(model, dependency['id'])
    prefix = 'Selected valuation run' if kind == 'valuation_run' else 'Selected portfolio scenario run'
    if row is None or row.recorded_at > cutoff or (shared and row.visibility != 'workspace'):
        return {'warnings': [{'kind': kind + '_unavailable', 'input_id': dependency['id'], 'message': prefix + ' is unavailable at this dependency-review cutoff.'}], 'contains_superseded_inputs': False}
    try:
        service.run_view(db, row)
        if row.content_hash != dependency['content_hash']:
            raise HTTPException(409, 'Model-run content changed')
    except HTTPException:
        return {'warnings': [{'kind': kind + '_integrity', 'input_id': row.id, 'message': prefix + ' failed a current integrity check; the report retains the previously captured result.'}], 'contains_superseded_inputs': False}
    state = service.run_status(db, row, cutoff)
    superseded = state['contains_superseded_inputs'] or any(warning['kind'] in ('mandate_changed', 'newer_holdings', 'scenario_revised', 'price_corrected', 'model_superseded', 'risk_dataset_corrected', 'risk_dataset_integrity', 'risk_dataset_access_changed') for warning in state['warnings'])
    return reviews.json_value({'warnings': [{'kind': kind + '_' + warning['kind'], 'input_id': row.id,
        'message': prefix + ': ' + warning['message']} for warning in state['warnings']], 'contains_superseded_inputs': superseded})
