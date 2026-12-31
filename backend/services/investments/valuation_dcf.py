"""Versioned FCFF DCF: dated annual flows, explicit Gordon terminal and equity bridge."""
from datetime import date
from decimal import Decimal, DecimalException, localcontext

from services.investments.valuation_compute import number
from services.investments.valuation_expressions import Quantity, evaluate, schema

VERSION = 'equity-fcff-dcf/1'
FIELDS = ('discount_rate', 'terminal_growth', 'terminal_cash_flow', 'net_debt', 'nonoperating_assets',
    'minority_interest', 'preferred_equity', 'other_claims', 'diluted_shares')
METHOD = ('After-tax unlevered FCFF is discounted at a constant analyst-entered WACC using end-period payment dates and Actual/365 exponents. '
    'Terminal value at the final forecast date = normalized annual terminal FCFF × (1 + growth) / (WACC − growth). '
    'Equity = operating enterprise value − net debt + nonoperating assets − minority interest − preferred equity − other claims. '
    'All bridge values are as of the valuation date; negative net debt denotes net cash. Nonoperating assets must exclude cash already in net debt. '
    'Equity per diluted share is a present value, not a future price or annualized return.')


def case_value(case, definition, price, expressions):
    rate, growth = Decimal(case['discount_rate']), Decimal(case['terminal_growth'])
    if growth >= rate:
        raise ValueError('Terminal growth must be below the discount rate')
    start = date.fromisoformat(definition['valuation_date'])
    flows = []
    present_flows = Decimal(0)
    for flow in case['cash_flows']:
        years = Decimal((date.fromisoformat(flow['payment_date']) - start).days) / 365
        discount_factor = (1 + rate) ** years
        pv = Decimal(flow['amount']) / discount_factor
        present_flows += pv
        flows.append({'payment_date': flow['payment_date'], 'amount': flow['amount'], 'years': number(years),
            'discount_factor': number(discount_factor), 'present_value': number(pv)})
    terminal_next = Decimal(case['terminal_cash_flow']) * (1 + growth)
    terminal_value = evaluate(expressions['terminal_value'], {'terminal_cash_flow': Quantity(Decimal(case['terminal_cash_flow']), 'currency'), 'growth': Quantity(growth, 'fraction'), 'rate': Quantity(rate, 'fraction')}, 'currency')
    terminal_pv = terminal_value / discount_factor
    enterprise = present_flows + terminal_pv
    equity = evaluate(expressions['equity_bridge'], {'enterprise': Quantity(enterprise, 'currency'), **{field: Quantity(Decimal(case[field]), 'currency') for field in ('net_debt', 'nonoperating_assets', 'minority_interest', 'preferred_equity', 'other_claims')}}, 'currency')
    per_share = evaluate(expressions['value_per_share'], {'equity': Quantity(equity, 'currency'), 'diluted_shares': Quantity(Decimal(case['diluted_shares']), 'shares')}, 'currency_per_share') if equity > 0 else None
    return {'name': case['name'], 'present_cash_flows': number(present_flows), 'terminal_next_cash_flow': number(terminal_next),
        'terminal_value_at_horizon': number(terminal_value), 'present_terminal_value': number(terminal_pv),
        'terminal_fraction_of_enterprise': number(terminal_pv / enterprise) if enterprise > 0 else None,
        'enterprise_value': number(enterprise), 'residual_equity_value': number(equity),
        'value_per_share': number(per_share) if per_share is not None else None,
        'valuation_gap_to_price': number(per_share / price - 1) if per_share is not None else None,
        'interpretation': 'positive_residual_equity' if equity > 0 else 'non_positive_residual_equity',
        'cash_flow_schedule': flows}, per_share


def compute(inputs):
    definition = inputs['model']['definition']
    missing = list(inputs.get('blockers', []))
    for case in definition['cases']:
        missing.extend(f"{case['name']}: {field} is missing" for field in FIELDS if case[field] is None)
        missing.extend(f"{case['name']}: cash flow at {flow['payment_date']} is missing" for flow in case['cash_flows'] if flow['amount'] is None)
    if inputs['price'] is None and not missing:
        missing.append('An eligible market price is required for the valuation comparison')
    result = {'calculation_version': VERSION, 'template': definition['template'], 'status': 'incomplete' if missing else 'complete',
        'currency': definition['currency'], 'valuation_date': definition['valuation_date'], 'method': METHOD, 'missing_inputs': missing,
        'cases': [], 'sensitivity': [], 'weighted_value_per_share': None,
        'limitations': ['FCFF, WACC, terminal assumptions, debt bridge and case weights are analyst judgments; no probabilities are calibrated.',
            'A present-value gap to market price is not a forecast return. No interim investor distribution or return annualization is calculated.',
            'The equity bridge requires consistent scope and no double counting of cash, nonoperating assets or senior claims.',
            'Nonpositive residual equity leaves per-share valuation and the price gap unavailable; residuals are retained without silently flooring them.',
            'Only end-period annual FCFF and a constant WACC/Gordon terminal stream are supported. No mid-year convention, changing discount rates or FCFE substitution is applied.']}
    if missing:
        return result
    try:
        with localcontext() as ctx:
            ctx.prec = 70
            price = Decimal(inputs['price']['value'])
            expressions = inputs.get('calculation_schema', schema(definition['template']))['expressions']
            computed = [case_value(case, definition, price, expressions) for case in definition['cases']]
            base = next(case for case in definition['cases'] if case['name'] == 'base')
            base_value = next(value for row, value in computed if row['name'] == 'base')
            sensitivities = []
            for field, values in [('discount_rate', definition['sensitivity_discount_rates']), ('terminal_growth', definition['sensitivity_growth_rates']), ('diluted_shares', definition['sensitivity_shares'])]:
                for value in values:
                    changed = {**base, field: value}
                    if Decimal(changed['terminal_growth']) >= Decimal(changed['discount_rate']):
                        sensitivities.append({'field': field, 'input': value, 'status': 'invalid', 'reason': 'Terminal growth must be below WACC', 'value_per_share': None, 'value_change_from_base': None})
                        continue
                    row, per_share = case_value(changed, definition, price, expressions)
                    sensitivities.append({'field': field, 'input': value, 'status': 'computed', **row,
                        'value_change_from_base': number(per_share - base_value) if per_share is not None and base_value is not None else None})
            weighted = None
            if all(case['weight'] is not None for case in definition['cases']) and all(value is not None for _, value in computed):
                weighted = number(sum(Decimal(case['weight']) * value for case in definition['cases'] for row, value in computed if row['name'] == case['name']))
            result.update(cases=[row for row, _ in computed], sensitivity=sensitivities, weighted_value_per_share=weighted)
            previous = inputs.get('previous_model')
            if previous:
                result['comparison_to_previous_model'] = comparison(inputs, result, price, expressions)
            return result
    except (DecimalException, OverflowError, ValueError):
        return {**result, 'status': 'error', 'cases': [], 'sensitivity': [], 'limitations': [*result['limitations'], 'Inputs exceed the supported numerical range or violate the positive discount spread.']}


def comparison(inputs, current, price, expressions):
    definition, previous = inputs['model']['definition'], inputs['previous_model']
    original = previous['definition']
    comparable = original['template'] == definition['template'] and all(original[field] == definition[field] for field in ('currency', 'valuation_date', 'cash_flow_basis', 'discounting'))
    result = {'previous_revision_id': previous['id'], 'status': 'unavailable', 'cases': [], 'changed_inputs': [],
        'explanation': 'Comparison requires the same DCF template, valuation date, currency, cash flow basis and payment dates, using the same selected market price.'}
    if not comparable:
        return result
    for case in definition['cases']:
        old = next(case_ for case_ in original['cases'] if case_['name'] == case['name'])
        for field in (*FIELDS, 'cash_flows'):
            if case[field] != old[field]:
                result['changed_inputs'].append({'case': case['name'], 'field': field, 'before': old[field], 'after': case[field]})
        if [flow['payment_date'] for flow in old['cash_flows']] != [flow['payment_date'] for flow in case['cash_flows']]:
            return result
        if any(old[field] is None for field in FIELDS) or any(flow['amount'] is None for flow in old['cash_flows']):
            return result
    for case in original['cases']:
        before, value = case_value(case, original, price, expressions)
        after = next(row for row in current['cases'] if row['name'] == case['name'])
        result['cases'].append({'name': case['name'], 'before_value_per_share': before['value_per_share'],
            'after_value_per_share': after['value_per_share'], 'value_change': number(Decimal(after['value_per_share']) - value) if value is not None and after['value_per_share'] is not None else None})
    result.update(status='comparable', explanation='Both revisions use the same valuation date, payment schedule, market price and FX conversion. The changed model inputs are listed separately.')
    return result
