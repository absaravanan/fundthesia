"""Score locked AI-only workflow artifact judgments; no inferred human outcomes."""
import hashlib
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
D = ROOT/'eval/workflow'
def read(name): return json.loads((D/name).read_text())
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    frozen, pairing, packet, labels = [read(n) for n in ['frozen.json','pairing-private.json','judge-packet.json','labels-ai.json']]
    assert digest(D/'frozen.json') == pairing['frozen_sha256']
    assert digest(D/'judge-packet.json') == pairing['judge_packet_sha256']
    assert digest(D/'protocol.md') == frozen['protocol_sha256']
    tasks={t['task_id']:t for t in frozen['tasks']}
    assert len(tasks)==len(labels)==6 and {r['task_id'] for r in labels}==set(tasks)
    assert Counter(t['audience'] for t in tasks.values())=={'investment':3,'ai_team':3}
    assert Counter(p['A'] for p in pairing['key'].values())=={'report':3,'evidence_digest':3}
    assert [t['task_id'] for t in packet['tasks']]==list(tasks)
    for t in tasks.values():
        for label,arm in pairing['key'][t['task_id']].items():
            text=t['candidates'][label]['text']
            assert hashlib.sha256(text.encode()).hexdigest()==t['candidate_sha256'][arm]
            assert len(text.split())==t['word_counts'][arm]<=t['word_ceiling_each']
    for source in frozen['sources']:
        assert digest(ROOT/source['local_path'])==source['full_text_sha256']
    dimensions=['relevance','actionability','caveats','usefulness']
    scores={arm:{'support':Counter(),**{k:[] for k in dimensions}} for arm in ['report','evidence_digest']}
    preferences=Counter({'report':0,'evidence_digest':0,'tie':0})
    per_task=[]
    for row in labels:
        tid=row['task_id']; assert set(row['candidates'])=={'A','B'}
        assert row['preferred'] in ['A','B','tie'] and row['reason'].strip()
        preferred='tie' if row['preferred']=='tie' else pairing['key'][tid][row['preferred']]
        preferences[preferred]+=1
        for label,rating in row['candidates'].items():
            arm=pairing['key'][tid][label]
            assert rating['support'] in ['supported','partly','unsupported','unclear'] and rating['notes'].strip()
            scores[arm]['support'][rating['support']]+=1
            for dim in dimensions:
                assert type(rating[dim]) is int and 0<=rating[dim]<=3
                scores[arm][dim].append(rating[dim])
        per_task.append({'task_id':tid,'audience':tasks[tid]['audience'],'product_id':tasks[tid]['product_id'],'preferred':preferred,'reason':row['reason'],'ratings':{pairing['key'][tid][k]:v for k,v in row['candidates'].items()},'word_counts':tasks[tid]['word_counts']})
    aggregates={arm:{'n':6,'support_counts':dict(score['support']),'mean_scores':{d:mean(score[d]) for d in dimensions},'median_words':median(t['word_counts'][arm] for t in tasks.values()),'useful_count':sum(x>=2 for x in score['usefulness'])} for arm,score in scores.items()}
    hashes={str((D/n).relative_to(ROOT)):digest(D/n) for n in ['frozen.json','pairing-private.json','judge-packet.json','labels-ai.json','protocol.md','preparation-audit.json']}
    hashes.update({s['local_path']:s['full_text_sha256'] for s in frozen['sources']})
    result={'kind':'workflow','title':'Workflow value · AI-only briefing-quality pilot','status':'ai_proxy_completed','evaluator_type':'ai','method':'One fresh-context Codex judge compared six unchanged weekly reports with chronological digests of exactly the same cited evidence; three tasks per audience and balanced A/B positions. Exact model snapshot unavailable.','summary':f"AI reviewer preferred the report in {preferences['report']}/6 comparisons, the evidence digest in {preferences['evidence_digest']}/6, and tied {preferences['tie']}/6. This assesses briefing quality, not measured analyst productivity.",
      'metrics':[{'label':'Paired tasks','value':'6','detail':'Three investment and three AI-team weekly briefings; one judgment per pair.'},{'label':'Report preferred','value':f"{preferences['report']}/6",'detail':f"Evidence digest preferred {preferences['evidence_digest']}/6; ties {preferences['tie']}/6."},{'label':'Human time savings','value':'Not measured','detail':'No timed human baseline, human pilot sessions or productivity observation.'},{'label':'Investment returns','value':'Not measured','detail':'Briefing quality does not establish trading performance.'}],
      'tables':[{'title':'AI judgments of briefing quality','columns':['Measure','Retained report','Evidence-only digest'],'rows':[['Fully supported',f"{aggregates['report']['support_counts'].get('supported',0)}/6",f"{aggregates['evidence_digest']['support_counts'].get('supported',0)}/6"]]+[[d.title()+' · mean / 3',f"{aggregates['report']['mean_scores'][d]:.2f}",f"{aggregates['evidence_digest']['mean_scores'][d]:.2f}"] for d in dimensions]+[['Median word count',str(aggregates['report']['median_words']),str(aggregates['evidence_digest']['median_words'])]]}, {'title':'Task-by-task review','columns':['Task','Audience','Preferred','Reason'],'rows':[[r['task_id'],r['audience'],r['preferred'],r['reason']] for r in per_task]}],
      'limitations':['AI-only judgments from one reviewer; no human ground truth or statistical significance claim.','The evidence-only digest is not a human-written competing brief. This measures synthesis over already-selected sources, not news discovery, full-week coverage or overall recall.','Format reveals the report/digest distinction despite opaque labels; positions were balanced three each.','Retrospective capture, later source edits and model prior knowledge may introduce hindsight.','Seven sources overlap the earlier research pilot; this is not a fresh held-out pipeline-improvement test.','Word counts describe document volume, not reading time, analyst time saved or causal productivity gains.','No human agreement, timing observations, investment-return outcomes or human labels were fabricated.'],
      'details':{'counts':aggregates,'preferences':dict(preferences),'task_reviews':per_task,'protocol':(D/'protocol.md').read_text(),'source_and_candidate_packet':packet,'human_time_savings':None,'investment_returns':None,'scorer_sha256':digest(Path(__file__))},'input_hashes':hashes}
    (D/'results.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'preferences':dict(preferences),'counts':aggregates}))

if __name__=='__main__':main()
