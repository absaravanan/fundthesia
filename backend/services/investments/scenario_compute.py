"""Signed weight/contribution arithmetic; unknown sleeves are never normalized away."""
from decimal import Decimal, localcontext

from services.investments import risk_compute
from services.investments.valuation_compute import number

VERSION = 'listed-equity-cash-scenario/2'


def total(rows, field, gross=False, cash_only=False):
    return sum((abs(Decimal(row[field])) if gross else Decimal(row[field]) for row in rows if not cash_only or row['asset_class'] == 'cash'), Decimal(0))


def constraint_results(inputs, rows):
    mandate = inputs['mandate']
    if mandate is None:
        return {'status': 'unconfigured', 'checks': [], 'message': 'No fund mandate is configured; no mandate compliance is asserted'}
    rules, checks = mandate['rules'], []
    equities = [row for row in rows if row['asset_class'] != 'cash']
    partial = inputs['snapshot']['coverage']['holdings_scope'] != 'complete_snapshot'

    def check(name, current, proposed, limit, direction='max', unknown=False, subject=None):
        if limit is None:
            return
        threshold = Decimal(limit)
        breached = proposed > threshold if direction == 'max' else proposed < threshold
        # Known gross exposure is a lower bound. A proven maximum breach remains
        # actionable even when the unseen sleeve is unknown; net/minimum checks do not.
        status = 'unknown' if unknown and (direction == 'min' or not breached) else 'breach' if breached else 'within_limit'
        checks.append({'rule': name, 'subject': subject, 'current': number(current), 'proposed': number(proposed),
            'limit': limit, 'direction': direction, 'status': status, 'coverage': 'known_sleeve' if unknown else 'complete_inputs'})

    for row in equities:
        check('position_abs_weight', abs(Decimal(row['current_weight'])), abs(Decimal(row['proposed_weight'])), rules['max_position_abs_weight'], subject=row['instrument_id'])
    if partial and rules['max_position_abs_weight'] is not None:
        checks.append({'rule': 'unseen_position_limits', 'subject': None, 'status': 'unknown', 'coverage': 'undisclosed_holdings'})
    check('gross_exposure', total(equities, 'current_weight', gross=True), total(equities, 'proposed_weight', gross=True), rules['max_gross_exposure'], unknown=partial)
    # Net checks cannot infer unseen offsets or leverage.
    for key, direction in [('min_net_exposure', 'min'), ('max_net_exposure', 'max')]:
        check(key, total(equities, 'current_weight'), total(equities, 'proposed_weight'), rules[key], direction,
            unknown=partial)
        if partial and rules[key] is not None:
            checks[-1]['status'] = 'unknown'
    check('min_cash_weight', total(rows, 'current_weight', cash_only=True), total(rows, 'proposed_weight', cash_only=True), rules['min_cash_weight'], 'min', unknown=partial)
    for group in rules['groups']:
        members = set(group['instrument_ids'])
        classified = {identifier for entry in rules['groups'] if entry['kind'] == group['kind'] for identifier in entry['instrument_ids']}
        unknown = partial or any(row['asset_class'] != 'cash' and Decimal(row['proposed_weight']) != 0 and row['instrument_id'] not in classified for row in rows)
        matching = [row for row in rows if row['instrument_id'] in members]
        check(group['kind'] + '_gross_exposure', total(matching, 'current_weight', gross=True), total(matching, 'proposed_weight', gross=True), group['max_gross_weight'], unknown=unknown, subject=group['name'])
    if rules['max_trade_adv_fraction'] is not None:
        for row in rows:
            if row['asset_class'] == 'cash' or Decimal(row['weight_change']) == 0:
                continue
            if row['liquidity'] is None:
                checks.append({'rule': 'trade_adv_fraction', 'subject': row['instrument_id'], 'status': 'unknown', 'coverage': 'missing_eligible_liquidity_input'})
            else:
                participation = abs(Decimal(row['weight_change'])) * Decimal(inputs['scenario']['definition']['nav']) / Decimal(row['liquidity']['average_daily_value'])
                check('trade_adv_fraction', Decimal(0), participation, rules['max_trade_adv_fraction'], subject=row['instrument_id'])
    states = {row['status'] for row in checks}
    return {'status': 'breach' if 'breach' in states else 'unknown' if 'unknown' in states else 'within_configured_limits' if checks else 'no_limits_configured', 'checks': checks,
        'message': 'Checks cover explicitly configured rules only; they do not authorize a trade'}


def compute(inputs):
    with localcontext() as context:
        context.prec = 70
        definition, rows = inputs['scenario']['definition'], inputs['positions']
        funded = abs(total(rows, 'proposed_weight') - total(rows, 'current_weight')) <= Decimal('0.000000000001')
        complete = inputs['snapshot']['coverage']['holdings_scope'] == 'complete_snapshot' and abs(total(rows, 'current_weight') - 1) <= Decimal('0.000000000001')
        cases = []
        for case in definition['cases']:
            shocks = {shock['instrument_id']: shock for shock in case['shocks']}
            contributions, missing = [], []
            current_total, proposed_total = Decimal(0), Decimal(0)
            for row in rows:
                if Decimal(row['current_weight']) == Decimal(row['proposed_weight']) == 0:
                    continue
                shock = shocks.get(row['instrument_id'])
                if row['price'] is None or shock is None:
                    missing.append(row['instrument_id'])
                    continue
                fx_return = Decimal(shock['fx_return']) if shock['fx_return'] is not None else Decimal(0)
                stress_return = (1 + Decimal(shock['local_total_return'])) * (1 + fx_return) - 1
                current, proposed = Decimal(row['current_weight']) * stress_return, Decimal(row['proposed_weight']) * stress_return
                current_total += current
                proposed_total += proposed
                contributions.append({'instrument_id': row['instrument_id'], 'local_total_return': shock['local_total_return'], 'fx_return': shock['fx_return'],
                    'base_currency_return': number(stress_return), 'current_contribution': number(current), 'proposed_contribution': number(proposed), 'contribution_change': number(proposed - current)})
            current, proposed = current_total, proposed_total
            qualified = complete and funded and not missing and not inputs['blockers']
            cases.append({'name': case['name'], 'rationale': case['rationale'], 'contributions': contributions, 'missing_instruments': missing,
                'scope': 'total_portfolio' if qualified else 'known_sleeve', 'known_current_contribution': number(current) if contributions else None,
                'known_proposed_contribution': number(proposed) if contributions else None, 'known_contribution_change': number(proposed - current) if contributions else None,
                'current_portfolio_return': number(current) if qualified else None, 'proposed_portfolio_return': number(proposed) if qualified else None})
        constraints = constraint_results(inputs, rows)
        equities = [row for row in rows if row['asset_class'] != 'cash']
        return {'calculation_version': VERSION, 'status': ('complete' if complete else 'partial_coverage') if funded and not inputs['blockers'] and all(not case['missing_instruments'] for case in cases) else 'incomplete',
            'funding': {'reconciled': funded, 'net_weight_change': number(total(rows, 'proposed_weight') - total(rows, 'current_weight'))},
            'exposure': {'current_net': number(total(equities, 'current_weight')), 'proposed_net': number(total(equities, 'proposed_weight')),
                'current_gross': number(total(equities, 'current_weight', gross=True)), 'proposed_gross': number(total(equities, 'proposed_weight', gross=True)),
                'current_cash': number(total(rows, 'current_weight', cash_only=True)), 'proposed_cash': number(total(rows, 'proposed_weight', cash_only=True))},
            'positions': rows, 'cases': cases, 'constraints': constraints, 'blockers': inputs['blockers'],
            'coverage': {'holdings_scope': inputs['snapshot']['coverage']['holdings_scope'], 'full_weight_reconciliation': complete,
                'unpriced_instruments': [row['instrument_id'] for row in rows if row['price'] is None], 'unknown_remainder_fraction':
                    number(max(Decimal(0), 1 - total(rows, 'current_weight'))) if not complete and inputs['snapshot']['exposure_basis'] == 'long_only' else None},
            'risk_estimate': risk_compute.estimate(inputs, complete=complete and funded),
            'method': 'Frozen accepted weights × explicitly selected base-currency scenario total returns, using signed short exposure. FX combines multiplicatively with local total return. Partial coverage remains a known-sleeve contribution. Gross and net investment exposure exclude cash; funding reconciliation includes cash. Quantity changes are hypothetical NAV/price implications, not executable orders.',
            'limitations': ['User-defined shocks are assumptions, not predictions or calibrated probabilities.', 'NAV is an explicit analyst input; accepted weights and current prices are not an authoritative transaction/corporate-action reconciliation.',
                'No transaction costs, taxes, market impact, borrow availability, margin financing or trading authorization is modeled.',
                'A complete stress calculation does not imply a complete covariance-based risk estimate or mandate coverage.']}
