"""Financial dimensions, analyst-entered source observations, and immutable comparisons."""
from decimal import Decimal, localcontext

from fastapi import HTTPException
from sqlalchemy import func, select

from db.investment_metric_models import ExpectationComparison, ExpectationRevision, MetricDefinition, MetricObservation
from db.types import new_id, now, sha256
from services.investments import access
from services.investments.metric_contracts import ExpectationComparison as ComparisonResult

SCALES = {"unit": Decimal(1), "thousand": Decimal(1000), "million": Decimal(1000000), "billion": Decimal(1000000000)}


def definition(db, identifier):
    row = db.get(MetricDefinition, identifier)
    if row is None:
        raise HTTPException(404, "Define this financial metric before entering values")
    return row


def define(db, body, principal):
    access.writer(db, principal, role="operator")
    existing = db.get(MetricDefinition, body.id)
    values = body.model_dump()
    if existing:
        if any(getattr(existing, key) != value for key, value in values.items()):
            raise HTTPException(409, "Metric dimensions are immutable; use a new identifier for a different definition")
        return definition_view(existing)
    row = MetricDefinition(**values, created_by=principal.user_id, recorded_at=now())
    db.add(row)
    db.flush()
    return definition_view(row)


def definition_view(row):
    return {key: getattr(row, key) for key in ("id", "name", "unit", "period_kind", "favorable_direction", "recorded_at")}


def validate_dimensions(metric, body):
    if metric.unit != body.value.unit or metric.period_kind != body.period.kind:
        raise HTTPException(422, "Financial unit or period kind differs from the metric definition")
    if body.value.unit in ("currency", "currency_per_share") and body.value.currency is None:
        raise HTTPException(422, "Financial values require an explicit currency")


def retry(db, model, body, principal):
    digest = sha256(body.model_dump(mode="json"))
    row = db.scalar(select(model).where(model.owner_id == principal.user_id, model.idempotency_key == body.idempotency_key))
    compatible = {digest}
    if model is ExpectationRevision and body.expected_range is None:
        compatible.add(sha256(body.model_dump(mode='json', exclude={'expected_range'})))
    if row and row.request_hash not in compatible:
        raise HTTPException(409, "Idempotency key was used for different financial inputs")
    return row, digest


def dimensions(body):
    return {"entity_id": body.entity_id, "metric_id": body.metric_id, "value": body.value.value,
        "unit": body.value.unit, "currency": body.value.currency, "period": body.period.model_dump(mode="json"),
        "accounting_basis": body.accounting_basis, "consolidation_scope": body.consolidation_scope}


def observe(db, body, principal):
    access.writer(db, principal, role="operator" if body.visibility == "workspace" else "analyst")
    access.node(db, body.entity_id)
    metric = definition(db, body.metric_id)
    validate_dimensions(metric, body)
    if body.visibility == "workspace" and not principal.at_least("operator"):
        raise HTTPException(403, "Shared financial observations require an Operator or Admin")
    supporting = access.evidence(db, body.evidence_id, shared=body.visibility == "workspace")
    # Entitled consensus requires an explicitly registered licensed source.
    if body.source_kind == "consensus" and not (supporting.meta or {}).get("consensus_entitlement"):
        raise HTTPException(422, "Consensus requires evidence from an entitled consensus source")
    existing, digest = retry(db, MetricObservation, body, principal)
    if existing:
        return observation_view(existing, db)
    previous = db.scalar(select(MetricObservation).where(MetricObservation.id == body.supersedes_id).with_for_update()) if body.supersedes_id else None
    if body.supersedes_id:
        if previous is None:
            raise HTTPException(404, "Observation revision not found")
        if previous.owner_id != principal.user_id:
            raise HTTPException(403, "Only the observation author can record its correction")
        if any(getattr(previous, key) != getattr(body, key) for key in ("entity_id", "metric_id", "visibility")):
            raise HTTPException(422, "A correction must retain entity, metric, and visibility")
        if db.scalar(select(MetricObservation.id).where(MetricObservation.supersedes_id == previous.id).limit(1)):
            raise HTTPException(409, 'This observation already has a correction; reload its current revision')
    values = dimensions(body)
    with localcontext() as decimal_context:
        decimal_context.prec = 60
        values["value"] *= SCALES[body.scale]
    if abs(values["value"]) >= Decimal("1e18"):
        raise HTTPException(422, "Scaled financial value exceeds the supported range")
    row = MetricObservation(id=new_id("obs"), **values, recorded_at=now(),
        visibility=body.visibility, owner_id=principal.user_id, evidence_id=body.evidence_id,
        available_at=supporting.available_at, source_kind=body.source_kind, source_scale=body.scale,
        supersedes_id=body.supersedes_id, idempotency_key=body.idempotency_key, request_hash=digest)
    db.add(row)
    db.flush()
    from services.investments.events import emit
    emit(db, "metric_observation", row)
    return observation_view(row, db)


def expect(db, body, principal):
    access.writer(db, principal)
    access.node(db, body.fund_id, "fund")
    access.node(db, body.entity_id)
    if body.thesis_id:
        access.node(db, body.thesis_id, "thesis")
    validate_dimensions(definition(db, body.metric_id), body)
    for identifier in body.evidence_ids:
        access.evidence(db, identifier)
    existing, digest = retry(db, ExpectationRevision, body, principal)
    if existing:
        return expectation_view(existing, db)
    if body.previous_id:
        previous = db.scalar(select(ExpectationRevision).where(ExpectationRevision.id == body.previous_id).with_for_update())
        if previous is None:
            raise HTTPException(404, "Previous expectation not found")
        for key in ("fund_id", "entity_id", "metric_id", "thesis_id"):
            if getattr(previous, key) != getattr(body, key):
                raise HTTPException(422, "Expectation revisions must retain fund, entity, metric, and thesis")
        if db.scalar(select(ExpectationRevision.id).where(ExpectationRevision.previous_id == previous.id)):
            raise HTTPException(409, "This expectation already has a newer revision")
    row = ExpectationRevision(id=new_id("exp"), **dimensions(body), recorded_at=now(),
        fund_id=body.fund_id, thesis_id=body.thesis_id, rationale=body.rationale,
        expected_range=body.expected_range.model_dump(mode="json") if body.expected_range else None,
        evidence_ids=body.evidence_ids, previous_id=body.previous_id,
        visibility="private", owner_id=principal.user_id,
        idempotency_key=body.idempotency_key, request_hash=digest)
    db.add(row)
    db.flush()
    from services.investments.events import emit
    emit(db, "expectation.revised", row)
    return expectation_view(row, db)


def _financial_view(row):
    return {"id": row.id, "entity_id": row.entity_id, "metric_id": row.metric_id,
        "value": {"value": str(row.value), "unit": row.unit, "currency": row.currency},
        "period": row.period, "accounting_basis": row.accounting_basis,
        "consolidation_scope": row.consolidation_scope, "recorded_at": row.recorded_at,
        "visibility": row.visibility, "owner_id": row.owner_id}


def observation_view(row, db):
    supporting = access.evidence(db, row.evidence_id)
    if row.visibility == 'private':
        from services.evidence.access import require_current_sources
        require_current_sources(db, supporting)
    return {**_financial_view(row), "evidence_id": row.evidence_id, "available_at": row.available_at,
        "source_kind": row.source_kind, "source_scale": row.source_scale, "supersedes_id": row.supersedes_id,
        "verification_status": "analyst_entered", "sample_inputs": sample_evidence(db, supporting)}


def sample_evidence(db, supporting):
    from db.platform_models import SourceItem
    source = db.get(SourceItem, supporting.source_item_id) if supporting.source_item_id else None
    return bool((supporting.meta or {}).get("sample") or supporting.id.startswith("ev-smp")
                or (source is not None and ((source.meta or {}).get("sample") or source.item_id.startswith("smp_"))))


def expectation_view(row, db):
    from services.evidence.access import require_current_sources
    for identifier in row.evidence_ids or []:
        require_current_sources(db, access.evidence(db, identifier))
    return {**_financial_view(row), "fund_id": row.fund_id, "thesis_id": row.thesis_id,
        "rationale": row.rationale, "evidence_ids": row.evidence_ids, "previous_id": row.previous_id, "expected_range": row.expected_range}


def revision_states(db, model, rows, cutoff):
    """Resolve successor state for the selected page, including off-page children."""
    parent = model.supersedes_id if model is MetricObservation else model.previous_id
    query = select(parent, func.min(model.id)).where(parent.in_([row.id for row in rows]), model.recorded_at <= cutoff)
    if model is MetricObservation:
        query = query.where(model.available_at <= cutoff)
    return dict(db.execute(query.group_by(parent)).all()) if rows else {}


def comparison_inputs(db, body, principal, cutoff=None, *, read_only=False):
    """Checked inputs shared by persisted comparisons and read-only tool previews."""
    from services.investments import conditions
    if not read_only:
        access.writer(db, principal)
    else:
        from infra.workspace import current_scope
        scope = current_scope()
        if (principal.workspace_id, principal.user_id) != (scope.workspace_id, scope.user_id):
            raise HTTPException(403, 'Financial read authority does not match the executing workspace')
    cutoff = cutoff or now()
    if cutoff > now():
        raise HTTPException(422, 'Financial comparison cutoff cannot be in the future')
    observation = db.get(MetricObservation, body.observation_id)
    expectation = db.get(ExpectationRevision, body.expectation_id)
    if observation is None or expectation is None or observation.recorded_at > cutoff or observation.available_at > cutoff or expectation.recorded_at > cutoff:
        raise HTTPException(404, 'Eligible financial inputs not found at this cutoff')
    if read_only:
        from services.portfolio.read_models import require_reader
        require_reader(db, expectation.fund_id)
    supporting = access.evidence(db, observation.evidence_id)
    for identifier in [observation.evidence_id, *(expectation.evidence_ids or [])]:
        if conditions.source(db, identifier, cutoff, 36500, shared=False) is None or conditions.source(db, identifier, now(), 36500, shared=False) is None:
            raise HTTPException(422, 'Selected financial evidence is unavailable at the requested/current cutoff')
    return observation, expectation, supporting


def range_position(actual, bounds):
    if actual is None or bounds is None:
        return None
    return 'below' if actual < Decimal(bounds['lower']) else 'above' if actual > Decimal(bounds['upper']) else 'within'


def checked_comparison_fx(db, body, observation, expectation, cutoff):
    from services.investments import conditions
    from services.investments.metric_contracts import FrozenComparisonFX
    selected = getattr(body, 'fx_conversion', None)
    if selected is None:
        return None
    if observation.currency == expectation.currency:
        raise HTTPException(422, 'Do not supply an unused FX conversion for matching currencies')
    if observation.unit not in ('currency', 'currency_per_share') or expectation.unit != observation.unit:
        raise HTTPException(422, 'FX conversion requires matching monetary units')
    if (selected.from_currency, selected.to_currency) != (observation.currency, expectation.currency):
        raise HTTPException(422, 'FX must convert the observation currency into the expectation currency')
    if selected.period.model_dump(mode='json') != observation.period or observation.period != expectation.period:
        raise HTTPException(422, 'The declared FX period must match both financial input periods')
    if selected.period.end > cutoff.date():
        raise HTTPException(422, 'A comparison FX period cannot end after its knowledge cutoff')
    supporting = access.evidence(db, selected.evidence_id)
    if (conditions.source(db, selected.evidence_id, cutoff, 36500) is None
            or conditions.source(db, selected.evidence_id, now(), 36500) is None):
        raise HTTPException(422, 'Selected comparison FX evidence is unavailable at the requested/current cutoff')
    return FrozenComparisonFX(**selected.model_dump(), original_actual=observation.value,
        source_available_at=supporting.available_at,
        qualification='Analyst-selected conversion into the expectation currency for this comparison only; '
            'not an accounting restatement or an independently verified exchange rate.')


def comparison_conversion_hash(body):
    selected = getattr(body, 'fx_conversion', None)
    if selected is None:
        return ''
    values = selected.model_dump(mode='json')
    with localcontext() as decimal_context:
        decimal_context.prec = 60
        values['rate'] = format(selected.rate.normalize(), 'f')
    return sha256(values)


def calculate_comparison(db, observation, expectation, supporting, fx_conversion=None):
    # Recheck evidence eligibility; a stored number is not a permission to reveal
    # a source after it is removed or made unavailable.
    incompatible = [key for key in ("entity_id", "metric_id", "unit", "currency", "period", "accounting_basis", "consolidation_scope")
                    if getattr(observation, key) != getattr(expectation, key)]
    actual, expected = observation.value, expectation.value
    if fx_conversion:
        incompatible = [key for key in incompatible if key != 'currency']
    with localcontext() as decimal_context:
        decimal_context.prec = 60
        if fx_conversion:
            actual = (actual * fx_conversion.rate).quantize(Decimal('0.000000000001'))
            if abs(actual) >= Decimal('1e18'):
                raise HTTPException(422, 'Converted observation exceeds the supported financial comparison range')
        delta = actual - expected if not incompatible else None
        relative = (delta / abs(expected)).quantize(Decimal("0.000000000001")) if delta is not None and expected else None
    # The response contract bounds precision. Round reproducibly at the API
    # boundary while authoritative inputs remain exact NUMERIC values.
    interpretation = "unavailable" if delta is None else "equal" if delta == 0 else "above" if delta > 0 else "below"
    polarity = definition(db, observation.metric_id).favorable_direction
    favorable = None if delta is None or delta == 0 or polarity == "uninterpreted" else (delta > 0) == (polarity == "higher")
    from services.investments import conditions
    sample_inputs = sample_evidence(db, supporting)
    for identifier in [observation.evidence_id, *(expectation.evidence_ids or []), *([fx_conversion.evidence_id] if fx_conversion else [])]:
        source = conditions.source(db, identifier, now(), 36500)
        sample_inputs = sample_inputs or bool(source and source['sample_inputs'])
    result = ComparisonResult(**({'fx_conversion': fx_conversion, 'comparison_currency': expectation.currency} if fx_conversion else {}),
        id=new_id("cmp"), fund_id=expectation.fund_id,
        observation_id=observation.id, expectation_id=expectation.id,
        compatible=not incompatible, incompatibilities=incompatible,
        actual=actual if not incompatible else None, expected=expected if not incompatible else None,
        expected_range=expectation.expected_range, range_position=range_position(actual, expectation.expected_range) if not incompatible else None,
        absolute_delta=delta, relative_delta=relative, is_prior_expectation=expectation.recorded_at < observation.available_at,
        interpretation=interpretation, favorable=favorable, visibility="private", sample_inputs=sample_inputs)
    return result


def preview_comparison(db, body, principal, cutoff):
    observation, expectation, supporting = comparison_inputs(db, body, principal, cutoff)
    fx = checked_comparison_fx(db, body, observation, expectation, cutoff)
    result = calculate_comparison(db, observation, expectation, supporting, fx)
    return {'comparison': result.model_dump(mode='json', exclude={'id'}), 'persisted': False,
        'observation': observation_view(observation, db), 'expectation': expectation_view(expectation, db),
        'knowledge_cutoff': cutoff, 'evidence_ids': list(dict.fromkeys([observation.evidence_id, *expectation.evidence_ids, *([fx.evidence_id] if fx else [])]))}


def compare(db, body, principal):
    observation, expectation, supporting = comparison_inputs(db, body, principal)
    fx = checked_comparison_fx(db, body, observation, expectation, now())
    conversion_hash = comparison_conversion_hash(body)
    existing = db.scalar(select(ExpectationComparison).where(ExpectationComparison.owner_id == principal.user_id,
        ExpectationComparison.observation_id == observation.id, ExpectationComparison.expectation_id == expectation.id,
        ExpectationComparison.conversion_hash == conversion_hash))
    if existing:
        return ComparisonResult.model_validate(comparison_view(db, existing, now()))
    result = calculate_comparison(db, observation, expectation, supporting, fx)
    db.add(ExpectationComparison(id=result.id, observation_id=observation.id, expectation_id=expectation.id,
        owner_id=principal.user_id, visibility="private", conversion_hash=conversion_hash, result=result.model_dump(mode="json"), recorded_at=now()))
    db.flush()
    return result


def comparison_view(db, row, cutoff):
    """Release the unchanged saved result only with eligible retained inputs."""
    from services.investments import conditions
    observed = db.get(MetricObservation, row.observation_id)
    expected = db.get(ExpectationRevision, row.expectation_id)
    if (row.recorded_at > cutoff or observed is None or expected is None or observed.recorded_at > cutoff
            or observed.available_at > cutoff or expected.recorded_at > cutoff):
        raise HTTPException(404, 'Saved financial comparison inputs are unavailable at this cutoff')
    observation_view(observed, db)
    expectation_view(expected, db)
    at = now()
    fx = row.result.get('fx_conversion')
    for identifier in set([observed.evidence_id, *(expected.evidence_ids or []), *([fx['evidence_id']] if fx else [])]):
        if (conditions.source(db, identifier, cutoff, 36500) is None
                or conditions.source(db, identifier, at, 36500) is None):
            raise HTTPException(404, 'Saved financial comparison is unavailable under current source access')
    return row.result
