from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import settings
from db.kg_models import RegisterChangelog
from db.platform_models import Connection, Schedule
from services.config.import_export import import_pack
from services.kg import claims, discovery, register, resolve
from services.kg.er_fixture import FIXTURE, GOLD_SAME
from services.kg.queries import exposure_paths, exposure_tickers, positions, thesis_state
from services.kg.reconcile import reconcile
from services.kg.seed import load_register
from services.kg.snapshot import export_snapshot, import_snapshot

UTC = timezone.utc


def _frontier(db):
    import_pack(db, settings.PACKS_DIR / "frontier")
    stats = load_register(db, "frontier")
    db.commit()
    return stats


def test_frontier_pack_loads_into_graph(db):
    stats = _frontier(db)
    assert stats["entities"] == 57 and stats["theses"] == 14 and stats["exposure_edges"] >= 40
    paths = exposure_paths(db, "lab:anthropic")
    tick = {p["ticker"]: p for p in paths}
    assert tick["IREN"]["held"] and tick["IREN"]["disclosed"] and tick["AMZN"]["held"]
    assert paths[0]["held"]  # held names first
    assert {"IREN", "AMZN", "NVDA", "GOOGL"} <= exposure_tickers(db)
    t1 = thesis_state(db, "thesis:T1")
    assert len(t1["pillars"]) == 2 and "IREN" in t1["about"]
    assert positions(db)[0]["ticker"] in ("IREN", "AMZN")
    # idempotent
    assert load_register(db, "frontier")["entities"] == stats["entities"]
    n_log = db.query(RegisterChangelog).count()
    load_register(db, "frontier")
    assert db.query(RegisterChangelog).count() == n_log


def test_reconciler_derives_connections_and_gates_x(db, monkeypatch):
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
    monkeypatch.delenv("TWITTER_BEARER_TOKEN", raising=False)
    _frontier(db)
    stats = reconcile(db)
    db.commit()
    conns = db.query(Connection).all()
    assert stats["created"] == len(conns) > 20
    assert not any(c.connector_type == "x" for c in conns)  # off until a key exists
    edgar = next(c for c in conns if c.connector_type == "edgar")
    assert edgar.config["user_agent"] and edgar.config["ciks"] == ["2130357"]
    assert db.query(Schedule).filter(Schedule.target_kind == "connector").count() == len(conns)
    # retire a lab → its connections are disabled, history kept
    register.set_status(db, "lab:xai", "retired", actor="test")
    reconcile(db)
    db.commit()
    xai = [c for c in db.query(Connection).all() if "lab:xai" in c.tags]
    assert xai and not any(c.is_enabled for c in xai)
    monkeypatch.setenv("X_BEARER_TOKEN", "t")
    reconcile(db)
    assert db.query(Connection).filter(Connection.connector_type == "x").count() >= 3


def test_reconcile_only_x_with_twitter_credentials(db, monkeypatch):
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
    monkeypatch.setenv("TWITTER_BEARER_TOKEN", "twitter-token")
    _frontier(db)
    reconcile(db, connector_type="x")
    connections = db.query(Connection).all()
    assert connections and all(c.connector_type == "x" and c.is_enabled for c in connections)
    assert db.query(Schedule).count() == len(connections)
    reconcile(db, connector_type="x")
    assert db.query(Connection).count() == len(connections)


def test_backdated_affiliation_invisible_in_earlier_replay(db):
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    register.upsert_node(db, id="lab:a", kind="lab", name="A", status="core", recorded_at=t0)
    register.upsert_node(db, id="lab:b", kind="lab", name="B", status="core", recorded_at=t0)
    register.upsert_node(db, id="person:p", kind="person", name="P Q", status="watch", recorded_at=t0)
    register.record_affiliation(db, person="person:p", org="lab:a", valid_from=t0, recorded_at=t0)
    week2, week10 = t0 + timedelta(weeks=2), t0 + timedelta(weeks=10)
    # learned in week 10 that P moved to B in week 2
    register.end_affiliation(db, person="person:p", org="lab:a", valid_to=week2, actor="test", recorded_at=week10)
    register.record_affiliation(db, person="person:p", org="lab:b", valid_from=week2, recorded_at=week10)
    at_week3 = {a.org_id for a in register.affiliations_as_of(db, "person:p", week2 + timedelta(days=7))}
    assert at_week3 == {"lab:a"}  # a week-3 replay did not know yet
    assert {a.org_id for a in register.affiliations_as_of(db, "person:p", week10 + timedelta(days=1))} == {"lab:b"}
    assert {n["id"] for n in register.register_as_of(db, t0 - timedelta(days=1))} == set()
    with pytest.raises(register.RegisterError):
        register.record_affiliation(db, person="person:p", org="lab:a",
                                    valid_from=datetime.now(UTC) + timedelta(days=3))


def test_identity_rename_keeps_numeric_id_and_conflicts_raise(db):
    register.upsert_node(db, id="person:x", kind="person", name="X Y", status="watch")
    register.upsert_node(db, id="person:z", kind="person", name="Z W", status="watch")
    register.link_identity(db, node="person:x", platform="github", handle="old", numeric_id="42")
    register.link_identity(db, node="person:x", platform="github", handle="new", numeric_id="42")
    assert [i.handle for i in register.identities_as_of(db, "person:x")] == ["new"]
    assert register.find_by_identity(db, "github", numeric_id="42").id == "person:x"
    with pytest.raises(register.RegisterError):
        register.link_identity(db, node="person:z", platform="github", handle="new")


def test_claims_survivorship_and_locks(db):
    register.upsert_node(db, id="person:c", kind="person", name="C D", status="watch")
    claims.add(db, entity="person:c", prop="employer", value="lab:a", reliability="C")
    claims.add(db, entity="person:c", prop="employer", value="lab:b", reliability="A")
    assert claims.current(db, "person:c")["employer"]["value"] == "lab:b"
    claims.lock(db, entity="person:c", prop="employer", value="lab:z", actor="user:pm")
    claims.add(db, entity="person:c", prop="employer", value="lab:q", reliability="A", author="agent:register")
    cur = claims.current(db, "person:c")["employer"]
    assert cur["value"] == "lab:z" and cur["locked"] and cur["competing"] >= 1
    assert db.query(RegisterChangelog).filter_by(action="competing_claim").count() == 1


# --- entity resolution fixtures -------------------------------------------------------------



def _records():
    return [resolve.PersonRecord(id=i, name=n, orgs=o, coauthors=c, handles=h, strong=s, declared=d)
            for i, n, o, c, h, s, d in FIXTURE]


def test_fellegi_sunter_pairwise_f1_and_ambiguous_names_queue():
    props = resolve.propose(_records())
    auto = {(p.a, p.b) for p in props if p.decision == "same"}
    m = resolve.pairwise_f1(auto, GOLD_SAME)
    assert m["precision"] == 1.0 and m["f1"] >= 0.85, (m, auto)
    by_pair = {(p.a, p.b): p for p in props}
    assert by_pair[("p5", "p6")].decision == "queue"  # romanised common name: never auto-merge
    assert by_pair[("p7", "p8")].anchor.startswith("shared s2")
    assert by_pair[("p11", "p12")].anchor and "declares" in by_pair[("p11", "p12")].anchor


def test_splink_agrees_with_python_scorer():
    sp = resolve.propose(_records(), use_splink=True)
    splink = {(p.a, p.b): next((e["probability"] for e in p.evidence if e["comparison"] == "splink"), None) for p in sp}
    assert splink[("p1", "p2")] is not None and splink[("p3", "p4")] > splink[("p10", "p9")]


def test_judgements_transitive_and_merge_redirects(db):
    for i in ("a", "b", "c", "d"):
        register.upsert_node(db, id=f"person:{i}", kind="person", name=f"{i} x", status="watch")
    resolve.judge(db, "person:a", "person:b", "same", by="test")
    resolve.judge(db, "person:b", "person:c", "same", by="test")
    assert resolve.implied_verdict(db, "person:a", "person:c") == "same"
    resolve.judge(db, "person:c", "person:d", "not_same", by="test")
    assert resolve.implied_verdict(db, "person:a", "person:d") == "not_same"
    with pytest.raises(register.RegisterError):
        resolve.judge(db, "person:a", "person:d", "same", by="test")
    p = resolve.Proposal(a="person:a", b="person:c", weight=9, probability=0.99, evidence=[], decision="same")
    assert resolve.apply(db, [p])["merged"] == 1
    assert register.resolve_id(db, "person:c") == "person:a"
    assert register.current_status(db, "person:c") == "retired"


def test_discovery_funnel_dedupes_and_scores(db):
    _frontier(db)
    assert discovery.add_candidate(db, kind="lab", name="Anthropic", source="hf_trending", evidence={}) is None
    discovery.from_hf_trending(db, [{"id": "newlab/model-x", "likes": 900}, {"id": "openai/gpt-oss"}])
    c = discovery.add_candidate(db, kind="lab", name="newlab", source="epoch_notable_models", evidence={"model": "X"})
    assert set(c.sources) == {"hf_trending", "epoch_notable_models"} and c.score >= 2
    assert discovery.inbox(db)[0].name == "newlab"
    n = discovery.from_form_d(db, [{"issuer": "Stealth Co", "accession": "1", "related_persons": ["Jan Leike"]}],
                              alumni_names={"Jan Leike"})
    assert n == 1


def test_snapshot_roundtrip(db, tmp_path: Path):
    _frontier(db)
    counts = export_snapshot(db, tmp_path / "register.json.gz")
    assert counts["kg_nodes"] > 60
    with pytest.raises(RuntimeError):
        import_snapshot(db, tmp_path / "register.json.gz")
    from conftest import truncate_all
    db.close()
    truncate_all()
    from db.base import SessionLocal
    s = SessionLocal()
    from services.workspaces import ensure_frontier
    ensure_frontier(s)
    s.commit()
    stats = import_snapshot(s, tmp_path / "register.json.gz")
    s.commit()
    assert stats["kg_nodes"] == counts["kg_nodes"]
    assert {p["ticker"] for p in exposure_paths(s, "lab:anthropic")} >= {"IREN", "AMZN"}
    s.close()
