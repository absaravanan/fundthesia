"""Private calculations must not overwrite shared fund panels or escape via IDs."""
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select, update
from sqlalchemy.orm import aliased

from db.base import SessionLocal
from db.data_models import Feature, LabKpi, ModelBenchmark
from db.types import now
from db.workspace import WorkspaceScopeError
from infra.workspace import workspace_scope
from services.features import store as features
from tests import test_workspace_storage as storage

world = storage.world


async def test_private_numeric_outputs_are_separate_and_shared_panels_remain_identical_for_members(world):
    from services.insights.products import frontier, kpis
    from services.workflow.engine import run_preset
    from services.workflow.step import step
    client, a, _ = world
    at = now()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        shared = features.put(db, entity="organization:same", name="nav", value=10, as_of=at, available_at=at)
        shared_id = shared.id
        db.commit()

    @step("privacy.measurements", input="None", output="dict", critical=True)
    def produce(ctx, _):
        with ctx.session() as db:
            feat = features.put(db, entity="organization:same", name="nav", value=99, as_of=at, available_at=at)
            again = features.put(db, entity="organization:same", name="nav", value=100, as_of=at, available_at=at)
            assert feat.id == again.id and features.latest(db, "organization:same", "nav", at).value == 100
            kpi = kpis.record(db, lab="organization:same", metric="funding_usd_bn", value=99, as_of=at, available_at=at)
            frontier._put(db, model="private-model", benchmark="test", score=99, source="private-calculation",
                          source_ev=kpi.source_ev, available_at=at)
            alias = aliased(Feature)
            assert len(list(db.scalars(select(alias).where(alias.name == "nav")))) == 2
            with pytest.raises(WorkspaceScopeError, match="overwrite shared"):
                shared = db.get(Feature, shared_id)
                shared.value = 999
                db.flush()
            db.rollback()
        # Recreate after the deliberate rolled-back mutation attempt above.
        with ctx.session() as db:
            feat = features.put(db, entity="organization:same", name="nav", value=99, as_of=at, available_at=at)
            kpis.record(db, lab="organization:same", metric="funding_usd_bn", value=99, as_of=at, available_at=at)
            frontier._put(db, model="private-model", benchmark="test", score=99, source="private-calculation", available_at=at)
            return {"feature_id": feat.id, "value": feat.value}

    with workspace_scope(a, "alice"):
        result = await run_preset("research", "personal-numbers", preset_body={"name": "personal-numbers",
            "steps": [{"id": "calculate", "block": "privacy.measurements"}]}, checkpointer=InMemorySaver())
        assert result["status"] == "succeeded", result.get("error")
    for user in ("alice", "bob"):
        with workspace_scope(a, user), SessionLocal() as db:
            assert features.latest(db, "organization:same", "nav", at).value == 10
            assert len(list(db.scalars(select(Feature)))) == 1
            assert list(db.scalars(select(LabKpi))) == []
            assert list(db.scalars(select(ModelBenchmark))) == []
            db.execute(update(Feature).where(Feature.id != shared_id).values(value=777))
            db.commit()
    assert client.get(f'/api/workspaces/{a}/system/runs/{result["id"]}', headers=storage.h("bob")).status_code == 404


def test_private_evidence_cannot_be_materialized_as_a_shared_feature_by_a_runless_producer(world):
    from services.evidence import store
    _, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        evidence = store.put(db, kind="number", value=99, producer="tool:private", available_at=now())
        with pytest.raises(WorkspaceScopeError, match="private evidence"):
            features.put(db, entity="organization:same", name="private-value", value=99, as_of=now(), available_at=now(), inputs=[evidence.id])
        db.rollback()


def test_sql_expressions_cannot_hide_private_measurement_provenance(world):
    from sqlalchemy import literal_column
    from sqlalchemy.dialects.postgresql import insert

    from db.data_models import Feature
    _, wid, _ = world
    with workspace_scope(wid, "alice"), SessionLocal() as db:
        with pytest.raises(WorkspaceScopeError, match="literal validated"):
            db.execute(insert(Feature).values(id="forged-expression", entity="org:x", name="amount", value=1,
                as_of=now(), available_at=now(), source_ev=literal_column("'private-evidence'")))
        db.rollback()
