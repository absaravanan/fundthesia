import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('retrospective_simulate',Path(__file__).parents[1]/'retrospective-simulate.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
DAYS=['2026-09-04','2026-09-08','2026-09-09','2026-09-10','2026-09-11','2026-09-14','2026-09-15']
def rows(values):return [{'date':d,'adj_close':v} for d,v in zip(DAYS,values)]
def signal(day='2026-09-04'):return {'signal_id':'S1','ticker':'TEST','event_date':day}
def label(direction='long'):return {'direction':direction,'rationale':'Synthetic evidence','evidence_ids':['ev1']}

def test_next_common_close_is_strict_and_five_intervals():
    r=m.simulate_event(signal(),label(),rows([50,100,101,102,103,104,110]),rows([50,100,100,100,100,100,102]))
    assert r['entry_date']=='2026-09-08' and r['exit_date']=='2026-09-15'
    assert r['holding_session_intervals']==5
    assert r['net_signed_relative_return']==pytest.approx(.078)
    assert r['always_long_net_relative_return']==pytest.approx(.078)

def test_weekend_entry_and_short_relative_direction():
    r=m.simulate_event(signal('2026-09-06'),label('short'),rows([50,100,99,98,97,96,90]),rows([50,100,100,100,100,100,102]))
    assert r['entry_date']=='2026-09-08'
    assert r['net_signed_relative_return']==pytest.approx(.118)
    assert r['always_long_net_relative_return']==pytest.approx(-.122)

def test_incomplete_horizon_is_unresolved_not_shortened():
    r=m.simulate_event(signal('2026-09-08'),label(),rows([100]*7),rows([100]*7))
    assert r['status']=='unresolved' and r['exit_date'] is None and r['stock_return'] is None

def test_missing_or_nonpositive_price_is_not_imputed():
    for bad in [None,0,float('nan'),-1]:
        r=m.simulate_event(signal(),label(),rows([100,bad,100,100,100,100,101]),rows([100]*7))
        assert r['status']=='unresolved' and r['net_signed_relative_return'] is None

def test_missing_entire_asset_and_abstentions_retained():
    assert m.simulate_event(signal(),label(),[],rows([100]*7))['status']=='unresolved'
    r=m.simulate_event(signal(),label('abstain'),[],[])
    stats=m.aggregate([r])
    assert r['status']=='abstained' and stats['resolved']==0
    assert stats['mean_net_signed_relative_return'] is None and stats['gross_directional_hit_rate'] is None

def test_flat_returns_are_not_wins_and_costs_apply():
    r=m.simulate_event(signal(),label(),rows([100]*7),rows([100]*7))
    assert r['gross_directional_hit'] is False and r['net_positive'] is False
    assert r['net_signed_relative_return']==pytest.approx(-.002)

def test_duplicate_dates_rejected():
    with pytest.raises(AssertionError,match='Duplicate'):
        m.simulate_event(signal(),label(),rows([100]*7)+[{'date':DAYS[0],'adj_close':100}],rows([100]*7))

def test_all_abstain_primary_is_unmeasured_but_context_is_observed():
    judgment=label('abstain')
    assets=rows([50,100,101,102,103,104,110]);benchmark=rows([50,100,100,100,100,100,102])
    primary=m.aggregate([m.simulate_event(signal(),judgment,assets,benchmark)])
    observed=m.observe_event(signal(),judgment,assets,benchmark)
    context=m.aggregate_context([observed])
    assert primary['resolved']==0 and primary['mean_net_signed_relative_return'] is None
    assert context['resolved']==1 and context['mean_observed_excess_return']==pytest.approx(.08)
    assert observed['actual_ai_direction']=='abstain' and judgment['direction']=='abstain'
    assert 'net_signed_relative_return' not in observed and 'gross_directional_hit' not in observed

def test_context_preserves_unmatured_and_null_denominator():
    event=m.observe_event(signal('2026-09-08'),label('abstain'),rows([100]*7),rows([100]*7))
    stats=m.aggregate_context([event])
    assert stats['resolved']==0 and stats['unresolved']==1 and stats['mean_observed_excess_return'] is None
