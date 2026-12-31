"""A reviewed baseline change appends a scenario revision; saved runs stay frozen."""
from decimal import Decimal, localcontext
from types import SimpleNamespace

from fastapi import HTTPException

from db.investment_scenario_models import PortfolioScenarioRevision
from db.kg_models import Node
from db.types import new_id, now, sha256
from services.investments import conditions, economic, metrics, reviews, scenario_compute, scenario_editor, scenarios
from services.investments.scenario_contracts import ScenarioRebasePreview
from services.investments.valuation_compute import number


def comparison(db, source, old_snapshot, new_snapshot, definition, cutoff):
    from services.portfolio.read_models import bounded_snapshot
    old = bounded_snapshot(db, old_snapshot, cutoff)
    new = bounded_snapshot(db, new_snapshot, cutoff)
    old_positions = {row['instrument_id']: row for row in old['positions']}
    new_positions = {row['instrument_id']: row for row in new['positions']}
    old_targets = {row['instrument_id']: row['weight'] for row in source.definition['changes']}
    new_targets = {row['instrument_id']: row['weight'] for row in definition['changes']}
    old_refs, new_refs = scenario_editor.references(source.definition), scenario_editor.references(definition)
    identifiers = sorted(old_positions.keys() | new_positions.keys() | old_refs | new_refs)
    if len(identifiers) > 500:
        raise HTTPException(422, 'The baseline comparison exceeds 500 instrument identities')
    rows = []
    with localcontext() as context:
        context.prec = 70
        for identifier in identifiers:
            before, after = old_positions.get(identifier), new_positions.get(identifier)
            old_weight = before['weight'] if before else '0' if old_snapshot.scope == 'complete_snapshot' else None
            new_weight = after['weight'] if after else '0' if new_snapshot.scope == 'complete_snapshot' else None
            old_proposed = old_targets.get(identifier, old_weight)
            new_proposed = new_targets.get(identifier, new_weight)
            descriptor = after or before or {'name': identifier}
            rows.append({'instrument_id': identifier, 'name': descriptor['name'], 'ticker': descriptor.get('ticker'),
                'source_current_weight': old_weight, 'source_proposed_weight': old_proposed,
                'target_current_weight': new_weight, 'target_proposed_weight': new_proposed,
                'baseline_weight_change': number(Decimal(new_weight) - Decimal(old_weight)) if old_weight is not None and new_weight is not None else None,
                'target_trade_weight': number(Decimal(new_proposed) - Decimal(new_weight)) if new_weight is not None and new_proposed is not None else None,
                'source_classification': {key: before[key] for key in ('asset_class', 'currency')} if before else None,
                'target_classification': {key: after[key] for key in ('asset_class', 'currency')} if after else None,
                'input_selection': 'removed' if identifier in old_refs - new_refs else 'added' if identifier in new_refs - old_refs else 'retained'})
    return {'source_snapshot_id': old_snapshot.id, 'target_snapshot_id': new_snapshot.id,
        'source_effective_at': old_snapshot.effective_at, 'target_effective_at': new_snapshot.effective_at,
        'source_scope': old_snapshot.scope, 'target_scope': new_snapshot.scope,
        'source_exposure_basis': old_snapshot.exposure_basis, 'target_exposure_basis': new_snapshot.exposure_basis,
        'positions': rows, 'removed_selected_instruments': sorted(old_refs - new_refs),
        'added_selected_instruments': sorted(new_refs - old_refs),
        'qualification': 'Absolute proposed weights are explicitly reviewed. Unobserved weights in a partial disclosure remain unknown; holdings are not normalized.'}


def preview(db, body, principal):
    source = scenarios.revision(db, body.source_revision_id, body.knowledge_cutoff)
    from services.investments import access
    access.writer(db, principal, role='operator' if source.visibility == 'workspace' else 'analyst')
    economic.predecessor(db, PortfolioScenarioRevision, source.id, principal,
        {'fund_id': source.fund_id, 'visibility': source.visibility})
    old_snapshot = scenario_editor.snapshot(db, source.snapshot_id, source.fund_id, body.knowledge_cutoff)
    target = scenario_editor.snapshot(db, body.target_snapshot_id, source.fund_id, body.knowledge_cutoff)
    if (target.effective_at, target.recorded_at) <= (old_snapshot.effective_at, old_snapshot.recorded_at):
        raise HTTPException(422, 'Rebase onto a newer accepted effective/recorded snapshot; keep older scenarios as history')
    if target.base_currency != old_snapshot.base_currency or body.definition.base_currency != target.base_currency:
        raise HTTPException(422, 'A base-currency change needs a separately reconstructed scenario; NAV and FX are not converted implicitly')
    definition = body.definition.model_dump(mode='json')
    candidate = SimpleNamespace(id='rebase-preview', scenario_id=source.scenario_id, previous_id=source.id,
        fund_id=source.fund_id, snapshot_id=target.id, title=body.title, definition=definition, baseline_change=None,
        recorded_at=body.knowledge_cutoff, visibility=source.visibility, owner_id=principal.user_id)
    prepared = scenarios.prepare(db, candidate, body.knowledge_cutoff, body.max_price_age_days, principal)
    for captured in prepared['evidence_bundle']:
        if conditions.source(db, captured['id'], now(), 36500, shared=source.visibility == 'workspace') is None:
            raise HTTPException(422, 'A selected rebase source is no longer accessible; review the inputs again')
    result = scenario_compute.compute(prepared)
    changed = reviews.json_value(comparison(db, source, old_snapshot, target, definition, body.knowledge_cutoff))
    status = scenarios.run_status(db, SimpleNamespace(inputs=prepared, scenario_revision_id=source.id, visibility=source.visibility), now())
    classifications = []
    for identifier in sorted({row['instrument_id'] for row in prepared['positions']}):
        node = db.get(Node, identifier)
        classifications.append([identifier, node.name if node else None, node.redirect_to if node else None,
            {key: (node.attrs or {}).get(key) for key in ('asset_class', 'currency', 'ticker')} if node else None])
    request = body.model_dump(mode='json')
    # The review clock advances between preview and save. Pin the changing
    # dependency findings, not the incidental time at which they were checked.
    dependency_findings = {key: value for key, value in status.items() if key != 'as_of'}
    fingerprint = sha256([request, principal.actor, prepared, result, changed, dependency_findings, classifications])
    return {'comparison': changed, 'result': result, 'sample_inputs': prepared['sample_inputs'],
        'dependency_status': status, 'preview_hash': fingerprint, 'knowledge_cutoff': body.knowledge_cutoff}


def save(db, body, principal):
    from services.investments import access
    source = scenarios.revision(db, body.source_revision_id, now())
    access.writer(db, principal, role='operator' if source.visibility == 'workspace' else 'analyst')
    if principal.agent:
        raise HTTPException(403, 'A human researcher must confirm a baseline rebase')
    old, digest = metrics.retry(db, PortfolioScenarioRevision, body, principal)
    if old:
        return scenarios.revision_view(db, old)
    if source.visibility == 'workspace' and not body.consent_shared_selection:
        raise HTTPException(422, 'Confirm sharing only the selected rebased inputs and sources')
    # The source lock also serializes ordinary revisions and concurrent rebases.
    economic.predecessor(db, PortfolioScenarioRevision, source.id, principal,
        {'fund_id': source.fund_id, 'visibility': source.visibility})
    request = ScenarioRebasePreview.model_validate(body.model_dump(exclude={
        'reviewed_baseline_changes', 'consent_shared_selection', 'expected_preview_hash', 'idempotency_key'}))
    prepared = preview(db, request, principal)
    if body.expected_preview_hash != prepared['preview_hash']:
        raise HTTPException(409, 'Rebase inputs, baseline, classifications or live dependencies changed; preview the comparison again')
    metadata = {'version': 'scenario-rebase/v1', 'source_revision_id': source.id, 'comparison': prepared['comparison'],
        'knowledge_cutoff': body.knowledge_cutoff.isoformat(), 'rationale': body.rationale,
        'reviewed_by': principal.user_id, 'reviewed_baseline_changes': True, 'preview_hash': prepared['preview_hash'],
        'reviewed_state': prepared['result']['status'], 'selected_source_warnings': prepared['dependency_status']['warnings']}
    row = PortfolioScenarioRevision(id=new_id('psr'), scenario_id=source.scenario_id, previous_id=source.id,
        fund_id=source.fund_id, snapshot_id=body.target_snapshot_id, title=body.title, definition=body.definition.model_dump(mode='json'),
        baseline_change=metadata, recorded_at=now(), visibility=source.visibility, owner_id=principal.user_id,
        idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, 'investment_scenarios')
    return scenarios.revision_view(db, row)
