"""Deterministic event-level retrospective simulation from locked AI directions."""
import argparse
import hashlib
import json
import math
import random
from collections import Counter
from datetime import date
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / 'eval/retrospective'
COST = 0.002
HORIZON = 5


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')


def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def simulate_event(signal, judgment, asset_rows, benchmark_rows):
    """Next common close after event; five common-session intervals; no horizon shortening."""
    direction = judgment['direction']
    row = {'signal_id': signal['signal_id'], 'ticker': signal['ticker'], 'event_date': signal['event_date'],
           'direction': direction, 'rationale': judgment['rationale'], 'evidence_ids': judgment['evidence_ids'],
           'finding_id': signal.get('finding_id'), 'status': 'unresolved', 'reason': None,
           'entry_date': None, 'exit_date': None, 'stock_return': None, 'benchmark_return': None,
           'signed_relative_return': None, 'net_signed_relative_return': None,
           'always_long_net_relative_return': None, 'gross_directional_hit': None, 'net_positive': None}
    if direction == 'abstain':
        return {**row, 'status': 'abstained', 'reason': 'AI reader did not make a directional hypothesis'}
    assert direction in ('long', 'short')
    event_date = date.fromisoformat(signal['event_date'])
    assets = {x['date']: x for x in asset_rows}
    benchmarks = {x['date']: x for x in benchmark_rows}
    assert len(assets) == len(asset_rows) and len(benchmarks) == len(benchmark_rows), 'Duplicate price dates'
    common = sorted(day for day in assets.keys() & benchmarks.keys() if date.fromisoformat(day) > event_date)
    if not common:
        return {**row, 'reason': 'No common stock/benchmark session after event date'}
    row['entry_date'] = common[0]
    if len(common) <= HORIZON:
        return {**row, 'reason': 'Five-session outcome horizon is not complete in retained prices'}
    row['exit_date'] = common[HORIZON]
    prices = [assets[row['entry_date']].get('adj_close'), assets[row['exit_date']].get('adj_close'),
              benchmarks[row['entry_date']].get('adj_close'), benchmarks[row['exit_date']].get('adj_close')]
    if not all(positive(p) for p in prices):
        return {**row, 'reason': 'Missing, non-finite or non-positive adjusted close at entry/exit; no imputation'}
    a0, a1, b0, b1 = prices
    stock, benchmark = a1 / a0 - 1, b1 / b0 - 1
    signed = (1 if direction == 'long' else -1) * (stock - benchmark)
    return {**row, 'status': 'resolved', 'reason': None, 'entry_adjusted_close': a0, 'exit_adjusted_close': a1,
            'benchmark_entry_adjusted_close': b0, 'benchmark_exit_adjusted_close': b1,
            'holding_session_intervals': HORIZON, 'assumed_round_trip_friction': COST,
            'stock_return': stock, 'benchmark_return': benchmark, 'signed_relative_return': signed,
            'net_signed_relative_return': signed - COST, 'always_long_net_relative_return': stock - benchmark - COST,
            'gross_directional_hit': signed > 0, 'net_positive': signed - COST > 0}


def aggregate(trades):
    resolved = [r for r in trades if r['status'] == 'resolved']
    n = len(resolved)
    net = [r['net_signed_relative_return'] for r in resolved]
    baseline = [r['always_long_net_relative_return'] for r in resolved]
    return {'selected': len(trades), 'direction_counts': dict(Counter(r['direction'] for r in trades)),
            'status_counts': dict(Counter(r['status'] for r in trades)), 'resolved': n,
            'mean_net_signed_relative_return': mean(net) if n else None,
            'median_net_signed_relative_return': median(net) if n else None,
            'min_net_signed_relative_return': min(net) if n else None,
            'max_net_signed_relative_return': max(net) if n else None,
            'gross_directional_hits': sum(r['gross_directional_hit'] for r in resolved),
            'gross_directional_hit_rate': sum(r['gross_directional_hit'] for r in resolved) / n if n else None,
            'net_positive_count': sum(r['net_positive'] for r in resolved),
            'mean_always_long_net_relative_return': mean(baseline) if n else None,
            'mean_difference_vs_always_long': mean(a-b for a,b in zip(net, baseline)) if n else None,
            'portfolio_return': None, 'sharpe_ratio': None, 'calibration': None}


def pct(value):
    return 'Not measured' if value is None else f'{100 * value:+.2f}%'


def observe_event(signal, judgment, asset_rows, benchmark_rows):
    """Descriptive price context, independent of the reader's actual abstention."""
    calculated = simulate_event(signal, {**judgment, 'direction': 'long'}, asset_rows, benchmark_rows)
    keys = ['signal_id', 'ticker', 'event_date', 'finding_id', 'status', 'reason',
            'entry_date', 'exit_date', 'stock_return', 'benchmark_return',
            'entry_adjusted_close', 'exit_adjusted_close', 'benchmark_entry_adjusted_close',
            'benchmark_exit_adjusted_close', 'holding_session_intervals']
    row = {key: calculated[key] for key in keys if key in calculated}
    row['actual_ai_direction'] = judgment['direction']
    row['observed_excess_return'] = (row['stock_return'] - row['benchmark_return']) if row['status'] == 'resolved' else None
    return row


def aggregate_context(events):
    resolved = [r for r in events if r['status'] == 'resolved']
    excess = [r['observed_excess_return'] for r in resolved]
    return {'selected': len(events), 'resolved': len(resolved), 'unresolved': len(events)-len(resolved),
            'mean_stock_return': mean(r['stock_return'] for r in resolved) if resolved else None,
            'mean_benchmark_return': mean(r['benchmark_return'] for r in resolved) if resolved else None,
            'mean_observed_excess_return': mean(excess) if excess else None,
            'median_observed_excess_return': median(excess) if excess else None,
            'min_observed_excess_return': min(excess) if excess else None,
            'max_observed_excess_return': max(excess) if excess else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--labels', type=Path, default=D/'signals-ai.json')
    parser.add_argument('--lock', type=Path, default=D/'signals-lock.json')
    args = parser.parse_args()
    lock = read(args.lock)
    assert digest(D/'signals-input.json') == lock['signals_input_sha256'], 'Frozen signal inputs changed'
    assert digest(args.labels) == lock['labels_sha256'], 'Locked AI directions changed'
    assert digest(D/'protocol.md') == lock['protocol_sha256'], 'Declared protocol changed'
    amendment_lock = read(D/'event-study-lock.json')
    assert digest(D/'event-study-amendment.md') == amendment_lock['amendment_sha256'], 'Event-study amendment changed'
    assert digest(args.lock) == amendment_lock['signals_lock_sha256'], 'Amendment signal lock changed'
    assert amendment_lock['event_returns_inspected_before_amendment'] is False
    inputs, labels, selection = read(D/'signals-input.json'), read(args.labels), read(D/'selection.json')
    signals = inputs['signals']
    ids = [s['signal_id'] for s in signals]
    assert 0 < len(ids) <= 20 and len(ids) == len(set(ids))
    assert len(labels) == len(ids) and {r['signal_id'] for r in labels} == set(ids), 'Labels must cover every selected item once'
    assert selection['signals_input_sha256'] == digest(D/'signals-input.json')
    assert random.Random(selection['seed']).sample(selection['eligible_group_keys'], len(ids)) == selection['selected_group_keys'], 'Sample selection changed'
    by_id = {r['signal_id']:r for r in labels}
    for s in signals:
        label = by_id[s['signal_id']]
        assert label['direction'] in ('long','short','abstain') and isinstance(label['rationale'],str) and label['rationale'].strip()
        assert isinstance(label['evidence_ids'],list) and set(label['evidence_ids']) <= {c['evidence_id'] for c in s['citations']}
        assert label['direction']=='abstain' or label['evidence_ids'], 'Directional signals need retained evidence'
    manifest = read(D/'prices/manifest.json')
    assert manifest['status'] == 'complete' and manifest['benchmark']=='SPY'
    hashes = {str(path.relative_to(ROOT)):digest(path) for path in [D/'signals-input.json',args.labels,args.lock,D/'protocol.md',D/'selection.json',D/'prices/manifest.json',D/'event-study-amendment.md',D/'event-study-lock.json',Path(__file__)]}
    prices = {}
    for record in manifest['records']:
        assert record['status'] == 'available'
        for key in ['raw','normalized','csv']:
            path = (ROOT/record[key+'_path']).resolve()
            assert path.is_relative_to(D.resolve()) and digest(path)==record[key+'_sha256'], 'Price artifact changed'
            hashes[str(path.relative_to(ROOT))] = record[key+'_sha256']
        data = read(ROOT/record['normalized_path'])
        assert data['currency']=='USD' and data['ticker']==record['ticker']
        assert data['raw_sha256']==record['raw_sha256']
        prices[data['ticker']] = data['rows']
    trades = [simulate_event(s,by_id[s['signal_id']],prices.get(s['ticker'],[]),prices['SPY']) for s in signals]
    stats = aggregate(trades)
    context = [observe_event(s,by_id[s['signal_id']],prices.get(s['ticker'],[]),prices['SPY']) for s in signals]
    context_stats = aggregate_context(context)
    write(D/'market-context.json', {'method':'Observed market context only; no AI direction, transaction cost, causal effect or strategy return', 'statistics':context_stats,'events':context,'input_hashes':hashes})
    hashes['eval/retrospective/market-context.json'] = digest(D/'market-context.json')
    write(D/'trades.json', {'method':'Independent retrospective events; not portfolio trades','horizon_session_intervals':HORIZON,'friction':COST,'statistics':stats,'events':trades,'input_hashes':hashes})
    hashes['eval/retrospective/trades.json'] = digest(D/'trades.json')
    n = stats['resolved']; counts = stats['status_counts']
    summary = (f"Retrospective reconstruction: {len(signals)} sampled events, {n} resolved directional outcomes, "
               f"{counts.get('abstained',0)} abstentions and {counts.get('unresolved',0)} unresolved horizons. "
               f"Mean net signed return relative to SPY: {pct(stats['mean_net_signed_relative_return'])}. "
               "This is not a record of forecasts made before the events or a portfolio return. "
               f"Separate observed price context: {context_stats['resolved']}/{len(signals)} complete five-session windows; "
               f"mean gross stock-minus-SPY return {pct(context_stats['mean_observed_excess_return'])}. This is not AI forecast accuracy.")
    metrics = [
        {'label':'Selected research events','value':str(len(signals)),'detail':'Seeded issuer/event-day sample from the fixed accepted historical cohort.'},
        {'label':'Resolved / abstained / unresolved','value':f"{n} / {counts.get('abstained',0)} / {counts.get('unresolved',0)}",'detail':'All selected events retained; incomplete horizons are not shortened.'},
        {'label':'Mean net signed relative return','value':pct(stats['mean_net_signed_relative_return']),'detail':f'{n} resolved events; direction × (stock return − SPY return), less 20 basis points assumed friction.'},
        {'label':'Gross directional hits','value':f"{stats['gross_directional_hits']}/{n}" if n else 'Not measured','detail':'Positive signed relative return before friction; flat outcomes are not wins.'},
        {'label':'Net-positive events','value':f"{stats['net_positive_count']}/{n}" if n else 'Not measured','detail':'Positive after the assumed friction; not a portfolio win rate.'},
        {'label':'Always-long baseline mean','value':pct(stats['mean_always_long_net_relative_return']),'detail':'Same resolved events, dates and friction; stock return minus SPY return.'},
        {'label':'Difference versus always-long','value':pct(stats['mean_difference_vs_always_long']),'detail':'Descriptive percentage-point difference on the same event set; no significance claim.'},
    ]
    metrics.extend([
        {'label':'Observed market-context windows','value':f"{context_stats['resolved']}/{len(signals)}",'detail':f"Separate descriptive study of all selected events, irrespective of abstention; {context_stats['unresolved']} incomplete windows retained."},
        {'label':'Observed mean gross stock-minus-SPY return','value':pct(context_stats['mean_observed_excess_return']),'detail':'Unconditional market observation on completed windows; no AI direction, assumed trade, causal attribution or forecast hit rate.'},
    ])
    tables=[{'title':'Resolved-event distribution','columns':['Measure','Value'],'rows':[['Median net relative return',pct(stats['median_net_signed_relative_return'])],['Minimum',pct(stats['min_net_signed_relative_return'])],['Maximum',pct(stats['max_net_signed_relative_return'])]]},
      {'title':'Every sampled event','columns':['ID','Issuer','Hypothetical event date','AI direction','Status','Entry / exit','Net relative return','Reason'],'rows':[[r['signal_id'],r['ticker'],r['event_date'],r['direction'],r['status'],f"{r['entry_date'] or '—'} / {r['exit_date'] or '—'}",pct(r['net_signed_relative_return']),r['reason'] or r['rationale']] for r in trades]}]
    tables.append({'title':'Observed market context — not AI strategy or forecast accuracy','columns':['ID','Issuer','Event date','Status','Entry / exit','Stock return','SPY return','Gross stock minus SPY','Reason'],'rows':[[r['signal_id'],r['ticker'],r['event_date'],r['status'],f"{r['entry_date'] or '—'} / {r['exit_date'] or '—'}",pct(r['stock_return']),pct(r['benchmark_return']),pct(r['observed_excess_return']),r['reason'] or 'Observed price context only'] for r in context]})
    limitations=[
      'The unconditional market-context study was declared after all 20 AI labels were locked as abstentions, but before event-price outcomes were inspected or calculated. It is an exploratory amendment, not the primary directional test.',
      'Issuer mention screening can include incidental matches. Abstentions are preserved; the price context does not establish that a sampled article was an issuer catalyst or caused the observed return.',
      'Signals were reconstructed after the events. The model may know subsequent outcomes; withholding fetched prices does not eliminate hindsight or knowledge contamination.',
      'Retained research and source capture occurred later than hypothetical event dates; later source edits and historical universe selection may introduce look-ahead and selection bias.',
      'The hand-selected eight-issuer universe and at most 20 accepted research events are not an exhaustive or representative investable universe.',
      'This is a descriptive event study, not a capital-constrained portfolio. Repeated issuers and overlapping five-session windows are dependent; no Sharpe, CAGR, portfolio drawdown or statistical skill claim.',
      'Adjusted closes are current public-provider observations, not point-in-time vendor snapshots. Corporate actions and data revisions were not independently reconstructed.',
      'Twenty basis points per event is an illustrative friction assumption; actual spread, market impact, borrow fees, financing and margin are not modelled.',
      'Abstentions and unresolved horizons remain explicit. Always-long comparison uses exactly the same resolved events; it is not buy-and-hold performance across the full 90 days.',
      'No probability calibration or genuine prospective forecast outcomes are evaluated. Existing real forecast records remain unchanged.',
    ]
    result={'kind':'forecast','title':'90-day retrospective research-to-price simulation','status':'retrospective_completed' if n else 'retrospective_no_resolved_signals','evaluator_type':'ai',
      'method':'Locked AI directions from retained issuer-specific research; public Yahoo Finance adjusted closes; next common close entry, five-session exit and fixed 20 bp friction. No signal revision after price outcomes.',
      'summary':summary,'metrics':metrics,'tables':tables,'limitations':limitations,
      'details':{'statistics':stats,'events':trades,'market_context_statistics':context_stats,'market_context_events':context,'event_study_amendment':(D/'event-study-amendment.md').read_text(),'event_study_lock':amendment_lock,'selection':selection,'signal_lock':lock,'protocol':(D/'protocol.md').read_text(),'price_manifest':manifest,'scorer_sha256':digest(Path(__file__))},'input_hashes':hashes}
    write(D/'results.json',result)
    print(json.dumps({'primary':stats,'observed_market_context':context_stats},indent=2,allow_nan=False))


if __name__=='__main__':
    main()
