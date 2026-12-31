"""Qualified provider-performance claims with paths into the frozen report input bundle."""


def render(inputs, text, number):
    lines = ['', '## Imported official performance (provider-reported)']
    if not inputs.get('performance_records'):
        lines.append('No accepted provider performance records were selected. No official fund or benchmark return is included; an absent benchmark is unavailable, not zero.')
        lines.append('Hypothetical valuation and stress results are not official performance. No internal transaction-aware performance is reconstructed.')
        return lines
    lines.append('Each selected source record is reported separately, under its own dated window and conventions. Returns from separate provider records are not averaged or combined. Current accepted holdings weights are not used to reconstruct these returns or contributions.')
    for index, record in enumerate(inputs['performance_records']):
        path = f'performance_records[{index}]'
        summary, source = record['summary'], record['inputs']
        conventions = source['metadata']['conventions']
        benchmark = source['benchmark']['settings']
        lines.extend(['', '### ' + text(source['title']),
            f"Source: {text(source['provider']['settings']['name'])} · Accepted record {record['id']} · Accepted {record['recorded_at']} by {text(record['accepted_by'])}.",
            f"Selected valuation window: {summary['start']} → {summary['end']} · Currency: {text(conventions['currency'])}.",
            f"Method: {text(summary['method'])} · Calculation version: {text(summary['calculation_version'])}.",
            f"Frozen benchmark: {text(benchmark['benchmark_name']) if benchmark['benchmark_code'] else 'Unconfigured'}; provider benchmark code: {text(benchmark['benchmark_code']) if benchmark['benchmark_code'] else 'Unconfigured'}.",
            f"Fund fee treatment: {text(conventions['fee_basis'].replace('_', ' '))}; benchmark fee treatment: {text(conventions['benchmark_fee_basis'].replace('_', ' '))}.",
            f"Corporate actions and distributions: {text(conventions['corporate_actions'])}", f"FX treatment: {text(conventions['fx_treatment'])}",
            f"Valuation calendar: {text(conventions['calendar'])}; timezone: {text(conventions['valuation_timezone'])}."])
        if source['sample_inputs']:
            lines.append('**Sample provider performance inputs are present.**')
        if record['outside_reporting_window']:
            lines.append('Historical performance context: the selected provider window begins before this meeting brief\'s reporting window. It is not a return for the brief\'s more recent reporting period.')
        lines.extend([f"Eligible linked fund return: {number(path + '.summary.fund_return', summary['fund_return'], percentage=True)}; eligible linked benchmark return: {number(path + '.summary.benchmark_return', summary['benchmark_return'], percentage=True)}; arithmetic active difference: {number(path + '.summary.active_return', summary['active_return'], points=True)}.",
            text(summary['active_method']) + '.',
            f"Contiguous selected source window: {text(summary['window_contiguous'])}; source period count: {number(path + '.summary.period_count', summary['period_count'])}.",
            f"Minimum provider-reported known weight coverage: {number(path + '.summary.coverage.covered_weight_fraction', summary['coverage']['covered_weight_fraction'], percentage=True)}; minimum priced coverage: {number(path + '.summary.coverage.priced_weight_fraction', summary['coverage']['priced_weight_fraction'], percentage=True)}."])
        if summary['fund_return'] is None:
            lines.append('Full-fund return is unavailable for this selected window. Partial/unknown weights, missing prices or returns, and unmatched source boundaries are not filled with zero or normalized away.')
        if summary['benchmark_return'] is None or summary['active_return'] is None:
            lines.append('Active comparison is unavailable unless both fund and benchmark cover the exact selected window with eligible values and compatible frozen conventions. A missing benchmark is not zero.')
        lines.extend(['', '| Source valuation dates | Provider return | Return scope | Known weights | Priced weights | Provider benchmark | Benchmark known / priced |', '| --- | --- | --- | --- | --- | --- | --- |'])
        for period_index, period in enumerate(summary['periods']):
            period_path = path + f'.summary.periods[{period_index}]'
            lines.append('| ' + ' | '.join([f"{period['start']} → {period['end']}", number(period_path + '.fund_return', period['fund_return'], percentage=True),
                text(period['return_scope'].replace('_', ' ')), number(period_path + '.covered_weight_fraction', period['covered_weight_fraction'], percentage=True),
                number(period_path + '.priced_weight_fraction', period['priced_weight_fraction'], percentage=True), number(period_path + '.benchmark_return', period['benchmark_return'], percentage=True),
                number(period_path + '.benchmark_covered_fraction', period['benchmark_covered_fraction'], percentage=True) + ' / ' + number(period_path + '.benchmark_priced_fraction', period['benchmark_priced_fraction'], percentage=True)]) + ' |')
        for period_index, period in enumerate(summary['periods']):
            period_path = path + f'.summary.periods[{period_index}]'
            lines.extend(['', f"**Provider period contributions: {period['start']} → {period['end']} · {text(period['contribution_scope'])}**",
                'These are the provider\'s arithmetic period contributions, not contributions linked across periods, current-weight estimates, Brinson allocation/selection effects or factor attribution.',
                '', '| Instrument | Provider period contribution |', '| --- | --- |'])
            for contribution_index, contribution in enumerate(period['contributions']):
                lines.append('| ' + text(contribution['instrument_name']) + ' | ' + number(period_path + f'.contributions[{contribution_index}].contribution_fraction', contribution['contribution_fraction'], percentage=True) + ' |')
            lines.extend(['', 'Explicit provider residual: ' + number(period_path + '.residual_fraction', period['residual_fraction'], percentage=True) + '.'])
        lines.extend('Input review at report cutoff: ' + text(warning) for warning in record['dependency_warnings'])
        lines.extend('- Performance qualification: ' + text(qualification) for qualification in [*source['coverage_warnings'], *summary['limitations']])
        lines.extend([f"Captured source file: {text(source['source']['filename'])}; SHA-256 {text(source['source']['checksum'])}.",
            f"Source description (operator attribution): {text(source['source']['description'])}", f"Accepted source-content fingerprint: {record['content_hash']}."])
    return lines
