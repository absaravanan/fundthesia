"""Link qualified provider TWR periods; preserve period-level contribution provenance."""
from datetime import date
from decimal import Decimal, localcontext

from services.investments.valuation_compute import number


def summary(inputs, start=None, end=None):
    supplied = inputs['periods']
    start = start or date.fromisoformat(supplied[0]['start'])
    end = end or date.fromisoformat(supplied[-1]['end'])
    periods = [period for period in supplied if date.fromisoformat(period['start']) >= start and date.fromisoformat(period['end']) <= end]
    connected = bool(periods) and periods[0]['start'] == start.isoformat() and periods[-1]['end'] == end.isoformat() and all(left['end'] == right['start'] for left, right in zip(periods, periods[1:]))
    fund_complete = connected and all(period['return_scope'] == 'whole_fund' and period['fund_return'] is not None and Decimal(period['covered_weight_fraction'] or '-1') == 1 and Decimal(period['priced_weight_fraction'] or '-1') == 1 for period in periods)
    benchmark_complete = connected and bool(inputs['benchmark']['settings']['benchmark_code']) and all(period['benchmark_return'] is not None and Decimal(period['benchmark_covered_fraction'] or '-1') == 1 and Decimal(period['benchmark_priced_fraction'] or '-1') == 1 for period in periods)
    with localcontext() as context:
        context.prec = 70
        calculation_warnings = []
        def linked(key, complete):
            if not complete:
                return None
            result = Decimal(1)
            for period in periods:
                result *= 1 + Decimal(period[key])
                if abs(result) >= Decimal('1e18'):
                    calculation_warnings.append('The selected linked return exceeds the bounded numerical range; its result is unavailable without altering the provider period inputs')
                    return None
            return result - 1
        fund, benchmark = linked('fund_return', fund_complete), linked('benchmark_return', benchmark_complete)
        active = fund - benchmark if fund is not None and benchmark is not None else None
        coverage = {}
        for key in ('covered_weight_fraction', 'priced_weight_fraction'):
            coverage[key] = number(min(Decimal(period[key]) for period in periods)) if periods and all(period[key] is not None for period in periods) else None
        return {'method': 'Imported official performance (provider-reported time-weighted total returns)',
            'calculation_version': 'provider-twr-link/v1', 'start': str(start), 'end': str(end), 'period_count': len(periods),
            'fund_return': number(fund) if fund is not None else None, 'benchmark_return': number(benchmark) if benchmark is not None else None,
            'active_return': number(active) if active is not None else None, 'active_method': 'Arithmetic difference of eligible linked fund and benchmark returns over the identical window',
            'window_contiguous': connected, 'coverage': coverage, 'periods': periods,
            'limitations': [*calculation_warnings, 'Provider-reported data and operator authority/entitlement attestation; source files and conventions are preserved. No independent audit or GIPS compliance is asserted.',
                'Fund returns are geometrically linked only across exact contiguous eligible whole-fund periods. Unknown price or holdings coverage blocks a full-fund result.',
                'An absent, incomplete or incompatible benchmark yields an unavailable comparison, never a zero benchmark.',
                'Contributions are the provider\'s arithmetic period contributions. They are not linked across periods, calculated from current weights, Brinson effects or factor attribution.',
                'Fees, corporate actions, calendar and FX treatment follow the frozen provider conventions; no internal transaction-aware performance is reconstructed.']}
