"""Sample covariance on one common set of observed base-currency return periods."""
from decimal import Decimal

import numpy as np

VERSION = 'aligned-sample-covariance/v1'


def scalar(value):
    return format(float(value), '.17g')


def estimate(inputs, *, complete):
    frozen = inputs.get('risk_dataset')
    if frozen is None:
        return {'status': 'unavailable', 'method': None, 'reason': 'No aligned total-return/currency/calendar dataset was selected; no volatility or VaR is inferred from stress shocks'}
    payload, selection = frozen['payload'], inputs['risk_selection']
    meta = payload['metadata']
    active = [row for row in inputs['positions'] if Decimal(row['current_weight']) != 0 or Decimal(row['proposed_weight']) != 0]
    declared = {row['instrument_id'] for row in meta['instruments']}
    missing_assets = sorted(row['instrument_id'] for row in active if row['instrument_id'] not in declared)
    covered = [row for row in active if row['instrument_id'] in declared]
    identifiers = [row['instrument_id'] for row in covered]
    cells = {(row['period_index'], row['instrument_id']): row['base_total_return'] for row in payload['observations']}
    aligned, dropped = [], []
    for index, period in enumerate(meta['periods']):
        absent = [identifier for identifier in identifiers if cells.get((index, identifier)) is None]
        if absent or not covered:
            dropped.append({'period_index': index, 'start': period['start'], 'end': period['end'], 'missing_instruments': absent})
        else:
            aligned.append(index)
    n = len(aligned)
    reason = ('Missing instrument series prevent a full-portfolio covariance estimate.' if missing_assets else
        'Undisclosed holdings prevent a full-portfolio covariance estimate.' if not complete else
        'Too few aligned observations for the explicitly selected minimum.' if n < selection['minimum_periods'] else
        'Historical covariance uses the same observed periods for current and proposed signed weights; it is not a return prediction or stress-horizon loss.')
    result = {'status': 'insufficient_observations' if n < selection['minimum_periods'] else 'partial_coverage' if missing_assets or not complete else 'estimated',
        'method': VERSION, 'reason': reason, 'dataset_id': frozen['id'], 'dataset_content_hash': frozen['content_hash'],
        'source_name': meta['source_name'], 'base_currency': meta['base_currency'], 'return_basis': meta['total_return_basis'],
        'calendar': meta['calendar'], 'valuation_timezone': meta['valuation_timezone'], 'close_alignment': meta['close_alignment'],
        'adjustment_basis': meta['adjustment_basis'], 'fx_basis': meta['fx_basis'],
        'source_window': {'start': meta['periods'][0]['start'], 'end': meta['periods'][-1]['end']},
        'estimation_window': {'start': meta['periods'][aligned[0]]['start'], 'end': meta['periods'][aligned[-1]]['end']} if aligned else None,
        'declared_period_count': len(meta['periods']), 'sample_size': n, 'minimum_periods': selection['minimum_periods'],
        'aligned_period_indexes': aligned, 'dropped_periods': dropped, 'missing_instruments': missing_assets,
        'covariance_instruments': identifiers, 'covariance_matrix': [], 'covariance_unit': 'base_currency_return_fraction_squared_per_declared_period',
        'current_period_volatility': None, 'proposed_period_volatility': None, 'period_volatility_change': None,
        'current_annualized_volatility': None, 'proposed_annualized_volatility': None, 'annualized_volatility_change': None,
        'annualization': selection['annualization'], 'covered_sleeve': None, 'contributions': [],
        'warnings': [payload['validation']['qualification'],
            'Complete-case alignment drops an entire period when any selected covered instrument has a missing local or FX return. It does not forward-fill, substitute zero, normalize weights or use pairwise covariance.',
            'Current/proposed constant weights are applied to the same historical matrix, including observed cash returns. These are hypothetical historical volatilities, not realized fund performance.',
            'Calculations use float64 arithmetic; saved numerical values preserve 17 significant digits. Sample covariance is centered with denominator n−1. No shrinkage, normality, VaR, liquidity, financing or future distribution is inferred.'],
        'references': ['https://www.itl.nist.gov/div898/handbook/pmc/section5/pmc541.htm']}
    if n < selection['minimum_periods'] or not identifiers:
        return result
    values = np.asarray([[float(cells[index, identifier]) for identifier in identifiers] for index in aligned], dtype=np.float64)
    covariance = np.atleast_2d(np.cov(values, rowvar=False, ddof=1))
    if not np.isfinite(covariance).all():
        result.update(status='unavailable', reason='Non-finite covariance output; no risk estimate is available.')
        return result
    result['covariance_matrix'] = [[scalar(value) for value in row] for row in covariance]
    rank = int(np.linalg.matrix_rank(values - values.mean(axis=0)))
    result['matrix_rank'] = rank
    if rank < len(identifiers):
        result['warnings'].append('The covariance matrix is singular. Weighted variance remains defined, but inverse-covariance sizing is not supported.')
    current = np.asarray([float(row['current_weight']) for row in covered])
    proposed = np.asarray([float(row['proposed_weight']) for row in covered])
    def volatility(weights):
        return float(np.sqrt(max(0., float(weights @ covariance @ weights))))
    cv, pv = volatility(current), volatility(proposed)
    stats = {'current_period_volatility': scalar(cv), 'proposed_period_volatility': scalar(pv), 'period_volatility_change': scalar(pv - cv),
        'current_annualized_volatility': None, 'proposed_annualized_volatility': None, 'annualized_volatility_change': None}
    if selection['annualization']:
        scale = np.sqrt(selection['annualization']['periods_per_year'])
        stats.update(current_annualized_volatility=scalar(cv * scale), proposed_annualized_volatility=scalar(pv * scale), annualized_volatility_change=scalar((pv - cv) * scale))
        result['warnings'].append('Annualization scales observed-period volatility by the square root of the user-selected periods/year; stationarity and negligible serial dependence are assumptions, not validated facts. It does not use the stress horizon.')
    if complete and not missing_assets:
        result.update(stats)
        current_marginal, proposed_marginal = covariance @ current, covariance @ proposed
        result['contributions'] = [{'instrument_id': identifier,
            'current_period_volatility_contribution': scalar(current[index] * current_marginal[index] / cv) if cv else None,
            'proposed_period_volatility_contribution': scalar(proposed[index] * proposed_marginal[index] / pv) if pv else None}
            for index, identifier in enumerate(identifiers)]
    else:
        result['covered_sleeve'] = {**stats, 'scope': 'covered_instruments_only', 'weights_normalized': False}
    return result
