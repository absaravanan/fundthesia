"""Execution snapshots must remain truthful after retries and later ledger mutations."""
from tests.test_ather_port import client, h  # noqa: F401
from tests.test_pipeline_drilldown import _seed, T0
from services.workflow.trace import snapshot, freeze_decisions, flow_definition
from db.workflow_models import WorkflowRun, StepRun, ItemStage


def seed(db):
    _seed(db)
    run = db.get(WorkflowRun, 'dd-run')
    run.params = {'__preset_body__': {'steps': [
        {'id': 'prefilter', 'block': 'news.prefilter'},
        {'id': 'extract', 'block': 'news.extract', 'input_from': 'prefilter', 'fan_out': True}]}}
    db.commit()
    return run


def get(client, tail):
    response = client.get('/api/system/runs/dd-run/stages/' + tail, headers=h('admin'))
    assert response.status_code == 200, response.text
    return response.json()


def test_legacy_exclusions_do_not_invent_boundaries(client, db):
    run = seed(db)
    assert flow_definition(db, run)['steps'][1]['depends_on'] == ['prefilter']
    inputs = get(client, 'prefilter?view=input')
    assert inputs['coverage'] == 'unavailable' and inputs['records'] == []
    filtered = get(client, 'prefilter?view=filtered')
    assert filtered['coverage'] == 'legacy_ledger'
    assert filtered['total'] == 1
    assert filtered['records'][0]['drop_reason'] == 'score 1.04 < 1.5'
    assert filtered['records'][0]['title'] == 'Customer webinar'


def test_snapshot_pagination_redaction_and_immutable_decisions(client, db):
    seed(db)
    row = StepRun(id='snapshot-step', run_id='dd-run', step='prefilter', kind='deterministic', status='succeeded', started_at=T0,
                  detail={'trace': {'version': 1, 'input': snapshot(['dd-sto-1', 'dd-sto-2'], 'list[story_id]'),
                                    'output': snapshot([{'story_id': 'dd-sto-1', 'api_key': 'private'}])}})
    db.add(row)
    db.flush()
    freeze_decisions(db, row)
    db.commit()
    db.query(ItemStage).filter(ItemStage.step == 'prefilter').delete()
    db.commit()
    inputs = get(client, 'prefilter?view=input&limit=1&offset=1')
    assert inputs['total'] == 2 and inputs['records'][0]['unit_id'] == 'dd-sto-2'
    assert inputs['coverage'] == 'snapshot'
    outputs = get(client, 'prefilter?view=output')
    assert outputs['redacted'] and outputs['records'][0]['value']['api_key'] == '[redacted]'
    assert get(client, 'prefilter?view=filtered')['records'][0]['unit_id'] == 'dd-sto-2'
    assert client.get('/api/system/runs/dd-run/stages/prefilter?view=bogus', headers=h('admin')).status_code == 422
    assert client.get('/api/system/runs/dd-run/stages/prefilter?attempt=other', headers=h('admin')).status_code == 404


def test_snapshot_bounds_and_absence():
    result = snapshot(list(range(10003)))
    assert result['total'] == 10003 and len(result['records']) == 10000 and result['truncated']
    assert snapshot(None)['records'] == []
    assert snapshot({'nested': {'password': 'secret'}})['redacted']


async def test_engine_captures_fan_inputs_outputs_before_ledger_is_reused(db, fake_llm):
    from services.workflow.tests.test_engine import _seed as engine_seed
    from services.workflow import engine
    from langgraph.checkpoint.memory import InMemorySaver
    engine_seed(db)
    fake_llm.script = lambda req: {'label': 'verified'}
    run = await engine.run_preset('toy', 'toy', checkpointer=InMemorySaver())
    assert run['status'] == 'succeeded'
    db.expire_all()
    rows = db.query(StepRun).filter(StepRun.run_id == run['id'], StepRun.step == 'label', StepRun.fan_index.isnot(None)).all()
    assert len(rows) == 3
    assert {r.detail['trace']['input']['records'][0] for r in rows} == {'alpha', 'beta', 'gamma'}
    assert all(r.detail['trace']['output']['records'][0]['label'] == 'verified' for r in rows)
    assert all(r.detail['trace']['decisions'] for r in rows)
