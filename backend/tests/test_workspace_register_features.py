"""Real store operations with colliding keys across two fund workspaces."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from db.base import SessionLocal
from db.data_models import Feature, PriceBar
from db.kg_models import Edge, Node, RegisterChangelog, ResolutionQueueItem
from db.workspace import WorkspaceScopeError
from infra.workspace import workspace_scope
from services.features import fundamentals, prices
from services.features import store as features
from services.kg import register
from services.kg.snapshot import export_snapshot, import_snapshot
from tests import test_workspace_storage as storage

world = storage.world
T = datetime(2026, 10, 1, tzinfo=timezone.utc)


def test_same_register_ids_sequences_and_market_keys_are_independent(world):
    _, a, b = world
    for wid, label, value in ((a, "Credit A", 10.), (b, "Growth B", 90.)):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            register.upsert_node(db, id="org:common", kind="org", name=label, pack="research", status="watch")
            assert db.scalar(select(RegisterChangelog.seq)) == 1
            features.put(db, entity="org:common", name="nav", value=value, as_of=T, available_at=T)
            # Reusing a natural key updates only the current workspace.
            features.put(db, entity="org:common", name="nav", value=value + 1, as_of=T, available_at=T)
            prices.upsert_bar(db, {"ticker": "SAME", "date": "2026-10-01", "close": value}, source="test")
            facts = [{"concept": "NAV", "end": "2026-09-30", "val": value, "accn": "same", "filed": "2026-10-01"}]
            assert fundamentals.load_facts(db, cik="1", ticker="SAME", facts=facts) == 1
            assert fundamentals.load_facts(db, cik="1", ticker="SAME", facts=facts) == 0
            db.commit()
    for wid, label, value in ((a, "Credit A", 10.), (b, "Growth B", 90.)):
        with workspace_scope(wid, "bob" if wid == a else "alice"), SessionLocal() as db:
            assert db.get(Node, "org:common").name == label
            assert features.latest(db, "org:common", "nav", T).value == value + 1
            assert prices.closes(db, "SAME", T + timedelta(days=2))[0][1] == value
            assert fundamentals.as_filed(db, cik="1", concept="NAV", period_end="2026-09-30", as_of=T).value == value
            assert db.get(PriceBar, ("SAME", T.date())).close == value
            assert db.get(Node, {"id": "org:common", "workspace_id": b if wid == a else a}) is None


def test_register_references_and_updates_cannot_cross_workspace(world):
    _, a, b = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        register.upsert_node(db, id="org:only-a", kind="org", name="Only A")
        db.commit()
    with workspace_scope(b, "alice"), SessionLocal() as db:
        register.upsert_node(db, id="org:only-b", kind="org", name="Only B")
        db.add(Edge(id="foreign-edge", src="org:only-b", dst="org:only-a", kind="about"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        assert db.execute(update(Node).where(Node.id == "org:only-a").values(name="corrupt")).rowcount == 0
        db.commit()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert db.get(Node, "org:only-a").name == "Only A"


def test_snapshot_is_workspace_bound_and_does_not_export_foreign_register(world, tmp_path):
    _, a, b = world
    archive = tmp_path / "register.gz"
    with workspace_scope(a, "alice"), SessionLocal() as db:
        register.upsert_node(db, id="org:only-a", kind="org", name="Only A")
        db.commit()
        assert export_snapshot(db, archive)["kg_nodes"] == 1
    with workspace_scope(b, "alice"), SessionLocal() as db:
        with pytest.raises(ValueError, match="another workspace"):
            import_snapshot(db, archive)
        assert list(db.scalars(select(Node))) == []


def test_bulk_upserts_and_resolution_pairs_are_workspace_local(world):
    _, a, b = world
    for wid, value in ((a, 10.), (b, 90.)):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            db.execute(insert(PriceBar).values([{"ticker": "X", "date": T.date(), "close": value, "source": "test", "available_at": T}])
                       .on_conflict_do_nothing(index_elements=["ticker", "date"]))
            db.execute(insert(ResolutionQueueItem).values(id="same-pair", a="p:a", b="p:b", probability=value / 100)
                       .on_conflict_do_nothing(constraint="uq_resolution_queue_pair"))
            db.commit()
            assert db.get(ResolutionQueueItem, "same-pair").probability == value / 100
            assert db.get(PriceBar, ("X", T.date())).close == value
            with pytest.raises(WorkspaceScopeError):
                db.execute(insert(PriceBar).values([{"workspace_id": b if wid == a else a, "ticker": "Y", "date": T.date(), "close": 1, "source": "test", "available_at": T}]))
            assert len(list(db.scalars(select(Feature)))) == 0
