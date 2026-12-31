"""Bounded financial research calculations and evidence/completion checks."""
from decimal import Decimal

from pydantic import Field

from db.base import SessionLocal
from db.data_models import Evidence
from services.agents_v2.scope import evidence as check_evidence
from services.agents_v2.tools.base import Req, ToolContext, ToolError, ToolResult, tool
from services.agents_v2.tools.core import safe_eval


class RiskScenariosReq(Req):
    source_evidence_ids: list[str] = Field(min_length=1, max_length=20)
    remaining_capex_usd_m: Decimal = Field(gt=0)
    identified_funding_usd_m: Decimal = Field(ge=0, description='Disclosed combined funding bucket, including any conditional facilities; not necessarily available cash.')
    atm_authority_usd_m: Decimal = Field(ge=0)
    atm_gross_sold_usd_m: Decimal = Field(ge=0)
    prior_outstanding_shares: int = Field(gt=0)
    latest_outstanding_shares: int = Field(gt=0)
    operating_arr_usd_m: Decimal = Field(ge=0)
    target_arr_usd_m: Decimal = Field(ge=0, description='Scenario anchor, not a forecast or GAAP revenue. If disclosure says more than, explicitly label the chosen anchor.')
    hypothetical_prices_usd: list[Decimal] = Field(min_length=1, max_length=6)
    delay_months: list[int] = Field(min_length=1, max_length=6)
    assumptions: dict[str, str] = Field(min_length=1)


@tool('research_risk_scenarios', request=RiskScenariosReq, family='compute', evidence=True,
      private_evidence_output=True, max_calls=4,
      description='Typed funding/delivery/dilution scenarios with canonical tables. All currency inputs are USD millions; shares are actual shares. Uses incremental target-minus-operating ARR, remaining ATM authority, and separate share growth/owner dilution. Copy returned tables verbatim rather than retyping numbers. Source semantics still require independent review.')
def research_risk_scenarios(ctx: ToolContext, req: RiskScenariosReq):
    for identifier in req.source_evidence_ids:
        check_evidence(ctx, identifier)
    if req.identified_funding_usd_m > req.remaining_capex_usd_m or req.atm_gross_sold_usd_m > req.atm_authority_usd_m:
        raise ToolError('Funding bucket or ATM sold exceeds its stated scope; reconcile inputs.', code='invalid_args')
    if req.target_arr_usd_m < req.operating_arr_usd_m or any(p <= 0 or not p.is_finite() for p in req.hypothetical_prices_usd):
        raise ToolError('Target ARR must cover operating ARR; hypothetical prices must be positive and finite.', code='invalid_args')
    if any(m < 0 or m > 36 for m in req.delay_months):
        raise ToolError('Delay months must be between zero and 36.', code='invalid_args')
    shares = Decimal(req.latest_outstanding_shares)
    remaining = req.atm_authority_usd_m - req.atm_gross_sold_usd_m
    target_funding = req.remaining_capex_usd_m - req.identified_funding_usd_m
    incremental = req.target_arr_usd_m - req.operating_arr_usd_m
    dilution, delays = [], []
    for price in req.hypothetical_prices_usd:
        new = remaining * 1_000_000 / price
        dilution.append({'hypothetical_price_usd': str(price), 'new_shares': str(new),
            'share_count_growth_pct': str(new / shares * 100),
            'existing_owner_dilution_pct': str(new / (shares + new) * 100)})
    for months in req.delay_months:
        delays.append({'delay_months': months, 'incremental_arr_capacity_timing_usd_m': str(incremental * months / 12)})
    def fmt(value):
        return f'{Decimal(value):,.2f}'
    table = '| Hypothetical price ($/share) | New shares (million) | Share-count growth | Existing-owner dilution |\n|---:|---:|---:|---:|\n'
    table += '\n'.join(f"| {fmt(r['hypothetical_price_usd'])} | {fmt(Decimal(r['new_shares'])/1_000_000)} | {fmt(r['share_count_growth_pct'])}% | {fmt(r['existing_owner_dilution_pct'])}% |" for r in dilution)
    timing = '| Delay (months) | Incremental ARR-capacity timing proxy ($m) |\n|---:|---:|\n'
    timing += '\n'.join(f"| {r['delay_months']} | {fmt(r['incremental_arr_capacity_timing_usd_m'])} |" for r in delays)
    output = {'remaining_atm_usd_m': str(remaining), 'target_funding_usd_m': str(target_funding),
        'target_funding_pct_capex': str(target_funding / req.remaining_capex_usd_m * 100),
        'remaining_atm_pct_target_funding': str(remaining / target_funding * 100) if target_funding else None,
        'net_share_count_growth_pct': str((shares / req.prior_outstanding_shares - 1) * 100),
        'fixed_holder_net_ownership_reduction_pct': str((1 - Decimal(req.prior_outstanding_shares) / shares) * 100),
        'incremental_arr_anchor_usd_m': str(incremental), 'dilution_scenarios': dilution,
        'delay_scenarios': delays, 'canonical_dilution_table': table, 'canonical_delay_table': timing,
        'assumptions': req.assumptions,
        'qualification': 'Conditional gross issuance arithmetic, no fees/buybacks/conversions; fixed holder sells no shares. '
            'Delay proxy assumes an unchanged operating base and a full incremental step; not lost GAAP revenue, cash or a forecast. '
            'The combined funding bucket is not freely available liquidity. Source IDs do not validate input semantics. '
            'Existing ATM authority is not a commitment to issue; capped calls on convertibles do not offset ATM issuance.'}
    return ToolResult(data=output, inputs=req.source_evidence_ids,
        provenance=ctx.prov('typed research risk scenarios', method='Decimal arithmetic and canonical table rendering'))


class Calculation(Req):
    name: str = Field(min_length=1, max_length=100)
    expression: str = Field(max_length=300)
    unit: str = Field(max_length=100)


class CalculateReq(Req):
    values: dict = Field(default_factory=dict)
    calculations: list[Calculation] = Field(min_length=1, max_length=12)
    source_evidence_ids: list[str] = Field(min_length=1, max_length=30)
    assumptions: dict[str, str] = Field(default_factory=dict)


@tool('research_calculate', request=CalculateReq, family='compute', evidence=True, private_evidence_output=True,
      max_calls=8, description='Ordered deterministic arithmetic for funding, timing and dilution research. Later calculations can reference earlier calculation names. Supply exact source evidence IDs, named values and explicit scenario assumptions. Does not value securities or forecast outcomes. Values can use prev:ev-... references.')
def research_calculate(ctx: ToolContext, req: CalculateReq):
    for identifier in req.source_evidence_ids:
        check_evidence(ctx, identifier)
    if len({c.name for c in req.calculations}) != len(req.calculations):
        raise ToolError('Calculation names must be unique', code='invalid_args')
    values = {key: float(value) for key, value in req.values.items()}
    if any(row.name in values for row in req.calculations):
        raise ToolError('Calculation names must not overwrite source inputs', code='invalid_args')
    working, output = dict(values), {}
    for row in req.calculations:
        try:
            value = safe_eval(row.expression, working)
        except ArithmeticError as exc:
            raise ToolError(f'{row.name}: {exc}', code='invalid_args', retry='change_request') from exc
        output[row.name] = {'value': value, 'unit': row.unit, 'expression': row.expression}
        working[row.name] = value
    return ToolResult(data={'calculations': output, 'values': values, 'assumptions': req.assumptions,
        'qualification': 'Conditional arithmetic over supplied inputs; scenarios are not probabilities, current prices or forecasts. Source IDs establish lineage, not automatic semantic validation of each supplied value.'},
        inputs=req.source_evidence_ids, provenance=ctx.prov('deterministic research calculator', method='restricted Python AST'))


class Requirement(Req):
    question: str = Field(min_length=1, max_length=500)
    source_evidence_ids: list[str] = Field(min_length=1, max_length=20)
    calculation_evidence_ids: list[str] = Field(default_factory=list, max_length=10)
    numeric: bool = False
    limitation: str = Field(default='', max_length=1000)


class ReviewReq(Req):
    objective: str = Field(min_length=1, max_length=1000)
    requirements: list[Requirement] = Field(min_length=1, max_length=10)
    critical_review_evidence_id: str
    financial_review_evidence_id: str | None = None
    unresolved: list[str] = Field(default_factory=list, max_length=20)


@tool('research_review_gate', request=ReviewReq, family='compute', evidence=True, private_evidence_output=True,
      max_calls=4, description='Check research completion against explicit goal questions: source/domain-record lineage, calculations for numeric conclusions, and distinct validated financial and skeptical specialist checks. Records limitations; never approves a trade/publication or claims semantic truth from citation presence.')
def research_review_gate(ctx: ToolContext, req: ReviewReq):
    identifiers = {req.critical_review_evidence_id}
    if req.financial_review_evidence_id:
        identifiers.add(req.financial_review_evidence_id)
    for row in req.requirements:
        identifiers.update(row.source_evidence_ids)
        identifiers.update(row.calculation_evidence_ids)
    with SessionLocal() as db:
        for identifier in identifiers:
            check_evidence(ctx, identifier, db=db)
        rows = {identifier: db.get(Evidence, identifier) for identifier in identifiers}
        def source_backed(identifier, seen=None):
            seen = set(seen or ())
            if identifier in seen or len(seen) > 40:
                return False
            seen.add(identifier)
            ev = rows.get(identifier) or db.get(Evidence, identifier)
            if not ev:
                return False
            value = ev.value if isinstance(ev.value, dict) else {}
            output = value.get('output') or {}
            domain = value.get('tool') == 'get_portfolio_snapshot' or (
                value.get('tool') == 'portfolio_read' and output.get('operation_id') in (
                    'portfolio.portfolio_summary.get', 'portfolio.snapshot_positions.get', 'portfolio.portfolio_context.get'))
            if domain:
                from services.investments.chat_operations import retained_access
                retained_access(db, output)
            return bool(ev.source_item_id or domain or any(source_backed(i, seen) for i in (ev.inputs or [])))
        checked = []
        for row in req.requirements:
            source_ok = all(source_backed(i) for i in row.source_evidence_ids)
            calculations_ok = all((rows[i].value or {}).get('tool') in ('research_calculate', 'research_risk_scenarios', 'calc') for i in row.calculation_evidence_ids)
            complete = source_ok and (not row.numeric or bool(row.calculation_evidence_ids) and calculations_ok)
            checked.append({'question': row.question, 'complete': complete, 'source_lineage': source_ok,
                'calculation_lineage': calculations_ok and bool(row.calculation_evidence_ids), 'limitation': row.limitation})
        review = rows[req.critical_review_evidence_id].value or {}
        output = review.get('output') or {}
        structured = output.get('structured') or {}
        critical_ok = review.get('tool') == 'task' and output.get('agent') in ('thesis_analyst', 'market_analyst') and structured.get('status') in ('complete', 'needs_input') and bool(structured.get('findings') or structured.get('contradictions')) and not output.get('abstained') and not output.get('stopped')
        financial_ok = False
        if req.financial_review_evidence_id:
            financial = rows[req.financial_review_evidence_id].value or {}
            result = financial.get('output') or {}
            data = result.get('structured') or {}
            financial_ok = req.financial_review_evidence_id != req.critical_review_evidence_id and financial.get('tool') == 'task' and result.get('agent') in ('fundamentals_analyst', 'market_analyst') and data.get('status') in ('complete', 'needs_input') and bool(data.get('findings')) and not result.get('abstained') and not result.get('stopped')
    data = {'objective': req.objective, 'status': 'complete' if all(row['complete'] for row in checked) and critical_ok and (financial_ok or not any(row.numeric for row in req.requirements)) else 'incomplete',
        'requirements': checked, 'structured_critical_review_valid': critical_ok, 'unresolved': req.unresolved,
        'structured_financial_review_valid': financial_ok,
        'semantic_review': 'not_checked', 'delivery_acceptance': 'requires_final_answer_review',
        'qualification': 'Mechanical retained-source/authorized-domain-record and completion checks only. A human still reviews semantic support, assumptions, usefulness and any proposed action. This does not independently approve research or publication.'}
    return ToolResult(data=data, inputs=sorted(identifiers), summary=data, provenance=ctx.prov('research completion checks'))
