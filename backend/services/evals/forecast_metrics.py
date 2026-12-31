"""Equal-story statistics with deterministic story-cluster resampling.

These are descriptive evaluation outputs, never an automatic calibration badge.
Repeated forecasts within a story remain in the same bootstrap block.
"""
from collections import defaultdict
from math import isfinite

import numpy as np

from services.features import operators as op

BOOTSTRAP = {'method': 'story_cluster_percentile', 'confidence_level': 0.95, 'resamples': 2000, 'seed': 11}


def weighted_auc(rows):
    """Probability a weighted positive outranks a negative; ties count one half."""
    grouped = defaultdict(lambda: [0.0, 0.0])
    positive = negative = 0.0
    for row, weight in rows:
        group = grouped[row['p']]
        if row['hit']:
            group[1] += weight
            positive += weight
        else:
            group[0] += weight
            negative += weight
    if not positive or not negative:
        return None
    lower_negative = area = 0.0
    for p in sorted(grouped):
        neg, pos = grouped[p]
        area += pos * (lower_negative + 0.5 * neg)
        lower_negative += neg
    return area / (positive * negative)


def measure(rows, *, reference_probability, min_forecasts, min_clusters):
    groups = defaultdict(list)
    for row in rows:
        if type(row.get('hit')) is not bool or row.get('p') is None or not isfinite(row['p']) or not 0 <= row['p'] <= 1:
            raise ValueError('Forecast metrics require explicit observable binary outcomes and finite probabilities')
        groups[row['story_id']].append(row)
    clusters = [groups[key] for key in sorted(groups)]
    empty = {'resolved_forecasts': len(rows), 'resolved_story_clusters': len(clusters), 'weighting': 'equal_story_then_equal_forecast_within_story',
        'observed_event_rate': None, 'mean_probability': None, 'brier': None, 'reference_brier': None,
        'brier_improvement': None, 'roc_auc': None, 'calibration_bins': [], 'intervals': {},
        'interval_eligible': False, 'interval_reason': 'No observable forecast outcomes', 'calibration_status': 'not_established',
        'bootstrap': BOOTSTRAP, 'reference_probability': reference_probability}
    if not rows:
        return empty

    summaries = {id(block): {
        'brier': op.brier([row['p'] for row in block], [int(row['hit']) for row in block]),
        'reference_brier': op.brier([reference_probability] * len(block), [int(row['hit']) for row in block]),
        'observed_event_rate': sum(row['hit'] for row in block) / len(block),
        'mean_probability': sum(row['p'] for row in block) / len(block)} for block in clusters}

    def values(blocks):
        weighted = [(row, 1 / len(block)) for block in blocks for row in block]
        brier = sum(summaries[id(block)]['brier'] for block in blocks) / len(blocks)
        ref = sum(summaries[id(block)]['reference_brier'] for block in blocks) / len(blocks)
        return {'observed_event_rate': sum(summaries[id(block)]['observed_event_rate'] for block in blocks) / len(blocks),
            'mean_probability': sum(summaries[id(block)]['mean_probability'] for block in blocks) / len(blocks),
            'brier': brier, 'reference_brier': ref, 'brier_improvement': ref - brier, 'roc_auc': weighted_auc(weighted)}

    result = {**empty, **values(clusters)}
    for index in range(5):
        low, high = index / 5, (index + 1) / 5
        selected = [(row, 1 / len(block)) for block in clusters for row in block
            if row['p'] >= low and (row['p'] < high or index == 4)]
        mass = sum(weight for _, weight in selected)
        result['calibration_bins'].append({'lower': low, 'upper': high, 'upper_inclusive': index == 4,
            'forecasts': len(selected), 'story_clusters': len({row['story_id'] for row, _ in selected}),
            'mean_probability': sum(row['p'] * weight for row, weight in selected) / mass if mass else None,
            'observed_event_rate': sum(row['hit'] * weight for row, weight in selected) / mass if mass else None,
            'interval': None, 'qualification': 'Conditional weighted point estimate; bin-level uncertainty is not estimated'})
    if len(rows) < min_forecasts or len(clusters) < min_clusters:
        result['interval_reason'] = 'Below the registered forecast or independent-story eligibility minimum; counts do not establish skill'
        return result
    result['interval_eligible'] = True
    result['interval_reason'] = 'Eligible for story-cluster resampling; this is not a calibration or skill verdict'
    rng = np.random.default_rng(BOOTSTRAP['seed'])
    samples = defaultdict(list)
    for _ in range(BOOTSTRAP['resamples']):
        measured = values([clusters[int(index)] for index in rng.integers(0, len(clusters), size=len(clusters))])
        for name, value in measured.items():
            if value is not None and isfinite(value):
                samples[name].append(value)
    for name in ('observed_event_rate', 'brier', 'reference_brier', 'brier_improvement', 'roc_auc'):
        values_ = samples[name]
        if len(values_) < BOOTSTRAP['resamples'] * 0.95 or not values_ or max(values_) - min(values_) < 1e-12:
            result['intervals'][name] = {'lower': None, 'upper': None, 'valid_resamples': len(values_),
                'reason': 'Insufficient nondegenerate bootstrap variation or both-class resamples'}
        else:
            result['intervals'][name] = {'lower': float(np.quantile(values_, 0.025)), 'upper': float(np.quantile(values_, 0.975)),
                'valid_resamples': len(values_), 'reason': 'Story-cluster percentile interval; cross-story dependence is not modeled'}
    return result
