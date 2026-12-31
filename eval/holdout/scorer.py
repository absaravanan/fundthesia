"""Build a blinded offline prompt comparison or score its locked AI review."""
import argparse
import hashlib
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / 'eval/holdout'

def read(name):
    return json.loads((D / name).read_text())

def write(name, value):
    (D / name).write_text(json.dumps(value, indent=2) + '\n')

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'score'])
    args = parser.parse_args()
    frozen = read('frozen.json')
    selection = read('selection.json')
    assert digest(D/'frozen.json') == selection['holdout_frozen_sha256']
    for path, expected in selection['baseline_hashes'].items():
        assert digest(ROOT / path) == expected, path
    items = frozen['review_items']
    ids = [x['review_id'] for x in items]
    assert len(ids) == len(set(ids)) == 10
    assert random.Random(selection['seed']).sample(selection['eligible_population_ids'],10) == selection['selected_finding_ids'] == [x['finding_id'] for x in items]
    for item in items:
        assert item['finding_id'] not in selection['excluded_finding_ids']
        assert item['story_id'] not in selection['excluded_story_ids']
        assert not set(item['all_story_source_ids']) & set(selection['excluded_source_ids'])
        for source in item['sources']:
            assert source['source_id'] not in selection['excluded_source_ids']
            assert hashlib.sha256(source['full_text'].encode()).hexdigest() == source['full_text_sha256']
    arms = {}
    for arm in ['before', 'after']:
        rows = read('output-' + arm + '.json')
        assert len(rows) == 10 and {r['review_id'] for r in rows} == set(ids)
        for row in rows:
            assert set(row) == {'review_id', 'claim', 'investment_take', 'ai_team_take', 'limitations'}
            for field, limit in [('claim',800), ('investment_take',700), ('ai_team_take',700)]:
                assert isinstance(row[field], str) and len(row[field]) <= limit
            assert isinstance(row['limitations'], list) and len(row['limitations']) <= 8
            assert all(isinstance(s,str) for s in row['limitations'])
        arms[arm] = {r['review_id']: r for r in rows}
    hashes = {name:digest(D/name) for name in ['frozen.json','selection.json','protocol.md','prompt-before.md','prompt-after.md','output-before.json','output-after.json']}
    if args.action == 'prepare':
        assert not (D/'judge-packet.json').exists(), 'Do not replace a blinded packet'
        rng = random.Random(20261201)
        packet, key = [], {}
        for item in items:
            rid = item['review_id']
            order = ['before','after']; rng.shuffle(order)
            key[rid] = dict(zip(['A','B'],order))
            packet.append({'review_id':rid, 'original_claim':item['original_claim'], 'sources':item['sources'], 'source_passages':item['source_passages'], 'candidates':{label:{k:v for k,v in arms[arm][rid].items() if k!='review_id'} for label,arm in key[rid].items()}})
        rng.shuffle(packet)
        write('judge-packet.json', {'clock':frozen['clock'],'items':packet})
        write('pairing-private.json', {'seed':20261201,'key':key,'input_hashes':hashes,'packet_sha256':digest(D/'judge-packet.json')})
        return
    pairing = read('pairing-private.json')
    assert hashes == pairing['input_hashes']
    assert digest(D/'judge-packet.json') == pairing['packet_sha256']
    labels = read('judge-labels.json')
    assert len(labels) == 10 and {r['review_id'] for r in labels} == set(ids)
    totals = {a:{'fully_supported':0,'qualifiers_preserved':0,'useful_core_preserved':0,'abstentions':0,'count':10} for a in arms}
    preferences = {'before':0,'after':0,'tie':0}
    for row in labels:
        rid = row['review_id']
        assert row['preferred'] in ['A','B','tie'] and row['reason'].strip()
        preferences['tie' if row['preferred']=='tie' else pairing['key'][rid][row['preferred']]] += 1
        assert set(row['candidates']) == {'A','B'}
        for label,rating in row['candidates'].items():
            arm = pairing['key'][rid][label]
            assert rating['supported'] in ['supported','partly','unsupported','unclear']
            assert rating['essential_qualifiers_preserved'] in ['yes','no','unclear']
            assert rating['useful_core_preserved'] in ['yes','no','unclear']
            assert isinstance(rating['abstained'],bool) and rating['abstained'] == (not arms[arm][rid]['claim'].strip())
            assert rating['notes'].strip()
            totals[arm]['fully_supported'] += rating['supported']=='supported' and not rating['abstained']
            totals[arm]['qualifiers_preserved'] += rating['essential_qualifiers_preserved']=='yes' and not rating['abstained']
            totals[arm]['useful_core_preserved'] += rating['useful_core_preserved']=='yes' and not rating['abstained']
            totals[arm]['abstentions'] += rating['abstained']
    positions = {arm:sum(pair['A']==arm for pair in pairing['key'].values()) for arm in arms}
    write('results.json', {'status':'scored','method':'AI-only offline Codex paired prompt check; not production replay or human validation','n':10,'counts':totals,'paired_preferences':preferences,'candidate_A_counts':positions,'input_hashes':hashes,'judge_packet_sha256':pairing['packet_sha256'],'judge_labels_sha256':digest(D/'judge-labels.json'),'scorer_sha256':digest(Path(__file__)),'limitations':['One generation per arm and one AI judge; exact model snapshot unavailable.','The fixed shuffle happened to put the revised arm in position A for all ten pairs; position bias is confounded with prompt version. The issued packet was not changed after review.','Generic review request, not production support-judge feedback; accepted random cases are not restricted to repair-triggered cases.','No significance, human validation or production uplift claim. See raw labels for unclear ratings.']})

if __name__ == '__main__':
    main()
