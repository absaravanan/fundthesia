"""Render selected model results with paths into the original immutable run bundle."""


def render(inputs, text, number):
    lines = ['', '## Selected valuation runs']
    if not inputs.get('valuation_runs'):
        lines.append('No valuation runs were selected; valuation coverage is not complete.')
    for index, run in enumerate(inputs.get('valuation_runs', [])):
        prefix = f'valuation_runs[{index}]'
        model, result = run['inputs']['model'], run['result']
        definition = model['definition']
        lines.extend(metadata(run, model['title'], text))
        lines.extend([f"Template: {text(definition['template'])} · Currency: {text(definition['currency'])} · Calculation state: {text(result['status'])}",
            f"Calculation version: {text(result['calculation_version'])}", text(result.get('method')),
            'Case values are analyst assumptions. Case weights, when entered, are judgments rather than calibrated probabilities.'])
        if definition['template'] == 'equity_multiple/v1':
            lines.extend([f"Earnings basis: {text(definition['earnings_basis'])}; earnings period end {definition['earnings_period_end']}; exit date {definition['exit_date']}.",
                f"Diluted share basis: {text(definition['share_basis'])}"])
            for case_index, case in enumerate(definition['cases']):
                path = f'{prefix}.inputs.model.definition.cases[{case_index}]'
                lines.append(f"- Analyst {text(case['name'])} inputs: total earnings {number(path + '.earnings', case['earnings'])}; diluted shares {number(path + '.diluted_shares', case['diluted_shares'])}; exit multiple {number(path + '.exit_multiple', case['exit_multiple'])}; interim distributions per share {number(path + '.interim_distributions_per_share', case['interim_distributions_per_share'])}. Rationale: {text(case['rationale'])}")
                weight(lines, case, path, definition, text, number)
            lines.extend(['', '| Analyst case | Diluted EPS | Exit price | Wealth at exit | Total return | Annualized terminal-equivalent return |', '| --- | --- | --- | --- | --- | --- |'])
            for case_index, case in enumerate(result['cases']):
                path = f'{prefix}.result.cases[{case_index}]'
                values = [text(case['name']), *[number(path + '.' + key, case[key], percentage=key in ('total_return', 'annualized_terminal_equivalent_return')) for key in ('eps', 'exit_price', 'terminal_equivalent_wealth', 'total_return', 'annualized_terminal_equivalent_return')]]
                lines.append('| ' + ' | '.join(values) + ' |')
            if result.get('weighted_terminal_wealth') is not None:
                lines.append('Analyst-weighted terminal wealth: ' + number(prefix + '.result.weighted_terminal_wealth', result['weighted_terminal_wealth']) + '. Annualized case returns are not averaged.')
            sensitivity(lines, result, prefix, 'exit_price', 'exit_price_change_from_base', text, number)
        else:
            lines.extend([f"DCF valuation date: {definition['valuation_date']} · Basis: {text(definition['cash_flow_basis'])} · Convention: {text(definition['discounting'])}",
                f"Diluted share basis: {text(definition['share_basis'])}", f"Bridge rationale (analyst judgment): {text(definition['bridge_rationale'])}",
                f"Terminal normalization rationale (analyst judgment): {text(definition['terminal_rationale'])}",
                'The value per share is a present value. Its gap to market price is not a forecast return or annualized performance.'])
            for case_index, case in enumerate(definition['cases']):
                path = f'{prefix}.inputs.model.definition.cases[{case_index}]'
                lines.extend(['', f"**Analyst {text(case['name'])} DCF inputs**", text(case['rationale']),
                    f"WACC {number(path + '.discount_rate', case['discount_rate'], percentage=True)}; terminal growth {number(path + '.terminal_growth', case['terminal_growth'], percentage=True)}; normalized annual terminal FCFF {number(path + '.terminal_cash_flow', case['terminal_cash_flow'])}.",
                    f"Net debt {number(path + '.net_debt', case['net_debt'])}; other nonoperating assets {number(path + '.nonoperating_assets', case['nonoperating_assets'])}; minority interest {number(path + '.minority_interest', case['minority_interest'])}; preferred equity {number(path + '.preferred_equity', case['preferred_equity'])}; other senior claims {number(path + '.other_claims', case['other_claims'])}; diluted shares {number(path + '.diluted_shares', case['diluted_shares'])}."])
                weight(lines, case, path, definition, text, number)
                for flow_index, flow in enumerate(case['cash_flows']):
                    lines.append(f"- FCFF on {flow['payment_date']}: {number(path + f'.cash_flows[{flow_index}].amount', flow['amount'])}.")
            lines.extend(['', '| Analyst case | Operating enterprise value | Present terminal value | Residual equity value | Present value / diluted share | Gap to market price |', '| --- | --- | --- | --- | --- | --- |'])
            for case_index, case in enumerate(result['cases']):
                path = f'{prefix}.result.cases[{case_index}]'
                values = [text(case['name']), *[number(path + '.' + key, case[key], percentage=key == 'valuation_gap_to_price') for key in ('enterprise_value', 'present_terminal_value', 'residual_equity_value', 'value_per_share', 'valuation_gap_to_price')]]
                lines.append('| ' + ' | '.join(values) + ' |')
            if result.get('weighted_value_per_share') is not None:
                lines.append('Analyst-weighted present value per diluted share: ' + number(prefix + '.result.weighted_value_per_share', result['weighted_value_per_share']) + '.')
            sensitivity(lines, result, prefix, 'value_per_share', 'value_change_from_base', text, number)
        comparison(lines, result, prefix, text, number)
        for missing in result.get('missing_inputs', []):
            lines.append('- Incomplete input: ' + text(missing))
        lines.extend('- Model limitation: ' + text(item) for item in result['limitations'])
    lines.extend(['', '## Selected portfolio scenario runs'])
    if not inputs.get('scenario_runs'):
        lines.append('No portfolio scenario runs were selected; sizing and stress coverage is not complete.')
    for index, run in enumerate(inputs.get('scenario_runs', [])):
        prefix = f'scenario_runs[{index}]'
        scenario, result = run['inputs']['scenario'], run['result']
        definition = scenario['definition']
        lines.extend(metadata(run, scenario['title'], text))
        lines.extend([f"State: {text(result['status'])} · Calculation version: {text(result['calculation_version'])}",
            f"Explicit analyst NAV {number(prefix + '.inputs.scenario.definition.nav', definition['nav'])} {text(definition['base_currency'])}; NAV as of {definition['nav_as_of']}; stress horizon {number(prefix + '.inputs.scenario.definition.horizon_days', definition['horizon_days'])} days.",
            f"NAV rationale (analyst judgment): {text(definition['nav_rationale'])}", text(result['method']),
            f"Coverage: {text(result['coverage']['holdings_scope'])}; unknown remainder {number(prefix + '.result.coverage.unknown_remainder_fraction', result['coverage']['unknown_remainder_fraction'], percentage=True)}.",
            f"Funding reconciled: {text(result['funding']['reconciled'])}; net weight change {number(prefix + '.result.funding.net_weight_change', result['funding']['net_weight_change'], percentage=True)}.",
            '', '| Instrument | Current weight | Proposed weight | Weight change | Hypothetical value change in base currency |', '| --- | --- | --- | --- | --- |'])
        for position_index, position in enumerate(result['positions']):
            path = f'{prefix}.result.positions[{position_index}]'
            values = [text(position['ticker'] or position['name']), *[number(path + '.' + key, position[key], percentage=key != 'hypothetical_trade_base_value') for key in ('current_weight', 'proposed_weight', 'weight_change', 'hypothetical_trade_base_value')]]
            lines.append('| ' + ' | '.join(values) + ' |')
        lines.append('')
        for position in result['positions']:
            if position['funding_rationale']:
                lines.append('Funding rationale for ' + text(position['ticker'] or position['name']) + ' (analyst judgment): ' + text(position['funding_rationale']))
        for case_index, case in enumerate(result['cases']):
            path = f'{prefix}.result.cases[{case_index}]'
            lines.extend(['', f"**{text(case['name'])} — {text(case['scope'].replace('_', ' '))}**", 'Stress rationale (user assumption): ' + text(case['rationale']),
                f"Known-sleeve contribution: {number(path + '.known_current_contribution', case['known_current_contribution'], percentage=True)} → {number(path + '.known_proposed_contribution', case['known_proposed_contribution'], percentage=True)}; change {number(path + '.known_contribution_change', case['known_contribution_change'], percentage=True)}.",
                f"Hypothetical total portfolio return: {number(path + '.current_portfolio_return', case['current_portfolio_return'], percentage=True)} → {number(path + '.proposed_portfolio_return', case['proposed_portfolio_return'], percentage=True)}."])
            if case['scope'] != 'total_portfolio':
                lines.append('Total-fund stress return is unavailable: undisclosed holdings and missing price/shock inputs are not assigned zero or normalized away.')
            # Carry the actual selected shock assumptions beside the consequences.
            original = definition['cases'][case_index]
            for shock_index, shock in enumerate(original['shocks']):
                shock_path = f'{prefix}.inputs.scenario.definition.cases[{case_index}].shocks[{shock_index}]'
                lines.append(f"- {text(shock['instrument_id'])}: local total-return shock {number(shock_path + '.local_total_return', shock['local_total_return'], percentage=True)} in {text(shock['currency'])}; FX-return shock {number(shock_path + '.fx_return', shock['fx_return'], percentage=True)}.")
        mandate = run['inputs']['mandate']
        lines.append(f"Frozen mandate: {text(mandate['id']) if mandate else 'Unconfigured'} · Constraint result: {text(result['constraints']['status'])}.")
        lines.append(text(result['constraints']['message']))
        for check_index, check in enumerate(result['constraints']['checks']):
            if check['status'] == 'within_limit':
                continue
            path = f'{prefix}.result.constraints.checks[{check_index}]'
            lines.append(f"- {text(check['rule'].replace('_', ' '))} · {text(check.get('subject') or 'Fund')}: {text(check['status'])}; proposed {number(path + '.proposed', check.get('proposed'))}; limit {number(path + '.limit', check.get('limit'))}. Values are fractions of NAV or trade/ADV ratios as named by the rule.")
        for blocker in result['blockers']:
            lines.append(f"- Incomplete input for {text(blocker['instrument_id'])}: {text(blocker['reason'])}")
        lines.append('Covariance risk estimate: ' + text(result['risk_estimate']['status']) + '. ' + text(result['risk_estimate']['reason']))
        risk = result['risk_estimate']
        if risk.get('dataset_id'):
            path = prefix + '.result.risk_estimate'
            lines.extend([f"Return dataset: {text(risk['dataset_id'])}; source {text(risk['source_name'])}; basis {text(risk['return_basis'])}; calendar {text(risk['calendar'])}; timezone {text(risk['valuation_timezone'])}.",
                'Aligned periods: ' + number(path + '.sample_size', risk['sample_size']) + ' of ' + number(path + '.declared_period_count', risk['declared_period_count']) + ' declared; required minimum: ' + number(path + '.minimum_periods', risk['minimum_periods']) + '. Missing assets: ' + text(', '.join(risk['missing_instruments']) or 'None') + '.',
                'Current period volatility: ' + number(path + '.current_period_volatility', risk['current_period_volatility'], percentage=True) + '; proposed: ' + number(path + '.proposed_period_volatility', risk['proposed_period_volatility'], percentage=True) + '; change: ' + number(path + '.period_volatility_change', risk['period_volatility_change'], points=True) + '.',
                'Current annualized volatility: ' + number(path + '.current_annualized_volatility', risk['current_annualized_volatility'], percentage=True) + '; proposed: ' + number(path + '.proposed_annualized_volatility', risk['proposed_annualized_volatility'], percentage=True) + '.'])
            if risk['annualization']:
                lines.append('Selected periods per year: ' + number(path + '.annualization.periods_per_year', risk['annualization']['periods_per_year']) + '; rationale: ' + text(risk['annualization']['rationale']))
            if risk['covered_sleeve']:
                lines.append('Full-portfolio volatility is unavailable. Covered-instrument period volatility, without normalizing weights: current ' + number(path + '.covered_sleeve.current_period_volatility', risk['covered_sleeve']['current_period_volatility'], percentage=True) + '; proposed ' + number(path + '.covered_sleeve.proposed_period_volatility', risk['covered_sleeve']['proposed_period_volatility'], percentage=True) + '.')
            for window_key in ('source_window', 'estimation_window'):
                if risk[window_key]:
                    lines.append(text(window_key.replace('_', ' ')) + ': ' + text(risk[window_key]['start']) + ' to ' + text(risk[window_key]['end']))
            lines.extend('Risk input/method qualification: ' + text(warning) for warning in risk['warnings'])
        lines.extend('- Scenario limitation: ' + text(item) for item in result['limitations'])
    return lines


def metadata(run, title, text):
    lines = ['', '### ' + text(title), f"Selected frozen run: {run['id']} · Recorded: {run['recorded_at']} · Knowledge cutoff: {run['knowledge_cutoff']}",
        f"Run holdings snapshot: {run['inputs']['snapshot']['id']}; holdings effective {run['inputs']['snapshot']['effective_at']}."]
    if run['inputs']['sample_inputs']:
        lines.append('Sample model inputs are present.')
    if not run['uses_report_snapshot']:
        lines.append('Different holdings snapshot: this run is historical context, has not been rebased and must not be combined as a current-portfolio estimate.')
    lines.extend('Input review at report cutoff: ' + text(warning['message']) for warning in run['dependency_status_at_report_cutoff']['warnings'])
    return lines


def weight(lines, case, path, definition, text, number):
    if case['weight'] is not None:
        lines.append('Analyst case weight: ' + number(path + '.weight', case['weight'], percentage=True) + '; rationale: ' + text(definition['weights_rationale']))


def sensitivity(lines, result, prefix, value_key, change_key, text, number):
    if not result['sensitivity']:
        return
    lines.extend(['', '| Isolated input change | Selected value | Calculated value / share | Change from base |', '| --- | --- | --- | --- |'])
    for index, row in enumerate(result['sensitivity']):
        path = f'{prefix}.result.sensitivity[{index}]'
        value = number(path + '.' + value_key, row.get(value_key))
        if row.get('status') == 'invalid':
            value = 'Invalid: ' + text(row['reason'])
        lines.append('| ' + ' | '.join([text(row['field'].replace('_', ' ')), number(path + '.input', row['input']), value, number(path + '.' + change_key, row.get(change_key))]) + ' |')
    lines.append('Each sensitivity changes one base-case input. Rows are not joint scenarios.')


def comparison(lines, result, prefix, text, number):
    change = result.get('comparison_to_previous_model')
    if not change:
        return
    path = prefix + '.result.comparison_to_previous_model'
    lines.extend(['', '**Changes from the previous model revision**', text(change['explanation'])])
    for index, item in enumerate(change['changed_inputs']):
        item_path = path + f'.changed_inputs[{index}]'
        if item['field'] == 'cash_flows':
            lines.append('- Changed cash flow schedule for analyst ' + text(item['case']) + ':')
            for side in ('before', 'after'):
                for flow_index, flow in enumerate(item[side]):
                    lines.append(f"  {text(side)} {flow['payment_date']}: {number(item_path + f'.{side}[{flow_index}].amount', flow['amount'])}.")
        else:
            percentage = item['field'] in ('discount_rate', 'terminal_growth')
            lines.append('- ' + text(item['case']) + ' / ' + text(item['field'].replace('_', ' ')) + ': ' +
                number(item_path + '.before', item['before'], percentage=percentage) + ' → ' + number(item_path + '.after', item['after'], percentage=percentage) + '.')
    if change['cases']:
        lines.extend(['', '| Analyst case | Previous value / share | Revised value / share | Change |', '| --- | --- | --- | --- |'])
        for index, row in enumerate(change['cases']):
            row_path = path + f'.cases[{index}]'
            fields = ('before_exit_price', 'after_exit_price', 'exit_price_change') if 'before_exit_price' in row else ('before_value_per_share', 'after_value_per_share', 'value_change')
            lines.append('| ' + ' | '.join([text(row['name']), *[number(row_path + '.' + field, row[field]) for field in fields]]) + ' |')
