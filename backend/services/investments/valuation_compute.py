"""Deterministic equity multiple calculation over a fully frozen input bundle."""
from datetime import date
from decimal import Decimal, DecimalException, localcontext

from services.investments.valuation_expressions import Quantity, evaluate, schema

VERSION = 'equity-multiple/1'
FIELDS = ('earnings', 'diluted_shares', 'exit_multiple', 'interim_distributions_per_share')


def number(value):
    return format(value.quantize(Decimal('0.000000000001')), 'f')


def case_result(case, price, years, expressions):
    earnings, shares, multiple, distributions = (Decimal(case[field]) for field in FIELDS)
    eps = evaluate(expressions['eps'], {'earnings': Quantity(earnings, 'currency'), 'diluted_shares': Quantity(shares, 'shares')}, 'currency_per_share')
    exit_value = evaluate(expressions['exit_price'], {'eps': Quantity(eps, 'currency_per_share'), 'exit_multiple': Quantity(multiple, 'fraction')}, 'currency_per_share')
    terminal_wealth = evaluate(expressions['terminal_wealth'], {'exit_price': Quantity(exit_value, 'currency_per_share'), 'distributions': Quantity(distributions, 'currency_per_share')}, 'currency_per_share')
    gross = terminal_wealth / price
    return {'name': case['name'], 'eps': number(eps), 'exit_price': number(exit_value),
        'interim_distributions_per_share': number(distributions), 'terminal_equivalent_wealth': number(terminal_wealth),
        'total_return': number(gross - 1), 'annualized_terminal_equivalent_return': number(gross ** (1 / years) - 1)}


def _compute(inputs):
    definition, price = inputs['model']['definition'], inputs['price']
    missing = list(inputs.get('blockers', []))
    for case in definition['cases']:
        missing.extend(f"{case['name']}: {field} is missing" for field in FIELDS if case[field] is None)
    if price is None and not missing:
        missing.append('An eligible market-price observation is required')
    common = {'calculation_version': VERSION, 'status': 'incomplete' if missing else 'complete', 'missing_inputs': missing,
        'method': 'Diluted EPS = modeled total earnings / modeled diluted shares. Exit price = diluted EPS × exit multiple. Interim per-share distributions are carried to exit without reinvestment. Annualization uses actual calendar days / 365; it is a terminal-equivalent measure, not an IRR.',
        'limitations': ['Analyst bear/base/bull cases and optional weights are judgments, not calibrated probabilities.',
            'No taxes, transaction costs, reinvestment, interim cash-flow timing or FX forecast is modeled.',
            'This calculation is investment research, not an official performance record or trade instruction.'],
        'cases': [], 'sensitivity': [], 'weighted_terminal_wealth': None}
    if missing:
        return common
    with localcontext() as ctx:
        ctx.prec = 70
        years = Decimal((date.fromisoformat(definition['exit_date']) - date.fromisoformat(inputs['price_date'])).days) / Decimal(365)
        p = Decimal(price['value'])
        expressions = inputs.get('calculation_schema', schema(definition['template']))['expressions']
        computed = [case_result(case, p, years, expressions) for case in definition['cases']]
        base = next(case for case in definition['cases'] if case['name'] == 'base')
        base_result = next(case for case in computed if case['name'] == 'base')
        sensitivities = []
        for field, values in [('earnings', definition['sensitivity_earnings']), ('exit_multiple', definition['sensitivity_multiples']), ('diluted_shares', definition['sensitivity_shares'])]:
            for value in values:
                changed = case_result({**base, field: value}, p, years, expressions)
                sensitivities.append({'field': field, 'input': value, **changed,
                    'exit_price_change_from_base': number(Decimal(changed['exit_price']) - Decimal(base_result['exit_price']))})
        weighted = None
        if all(case['weight'] is not None for case in definition['cases']):
            # Weight full-precision outcomes before rounding; never average annualized returns.
            weighted = number(sum(Decimal(case['weight']) * (Decimal(case['earnings']) / Decimal(case['diluted_shares']) * Decimal(case['exit_multiple']) + Decimal(case['interim_distributions_per_share'])) for case in definition['cases']))
        return {**common, 'horizon_years': number(years), 'price': price['value'], 'currency': definition['currency'],
            'cases': computed, 'sensitivity': sensitivities, 'weighted_terminal_wealth': weighted}


def compute(inputs):
    if inputs['model']['definition']['template'] == 'equity_fcff_dcf/v1':
        from services.investments.valuation_dcf import compute as compute_dcf
        return compute_dcf(inputs)
    try:
        result = _compute(inputs)
        previous = inputs.get('previous_model')
        if previous:
            definition = inputs['model']['definition']
            original = previous['definition']
            changed = [{'case': case['name'], 'field': field, 'before': old[field], 'after': case[field]}
                for case in definition['cases'] for old in original['cases'] if case['name'] == old['name']
                for field in FIELDS if case[field] != old[field]]
            comparable = all(original[field] == definition[field] for field in ('currency', 'exit_date', 'earnings_basis', 'earnings_period_end'))
            before = _compute({**inputs, 'model': previous}) if comparable else None
            comparison = {'previous_revision_id': previous['id'], 'changed_inputs': changed, 'status': 'unavailable',
                'explanation': 'A comparable before/after valuation requires complete inputs and the same currency, earnings basis, earnings period and exit date.', 'cases': []}
            if result['status'] == 'complete' and before and before['status'] == 'complete':
                with localcontext() as ctx:
                    ctx.prec = 70
                    comparison.update(status='comparable', explanation='Both model revisions use the same selected price, FX conversion, snapshot and declared horizon. Only model assumptions differ.',
                        cases=[{'name': case['name'], 'before_exit_price': old['exit_price'], 'after_exit_price': case['exit_price'],
                            'exit_price_change': number(Decimal(case['exit_price']) - Decimal(old['exit_price']))}
                            for case in result['cases'] for old in before['cases'] if case['name'] == old['name']])
            result['comparison_to_previous_model'] = comparison
        return result
    except (DecimalException, OverflowError, ValueError):
        return {'calculation_version': VERSION, 'status': 'error', 'missing_inputs': [], 'cases': [], 'sensitivity': [],
            'weighted_terminal_wealth': None, 'limitations': ['The selected inputs exceed the supported numerical calculation range. Revise the extreme inputs or horizon.']}
