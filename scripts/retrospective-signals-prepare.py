"""Freeze a price-blind retrospective issuer-event sample; no model or market calls."""
import hashlib
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
import settings
from db.base import SessionLocal
from db.insight_models import Insight
from db.platform_models import SourceItem
from services.auth.service import workspace_service
from services.evidence.snapshots import as_of
from services.evidence.store import get_many
from services.workflow.clock import Clock,parse_dt
from sqlalchemy import select,text
OUT=ROOT/'eval/retrospective'
SEED=20261129
# Candidate retrieval only. The independent LLM must confirm issuer relevance and may abstain.
PATTERNS={'MSFT':r'(?i)\b(?:Microsoft|MSFT)\b','GOOGL':r'(?i)\b(?:Google|Alphabet|GOOGL)\b','AMZN':r'(?i)\b(?:Amazon|AMZN)\b','META':r'\b(?:Meta(?: Platforms)?|META)\b','NVDA':r'(?i)\b(?:NVIDIA|NVDA)\b','AMD':r'\b(?:AMD|Advanced Micro Devices)\b','ORCL':r'\b(?:Oracle|ORCL)\b','IREN':r'\b(?:IREN|Iris Energy)\b'}
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
 assert '127.0.0.1:5435/frontier' in settings.DATABASE_URL, 'Use only explicit demo database'
 assert not (OUT/'signals-input.json').exists(), 'Refusing to replace frozen signals'
 baseline=json.loads((ROOT/'eval/frozen.json').read_text()); selection=json.loads((ROOT/'eval/private-selection.json').read_text())
 assert selection['frozen_sha256']==digest(ROOT/'eval/frozen.json')
 clock=Clock.from_dict(baseline['clock']);start=parse_dt(baseline['window']['start']);end=parse_dt(baseline['window']['end'])
 exclusions=Counter();eligible=[];source_cache={}
 with workspace_service('frontier'),SessionLocal() as db:
  db.execute(text('SET TRANSACTION READ ONLY'));db.execute(text('SET LOCAL jit=off'))
  rows=list(db.scalars(select(Insight).where(Insight.id.in_(selection['accepted_cohort_ids']))))
  evidence=get_many(db,{eid for row in rows for eid in row.evidence_ids})
  for row in sorted(rows,key=lambda x:(x.created_at,x.id)):
   quotes=[evidence[eid] for eid in row.evidence_ids if eid in evidence and evidence[eid].kind=='quote']
   haystack=row.claim+'\n'+'\n'.join(str(q.value) for q in quotes)
   matches={ticker:[m.group(0) for m in re.finditer(pattern,haystack)] for ticker,pattern in PATTERNS.items()}
   matches={ticker:sorted(set(v)) for ticker,v in matches.items() if v}
   if not matches:exclusions['no_explicit_universe_issuer_mention']+=1;continue
   if not quotes:exclusions['no_quote_evidence']+=1;continue
   sources=[];bad=False
   for sid in sorted({q.source_item_id for q in quotes}):
    if sid not in source_cache:
     raw=db.get(SourceItem,sid);snap=as_of(db,raw,clock) if raw else None
     source_cache[sid]=snap
    src=source_cache[sid]
    if src is None or not src.published_at or not src.text:bad=True;break
    sources.append({'source_id':sid,'title':src.title,'url':src.url,'published_at':src.published_at.isoformat(),'fetched_at':src.fetched_at.isoformat() if src.fetched_at else None,'snapshot_observed_at':src.meta.get('retrospective',{}).get('observed_at'),'source_revision':src.meta.get('retrospective',{}).get('source_revision'),'content_hash':src.content_hash,'full_text':src.text,'full_text_sha256':hashlib.sha256(src.text.encode()).hexdigest()})
   if bad:exclusions['missing_publication_date_or_retained_source_body']+=1;continue
   by_source={s['source_id']:s for s in sources}
   if any(q.value not in by_source[q.source_item_id]['full_text'] or by_source[q.source_item_id]['content_hash']!=(q.meta or {}).get('source_content_hash') for q in quotes):
    exclusions['quote_revision_not_grounded_in_snapshot']+=1;continue
   event_time=max(parse_dt(s['published_at']) for s in sources)
   if not start<=event_time<end:exclusions['latest_cited_publication_outside_window']+=1;continue
   for ticker,found in matches.items():
    eligible.append({'ticker':ticker,'matched_mentions':found,'event_time':event_time.isoformat(),'event_date':event_time.date().isoformat(),'finding_id':row.id,'story_id':row.story_id,'revision':row.revision,'finding_created_at':row.created_at.isoformat(),'finding_available_at':row.available_at.isoformat() if row.available_at else None,'claim':row.claim,'sources':sources,'citations':[{'source_id':q.source_item_id,'evidence_id':q.id,'quote':q.value} for q in quotes]})
  db.rollback()
 # One fixed representative per issuer/event-day; earliest actual generation, then stable id.
 groups={}
 for item in eligible:
  key=item['ticker']+'|'+item['event_date']
  if key not in groups:groups[key]=item
 keys=sorted(groups);chosen=random.Random(SEED).sample(keys,min(20,len(keys)))
 inputs=[]
 for n,key in enumerate(chosen,1):
  item=groups[key]
  inputs.append({'signal_id':f'S{n:04d}',**item})
 protocol={'task':'For each selected issuer-event, decide long, short or abstain relative to SPY over the fixed five-session holding period. Use only supplied retained evidence; confirm the mention refers to the named listed issuer and a material economic development. Generic product/benchmark mentions or no defensible short-horizon implication should abstain. Do not use external knowledge, prices or remembered market outcomes. Return every selected ID, direction and a concise evidence-backed reason; cite source IDs. No probability required.','entry':'First common issuer/SPY trading session with date strictly after event_date, at that session adjusted close. This conservative date rule waits past all supplied source publication timestamps.','exit':'Adjusted close five subsequent common issuer/SPY sessions after entry (entry index + 5).','benchmark':'SPY over the same entry and exit sessions.','cost':'Primary event metric = direction sign * (issuer adjusted return - SPY adjusted return) - 0.002 round-trip cost. This is an event-level signed excess-return score, not a funded hedge portfolio. No borrow fee or slippage beyond the simplifying cost; short feasibility is not established.','eligibility':'Use only observed issuer and SPY sessions; missing data or unmatured horizons are excluded and counted, never filled. All selected records remain visible, including abstentions.','portfolio':'Event-level descriptive returns, not a portfolio equity curve; overlapping signals are not independent.','signal_generation':'New AI reconstruction after the events. These are not previously issued forecasts. The historical source clock is not a true point-in-time guarantee.'}
 result={'format':'retrospective-signal-input/v1','workspace':'frontier','seed':SEED,'window':baseline['window'],'capture_clock':baseline['clock'],'universe':list(PATTERNS),'protocol':protocol,'signals':inputs,'limitations':['Retrospective input selection from the frozen latest accepted historical cohort, not first-published or contemporaneously generated signals.','All retained insights were generated after historical event dates; sources were captured later and can contain later edits.','Ticker retrieval uses explicit text aliases only; semantic issuer relevance and direction belong to the independent LLM.','Aliases can be ambiguous and require abstention; no OpenAI-to-Microsoft or other unstated economic-exposure inference.','The universe and sample are fixed before price inspection, but the chosen universe and surviving accepted research may introduce selection and survivorship biases.','One issuer/event-day representative does not remove cross-day or cross-issuer event dependence.']}
 OUT.mkdir(parents=True,exist_ok=True);(OUT/'signals-input.json').write_text(json.dumps(result,indent=2)+'\n')
 receipt={'seed':SEED,'source_cohort_count':len(rows),'eligible_issuer_finding_pairs':len(eligible),'unique_issuer_event_day_groups':len(keys),'exclusion_counts':dict(exclusions),'deduplication':'Earliest actual created_at then finding_id within issuer and latest-cited-source publication UTC date; among frozen accepted latest-per-story records only.','eligible_group_keys':keys,'selected_group_keys':chosen,'selected_counts_by_ticker':dict(Counter(groups[k]['ticker'] for k in chosen)),'candidate_counts_by_ticker':dict(Counter(groups[k]['ticker'] for k in keys)),'alias_patterns':PATTERNS,'baseline_frozen_sha256':digest(ROOT/'eval/frozen.json'),'baseline_selection_sha256':digest(ROOT/'eval/private-selection.json'),'signals_input_sha256':digest(OUT/'signals-input.json'),'sampler_sha256':digest(Path(__file__)),'price_data_read':False,'model_calls':0,'database_mutations':0}
 (OUT/'selection.json').write_text(json.dumps(receipt,indent=2)+'\n')
 print(json.dumps({k:receipt[k] for k in ['source_cohort_count','eligible_issuer_finding_pairs','unique_issuer_event_day_groups','selected_counts_by_ticker','exclusion_counts']}))
if __name__=='__main__':main()
