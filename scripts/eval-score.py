"""Score a frozen blinded pilot from explicit labels; standard library only."""
import argparse
import csv
import hashlib
import json
import random
from pathlib import Path

SIZES = {'accepted_random30': 30, 'terminal_intake20': 20, 'unresolved10': 10,
    'investment_top10': 10, 'ai_team_top10': 10,
    'investment_random10': 10, 'ai_team_random10': 10}
AUDIENCES = ('investment', 'ai_team')
FACTS = ('supported', 'attribution', 'details_correct', 'novelty')
SCORES = tuple('usefulness_'+a for a in AUDIENCES)
ACTIONS = tuple('action_sensible_'+a for a in AUDIENCES)
FIELDS = ('review_id', 'evaluator_type', 'evaluator_id', *FACTS, *SCORES, *ACTIONS, 'notes')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rate(values):
    """None is unresolved, never a fabricated zero or a silently removed denominator."""
    yes = sum(v is True for v in values)
    no = sum(v is False for v in values)
    unclear = sum(v is None for v in values)
    n = len(values)
    return {'successes': yes, 'failures': no, 'unclear': unclear, 'total': n,
        'rate': yes / n if n and not unclear else None,
        'resolved_rate': yes / (yes + no) if yes + no else None,
        'resolved_denominator': yes + no,
        'full_cohort_bounds': [yes / n, (yes + unclear) / n] if n else None}


def score_summary(rows, field):
    values = [None if r[field] == 'unclear' else int(r[field]) for r in rows]
    return {**rate([None if v is None else v >= 2 for v in values]),
        'score_counts': {str(v): values.count(v) for v in range(4)},
        'mean_resolved_score': sum(v for v in values if v is not None) /
            sum(v is not None for v in values) if any(v is not None for v in values) else None}


def action_summary(rows, field):
    applicable = [r[field] for r in rows if r[field] != 'not_applicable']
    return {**rate([None if v == 'unclear' else v == 'yes' for v in applicable]),
        'not_applicable': len(rows)-len(applicable), 'cohort_total': len(rows)}


def validate_selection(frozen, selection, indexed, memberships):
    require(frozen.get('seed') == selection.get('seed') == 20261129, 'Wrong frozen seed')
    require(selection.get('cohort_cutoff') == frozen.get('clock'), 'Selection and packet clocks differ')
    rng = random.Random(20261129)
    expected = {}
    for stratum, key, n in [('accepted_random30', 'accepted_cohort_ids', 30),
            ('terminal_intake20', 'terminal_intake_cohort_ids', 20),
            ('unresolved10', 'unresolved_cohort_ids', 10)]:
        population = selection.get(key)
        require(isinstance(population, list) and all(isinstance(x, str) for x in population)
            and len(set(population)) == len(population) and len(population) >= n, f'Invalid population {key}')
        expected[stratum] = rng.sample(sorted(population), n)
    for audience in AUDIENCES:
        population = selection.get('audience_cohorts', {}).get(audience, {})
        ids = population.get('ids')
        require(isinstance(ids, list) and all(isinstance(x, str) for x in ids)
            and len(set(ids)) == len(ids) and len(ids) == population.get('count') and len(ids) >= 10,
            f'Invalid ordered eligible population for {audience}')
        expected[audience+'_top10'] = ids[:10]
        expected[audience+'_random10'] = rng.sample(sorted(ids), 10)
    for stratum, chosen in expected.items():
        ids = [indexed[rid]['source_id' if indexed[rid]['kind'] == 'source' else 'finding_id']
            for rid in memberships[stratum]]
        require(ids == chosen and selection.get('cohorts', {}).get(stratum) == chosen,
            f'{stratum}: membership differs from frozen ranked or seeded selection')


def evaluate(frozen, selection, rows):
    items = frozen.get('review_items')
    require(isinstance(items, list) and items, 'Missing frozen review_items')
    require(all(isinstance(i, dict) and isinstance(i.get('review_id'), str) and i['review_id']
        and i.get('kind') in ('finding', 'source') for i in items), 'Invalid review item identity/type')
    indexed = {i['review_id']: i for i in items}
    require(len(indexed) == len(items), 'Duplicate frozen review IDs')
    identities = [(i['kind'], i.get('source_id' if i['kind'] == 'source' else 'finding_id')) for i in items]
    require(all(isinstance(ident, str) and ident for _, ident in identities)
        and len(set(identities)) == len(identities), 'Missing or duplicate underlying review identities')
    memberships = selection.get('memberships')
    require(isinstance(memberships, dict) and set(memberships) == set(SIZES), 'Invalid stratum inventory')
    used = set()
    for name, count in SIZES.items():
        ids = memberships[name]
        require(isinstance(ids, list) and all(isinstance(i, str) for i in ids), f'{name}: invalid IDs')
        require(len(ids) == count and len(set(ids)) == count, f'{name}: expected exactly {count} unique IDs')
        require(set(ids) <= set(indexed), f'{name}: unknown IDs')
        kind = 'source' if name in ('terminal_intake20', 'unresolved10') else 'finding'
        require(all(indexed[i]['kind'] == kind for i in ids), f'{name}: wrong review item kind')
        used.update(ids)
    require(used == set(indexed), 'Frozen items and selection manifest differ')
    validate_selection(frozen, selection, indexed, memberships)
    require(not set(memberships['terminal_intake20']) & set(memberships['unresolved10']),
        'Excluded and unresolved strata overlap')
    require(all(set(r) == set(FIELDS) for r in rows), 'Label columns must match the exact template')
    label_ids = [r['review_id'] for r in rows]
    require(len(set(label_ids)) == len(label_ids), 'Duplicate label IDs')
    require(set(label_ids) == set(indexed), 'Missing or unknown label IDs')
    for r in rows:
        require(all(isinstance(v, str) for v in r.values()), 'Malformed CSV row')
        require(r['evaluator_type'] in ('', 'human', 'ai'), 'Invalid evaluator_type')
        require(r['supported'] in ('', 'supported', 'partly', 'unsupported', 'unclear'), f"{r['review_id']}: invalid support")
        for f in FACTS[1:]:
            require(r[f] in ('', 'yes', 'no', 'unclear'), f"{r['review_id']}: invalid {f}")
        for f in SCORES:
            require(r[f] in ('', '0', '1', '2', '3', 'unclear'), f"{r['review_id']}: invalid {f}")
        for f in ACTIONS:
            require(r[f] in ('', 'yes', 'no', 'not_applicable', 'unclear'), f"{r['review_id']}: invalid {f}")
    counts = {k: len(v) for k, v in memberships.items()}
    base = {'cohort_counts': counts, 'unique_review_items': len(items),
        'top_random_overlap': {a: sorted(set(memberships[a+'_top10']) & set(memberships[a+'_random10'])) for a in AUDIENCES}}
    if not any(r[f] for r in rows for f in (*FACTS, *SCORES, *ACTIONS)):
        return {**base, 'status': 'awaiting_review', 'review_provenance': None, 'metrics': None}
    provenance = {(r['evaluator_type'], r['evaluator_id']) for r in rows}
    require(len(provenance) == 1 and all(t and who.strip() for t, who in provenance),
        'Every row needs the same nonblank evaluator type and ID; score evaluators separately')
    by_id = {r['review_id']: r for r in rows}
    for rid, item in indexed.items():
        required = (*FACTS, *SCORES, *ACTIONS) if item['kind'] == 'finding' else SCORES
        require(all(by_id[rid][f] for f in required), f'{rid}: incomplete required ratings')
        if item['kind'] == 'source':
            require(not any(by_id[rid][f] for f in (*FACTS, *ACTIONS)),
                f'{rid}: source-only item must not carry extraction/action judgments')
        if any(by_id[rid][f] in ('no', 'unclear', 'partly', 'unsupported', '0', '1') for f in required):
            require(by_id[rid]['notes'].strip(), f'{rid}: failure/unclear rating needs notes')
    def cohort(name):
        return [by_id[rid] for rid in memberships[name]]
    accepted = cohort('accepted_random30')
    extraction = {f: rate([None if r[f] == 'unclear' else r[f] == 'yes' for r in accepted]) for f in FACTS[1:]}
    extraction['fully_supported'] = {**rate([None if r['supported'] == 'unclear' else r['supported'] == 'supported' for r in accepted]),
        'support_counts': {v: sum(r['supported'] == v for r in accepted) for v in ('supported', 'partly', 'unsupported', 'unclear')}}
    ranking = {}
    for audience in AUDIENCES:
        top, random = cohort(audience+'_top10'), cohort(audience+'_random10')
        t = score_summary(top, 'usefulness_'+audience)
        b = score_summary(random, 'usefulness_'+audience)
        known = t['rate'] is not None and b['rate'] is not None
        ranking[audience] = {'precision_at_10': t, 'random_eligible_usefulness': b,
            'action_sensible_top10': action_summary(top, 'action_sensible_'+audience),
            'action_sensible_random': action_summary(random, 'action_sensible_'+audience),
            'lift': {'difference': t['rate']-b['rate'] if known else None,
                'difference_percentage_points': 100*(t['rate']-b['rate']) if known else None,
                'ratio': t['rate']/b['rate'] if known and b['rate'] else None,
                'reason': 'unclear_ratings' if not known else 'zero_random_rate_ratio_undefined' if not b['rate'] else None}}
    missed = {}
    for name in ('terminal_intake20', 'unresolved10'):
        values = []
        for r in cohort(name):
            v = [r['usefulness_'+a] for a in AUDIENCES]
            values.append(True if any(x in ('2', '3') for x in v) else None if 'unclear' in v else False)
        missed[name] = {'useful_to_either_audience': rate(values),
            'by_audience': {a: score_summary(cohort(name), 'usefulness_'+a) for a in AUDIENCES}}
    kind, who = next(iter(provenance))
    return {**base, 'status': 'scored', 'review_provenance': {'type': kind, 'evaluator_id': who,
        'interpretation': 'single-human pilot' if kind == 'human' else 'AI assessment, not human validation'},
        'metrics': {'extraction': extraction, 'ranking': ranking, 'missed_useful': missed},
        'limitations': ['Not overall recall', 'Small descriptive samples; overlapping groups are not independent',
            'No improvement claim without fresh non-overlapping holdout']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--frozen', type=Path, default=Path('eval/frozen.json'))
    p.add_argument('--selection', type=Path, default=Path('eval/private-selection.json'))
    p.add_argument('--labels', type=Path, default=Path('eval/labels.csv'))
    p.add_argument('--protocol', type=Path, default=Path('eval/protocol.md'))
    p.add_argument('--output', type=Path, default=Path('eval/results.json'))
    args = p.parse_args()
    inputs = {}
    try:
        inputs = {name: {'path': str(path), 'sha256': digest(path)}
            for name, path in [('frozen', args.frozen), ('selection', args.selection), ('labels', args.labels), ('protocol', args.protocol)]}
        frozen, selection = json.loads(args.frozen.read_text()), json.loads(args.selection.read_text())
        require(frozen.get('protocol_sha256') == inputs['protocol']['sha256'], 'Protocol differs from frozen evaluation')
        require(frozen.get('scorer_sha256') == digest(Path(__file__)), 'Scorer differs from frozen evaluation')
        require(selection.get('frozen_sha256') == inputs['frozen']['sha256'], 'Selection does not bind exact frozen packet')
        with args.labels.open(newline='') as f:
            reader = csv.DictReader(f)
            require(reader.fieldnames is not None and len(reader.fieldnames) == len(set(reader.fieldnames))
                and set(reader.fieldnames) == set(FIELDS), 'Missing, extra or duplicate CSV columns')
            rows = list(reader)
        result = evaluate(frozen, selection, rows)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        result = {'status': 'invalid', 'error': str(exc), 'metrics': None}
    result.update(format='assignment-blinded-pilot/v1', inputs=inputs, scorer_sha256=digest(Path(__file__)))
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({'status': result['status'], 'error': result.get('error'), 'output': str(args.output)}))
    return 2 if result['status'] == 'invalid' else 0


if __name__ == '__main__':
    raise SystemExit(main())
