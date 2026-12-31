"""Scoped scenario revisions, current mandate selection and immutable frozen runs."""
from datetime import timedelta
from decimal import Decimal, localcontext

from fastapi import HTTPException
from sqlalchemy import select

from db.investment_metric_models import MetricObservation
from db.investment_models import PortfolioSnapshot
from db.investment_scenario_models import FundMandateRevision, PortfolioScenarioRevision, PortfolioScenarioRun
from db.kg_models import Node
from db.types import new_id, now, sha256
from services.investments import (
    access,
    conditions,
    economic,
    market_inputs,
    metrics,
    report_dependencies,
    report_retention,
    reviews,
    scenario_compute,
    valuation,
)
from services.investments.scenario_contracts import ScenarioDefinition
from services.portfolio.read_models import bounded_snapshot
from services.workflow.clock import parse_dt


def mandate_view(row):
    return {key: getattr(row, key) for key in ('id', 'fund_id', 'previous_id', 'rules', 'authored_by', 'recorded_at')}


def current_mandate(db, fund_id, cutoff):
    return db.scalar(select(FundMandateRevision).where(FundMandateRevision.fund_id == fund_id, FundMandateRevision.recorded_at <= min(cutoff, now()))
        .order_by(FundMandateRevision.recorded_at.desc(), FundMandateRevision.id.desc()).limit(1))


def save_mandate(db, body, principal):
    access.writer(db, principal, role='admin', permission='console:manage_knowledge')
    access.node(db, body.fund_id, 'fund')
    digest = sha256(body.model_dump(mode='json'))
    old = db.scalar(select(FundMandateRevision).where(FundMandateRevision.authored_by == principal.user_id, FundMandateRevision.idempotency_key == body.idempotency_key))
    if old:
        if old.request_hash != digest:
            raise HTTPException(409, 'Mandate request key was used for different inputs')
        return mandate_view(old)
    db.scalar(select(Node).where(Node.id == body.fund_id).with_for_update())
    previous = current_mandate(db, body.fund_id, now())
    if body.previous_id != (previous.id if previous else None):
        raise HTTPException(409, 'Fund mandate changed; reload before saving')
    for group in body.rules.groups:
        for identifier in group.instrument_ids:
            access.node(db, identifier, 'instrument')
    row = FundMandateRevision(id=new_id('fmr'), fund_id=body.fund_id, previous_id=body.previous_id,
        rules=body.rules.model_dump(mode='json'), authored_by=principal.user_id, recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, row, 'investment_scenarios')
    return mandate_view(row)


def revision_view(db, row):
    result = {key: getattr(row, key) for key in ('id', 'scenario_id', 'previous_id', 'fund_id', 'snapshot_id', 'title', 'definition', 'baseline_change', 'recorded_at', 'visibility', 'owner_id')}

    if row.visibility == 'private':
        identifiers = {price['observation_id'] for price in row.definition.get('prices', []) if price.get('observation_id')}
        prices = list(db.scalars(select(MetricObservation).where(MetricObservation.id.in_(identifiers)))) if identifiers else []
        if len(prices) != len(identifiers):
            raise HTTPException(404, 'Private scenario price sources are unavailable')
        report_retention.require_available(db, {'revision': result, 'evidence_ids': [price.evidence_id for price in prices]},
            row.visibility, artifact='Private scenario revision')
    return result


def revision(db, identifier, cutoff):
    row = db.get(PortfolioScenarioRevision, identifier)
    if row is None or row.recorded_at > min(cutoff, now()):
        raise HTTPException(404, 'Scenario revision is unavailable at this cutoff')
    revision_view(db, row)
    return row


def instrument_at(db, identifier, cutoff):
    row = access.node(db, identifier, 'instrument')
    states = [entry for entry in row.history or [] if parse_dt(entry.get('at')) and parse_dt(entry['at']) <= cutoff]
    if not states:
        raise HTTPException(422, 'A new scenario instrument has no retained classification at this cutoff')
    state = states[-1]['state']
    if state.get('redirect_to'):
        raise HTTPException(422, 'Merged instruments require reconciled accepted holdings')
    attrs = state.get('attrs') or {}
    if not attrs.get('asset_class') or not attrs.get('currency'):
        raise HTTPException(422, 'New scenario instruments need an explicit asset class and currency')
    return {'instrument_id': identifier, 'name': state['name'], 'ticker': attrs.get('ticker'), 'asset_class': attrs['asset_class'], 'currency': attrs['currency'], 'weight': '0', 'sample_inputs': bool(attrs.get('sample'))}


def prepare(db, row, cutoff, max_age, principal):
    if cutoff > now():
        raise HTTPException(422, 'Scenario knowledge cutoff cannot be in the future')
    shared = row.visibility == 'workspace'
    access.writer(db, principal, role='operator' if shared else 'analyst')
    definition = ScenarioDefinition.model_validate(row.definition)
    snapshot = db.get(PortfolioSnapshot, row.snapshot_id)
    if snapshot is None or snapshot.fund_id != row.fund_id or snapshot.recorded_at > cutoff or snapshot.effective_at > cutoff:
        raise HTTPException(422, 'Select an accepted fund snapshot available at the cutoff')
    snap = bounded_snapshot(db, snapshot, cutoff)
    if definition.base_currency != snapshot.base_currency:
        raise HTTPException(422, 'Scenario NAV and base currency must match the accepted fund snapshot')
    if definition.nav_as_of > cutoff or definition.nav_as_of < cutoff - timedelta(days=1):
        raise HTTPException(422, 'Explicit scenario NAV must be dated within one day before the cutoff')
    positions = {position['instrument_id']: position for position in snap['positions']}
    targets = {change.instrument_id: change for change in definition.changes}
    for identifier in targets.keys() - positions.keys():
        if snapshot.scope != 'complete_snapshot':
            raise HTTPException(422, 'A partially disclosed portfolio cannot assume zero current weight for an unobserved instrument')
        positions[identifier] = instrument_at(db, identifier, cutoff)
    if len(positions) > 200:
        raise HTTPException(422, 'A scenario may contain at most 200 known positions')
    current = {key: Decimal(position['weight']) for key, position in positions.items()}
    proposed = {key: targets[key].weight if key in targets else weight for key, weight in current.items()}
    if abs(sum(proposed.values()) - sum(current.values())) > Decimal('0.000000000001'):
        raise HTTPException(422, 'Proposed changes are not fully funded: increases and offsetting reductions must sum to zero net weight change')
    if snapshot.exposure_basis == 'long_only' and any(value < 0 for value in proposed.values()):
        raise HTTPException(422, 'A long-only snapshot cannot propose a short position')
    for identifier, position in positions.items():
        if position['asset_class'] not in ('equity', 'stock', 'common_stock', 'cash'):
            raise HTTPException(422, 'This scenario template supports explicitly classified listed equities and cash only')
        if position['asset_class'] == 'cash' and (proposed[identifier] < 0 or current[identifier] < 0):
            raise HTTPException(422, 'Negative cash implies financing, which this scenario template does not model')
    price_choices = {choice.instrument_id: choice for choice in definition.prices}
    liquidity = {choice.instrument_id: choice for choice in definition.liquidity}
    if (price_choices.keys() | liquidity.keys()) - positions.keys():
        raise HTTPException(422, 'Prices and liquidity must refer to scenario positions')
    for choice in definition.prices:
        if choice.observation_id:
            observation = db.get(MetricObservation, choice.observation_id)
            if observation is None or observation.recorded_at > cutoff or observation.available_at > cutoff or observation.entity_id != choice.instrument_id:
                raise HTTPException(422, 'A selected scenario price is unavailable for its instrument and cutoff')
            if shared and observation.visibility != 'workspace':
                raise HTTPException(422, 'Private price identities cannot enter a shared scenario')
        if choice.fx and conditions.source(db, choice.fx.evidence_id, cutoff, 36500, shared=shared) is None:
            raise HTTPException(422, 'Selected FX source is unavailable for the scenario visibility')
    for liquid in definition.liquidity:
        if conditions.source(db, liquid.evidence_id, cutoff, 36500, shared=shared) is None:
            raise HTTPException(422, 'Selected liquidity source is unavailable for the scenario visibility')
    evidence_ids = list(definition.evidence_ids)
    rows, blockers = [], []
    with localcontext() as context:
        context.prec = 70
        for identifier, position in positions.items():
            choice = price_choices.get(identifier)
            active = current[identifier] != 0 or proposed[identifier] != 0
            if not active:
                continue
            if position['asset_class'] == 'cash':
                if choice and choice.observation_id:
                    raise HTTPException(422, 'Cash is a nominal currency balance; do not select an equity price observation')
                rate = market_inputs.conversion_rate(db, position['currency'], definition.base_currency, choice.fx if choice else None, cutoff, max_age, shared)
                price = {'base_currency_price': str(rate), 'currency': position['currency'], 'base_currency': definition.base_currency, 'method': 'nominal_currency_balance', 'fx': choice.fx.model_dump(mode='json') if choice and choice.fx else None} if rate is not None else None
                reason = 'Foreign cash requires an explicit current cited FX conversion' if price is None else None
            else:
                price, reason = market_inputs.price(db, choice.observation_id if choice else None, identifier, position['currency'], definition.base_currency,
                    choice.fx if choice else None, cutoff, max_age, shared)
            if price:
                if price.get('evidence_id'):
                    evidence_ids.append(price['evidence_id'])
            else:
                blockers.append({'instrument_id': identifier, 'reason': reason})
            if choice and choice.fx:
                # Scope is checked even if a selected market price is currently unusable.
                if conditions.source(db, choice.fx.evidence_id, cutoff, 36500, shared=shared) is None:
                    raise HTTPException(422, 'Selected FX evidence is unavailable for the scenario visibility')
                evidence_ids.append(choice.fx.evidence_id)
            liquid = liquidity.get(identifier)
            eligible_liquidity = None
            if liquid:
                if liquid.currency != definition.base_currency:
                    raise HTTPException(422, 'Average daily traded value must be explicitly converted to fund base currency')
                if conditions.source(db, liquid.evidence_id, cutoff, 36500, shared=shared) is None:
                    raise HTTPException(422, 'Selected liquidity evidence is unavailable for the scenario visibility')
                evidence_ids.append(liquid.evidence_id)
                if cutoff - timedelta(days=30) <= liquid.as_of <= cutoff and conditions.source(db, liquid.evidence_id, cutoff, 30, shared=shared):
                    eligible_liquidity = liquid.model_dump(mode='json')
            base_price = Decimal(price['base_currency_price']) if price else None
            change = proposed[identifier] - current[identifier]
            rows.append({**position, 'asset_class': 'cash' if position['asset_class'] == 'cash' else 'equity',
                'current_weight': str(current[identifier]), 'proposed_weight': str(proposed[identifier]), 'weight_change': str(change),
                'funding_rationale': targets[identifier].funding_rationale if identifier in targets else None,
                'price': price, 'liquidity': eligible_liquidity, 'implied_current_quantity': str(current[identifier] * definition.nav / base_price) if base_price else None,
                'implied_proposed_quantity': str(proposed[identifier] * definition.nav / base_price) if base_price else None,
                'hypothetical_trade_base_value': str(change * definition.nav)})
    for case in definition.cases:
        for shock in case.shocks:
            position = positions.get(shock.instrument_id)
            if position is None or shock.currency != position['currency']:
                raise HTTPException(422, 'Each shock must name a scenario instrument and its exact local currency')
            if position['currency'] != definition.base_currency and shock.fx_return is None:
                raise HTTPException(422, 'Foreign-currency shocks require an explicit FX return assumption, including zero when intended')
            if position['currency'] == definition.base_currency and shock.fx_return not in (None, Decimal(0)):
                raise HTTPException(422, 'A base-currency instrument cannot carry a separate FX shock')
    bundle, dependencies = valuation.source_bundle(db, evidence_ids, cutoff, shared, max_nodes=1000)
    mandate = current_mandate(db, row.fund_id, cutoff)
    return reviews.json_value({'scenario': revision_view(db, row), 'snapshot': snap, 'positions': rows,
        'mandate': mandate_view(mandate) if mandate else None, 'knowledge_cutoff': cutoff, 'max_price_age_days': max_age,
        'blockers': blockers, 'evidence_bundle': bundle, 'dependencies': dependencies,
        'sample_inputs': snapshot.sample or definition.sample or any(position.get('sample_inputs', False) for position in positions.values()) or any(source['sample_inputs'] for source in bundle)})


def save_scenario(db, body, principal):
    access.writer(db, principal, role='operator' if body.visibility == 'workspace' else 'analyst')
    access.node(db, body.fund_id, 'fund')
    old, digest = metrics.retry(db, PortfolioScenarioRevision, body, principal)
    if old:
        return revision_view(db, old)
    previous = economic.predecessor(db, PortfolioScenarioRevision, body.previous_id, principal,
        {'fund_id': body.fund_id, 'snapshot_id': body.snapshot_id, 'visibility': body.visibility})
    row = PortfolioScenarioRevision(id=new_id('psr'), scenario_id=previous.scenario_id if previous else new_id('psc'),
        **body.model_dump(exclude={'consent_shared_selection', 'idempotency_key', 'definition'}), definition=body.definition.model_dump(mode='json'),
        recorded_at=now(), owner_id=principal.user_id, idempotency_key=body.idempotency_key, request_hash=digest)
    # A draft is allowed to lack prices; selected source identities must still
    # be eligible for its visibility before anyone can read a shared revision.
    prepare(db, row, now(), 30, principal)
    reviews.marked_add(db, row, 'investment_scenarios')
    return revision_view(db, row)


def frozen_inputs(db, body, principal):
    row = revision(db, body.scenario_revision_id, body.knowledge_cutoff)
    inputs = prepare(db, row, body.knowledge_cutoff, body.max_price_age_days, principal)
    if body.risk_dataset_id:
        from services.investments import risk
        risk.freeze(db, body.risk_dataset_id, inputs, body.knowledge_cutoff, principal)
        inputs['risk_selection'] = {'minimum_periods': body.risk_minimum_periods,
            'annualization': body.risk_annualization.model_dump(mode='json') if body.risk_annualization else None}
    report_retention.require_calculation(db, inputs, row.visibility)
    return inputs


def preview(db, body, principal):
    inputs = frozen_inputs(db, body, principal)
    result = scenario_compute.compute(inputs)
    return {'inputs': inputs, 'result': result, 'input_hash': sha256(inputs), 'preview_hash': sha256([inputs, result])}


def run_view(db, row):
    if row.input_hash != sha256(row.inputs) or row.content_hash != sha256([row.inputs, row.result]):
        raise HTTPException(409, 'Saved scenario failed its immutable input integrity check')
    report_retention.require_calculation(db, row.inputs, row.visibility)
    return {key: getattr(row, key) for key in ('id', 'scenario_revision_id', 'inputs', 'result', 'input_hash', 'content_hash', 'knowledge_cutoff', 'recorded_at', 'visibility', 'owner_id')}


def save_run(db, body, principal):
    row = revision(db, body.scenario_revision_id, body.knowledge_cutoff)
    access.writer(db, principal, role='operator' if row.visibility == 'workspace' else 'analyst')
    old, digest = metrics.retry(db, PortfolioScenarioRun, body, principal)
    if old:
        return run_view(db, old)
    prepared = preview(db, body, principal)
    if body.expected_preview_hash != prepared['preview_hash']:
        raise HTTPException(409, 'Scenario inputs or fund mandate changed; preview again')
    saved = PortfolioScenarioRun(id=new_id('psu'), scenario_revision_id=row.id, inputs=prepared['inputs'], result=prepared['result'],
        input_hash=prepared['input_hash'], content_hash=sha256([prepared['inputs'], prepared['result']]), knowledge_cutoff=body.knowledge_cutoff,
        visibility=row.visibility, owner_id=principal.user_id, recorded_at=now(), idempotency_key=body.idempotency_key, request_hash=digest)
    reviews.marked_add(db, saved, 'investment_scenarios')
    from services.investments.events import emit
    emit(db, "scenario.completed", saved)
    return run_view(db, saved)


def run_status(db, row, cutoff):
    cutoff = min(cutoff, now())
    inputs = row.inputs
    status = report_dependencies.status(db, inputs, inputs['dependencies'], cutoff, shared=row.visibility == 'workspace')
    def warn(kind, identifier, message):
        status['warnings'].append({'kind': kind, 'input_id': identifier, 'message': message})
    latest = current_mandate(db, inputs['scenario']['fund_id'], cutoff)
    if (latest.id if latest else None) != (inputs['mandate']['id'] if inputs['mandate'] else None):
        warn('mandate_changed', inputs['scenario']['fund_id'], 'The fund mandate changed; this run preserves its selected prior constraints.')
    snapshot = db.scalar(select(PortfolioSnapshot.id).where(PortfolioSnapshot.fund_id == inputs['scenario']['fund_id'],
        PortfolioSnapshot.recorded_at <= cutoff, PortfolioSnapshot.effective_at <= cutoff).order_by(PortfolioSnapshot.effective_at.desc(), PortfolioSnapshot.recorded_at.desc()).limit(1))
    if snapshot != inputs['snapshot']['id']:
        warn('newer_holdings', inputs['snapshot']['id'], 'A newer eligible accepted snapshot is available. This scenario retains its original holdings.')
    newer = db.scalar(select(PortfolioScenarioRevision.id).where(PortfolioScenarioRevision.scenario_id == inputs['scenario']['scenario_id'],
        PortfolioScenarioRevision.recorded_at > parse_dt(inputs['scenario']['recorded_at']), PortfolioScenarioRevision.recorded_at <= cutoff).limit(1))
    if newer:
        warn('scenario_revised', row.scenario_revision_id, 'The scenario has a newer revision; this run is unchanged.')
    if inputs.get('risk_dataset'):
        from services.investments import risk
        status['warnings'].extend(risk.dependency_status(db, inputs['risk_dataset'], cutoff))
    for position in inputs['positions']:
        price = position['price']
        if price and price.get('id'):
            query = select(MetricObservation.id).where(MetricObservation.supersedes_id == price['id'], MetricObservation.recorded_at <= cutoff, MetricObservation.available_at <= cutoff)
            if row.visibility == 'workspace':
                query = query.where(MetricObservation.visibility == 'workspace')
            if db.scalar(query.limit(1)):
                warn('price_corrected', price['id'], 'A selected price has a correction; the frozen scenario calculation is unchanged.')
    return reviews.json_value(status)
