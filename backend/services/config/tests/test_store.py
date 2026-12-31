from pathlib import Path

import pytest

from services import audit
from services.config import store
from services.config.import_export import export_pack, import_pack
from tests.helpers import prompt_body


def test_lifecycle_and_rollback(db):
    r1 = store.propose(db, pack="p", kind="prompt", key="t", body=prompt_body("t", 1, "s", "u"), status="active")
    r2 = store.propose(db, pack="p", kind="prompt", key="t", body=prompt_body("t", 2, "s2", "u"))
    assert r2.status == "draft" and r2.parent_version == 1
    assert store.get_active(db, "p", "prompt", "t").version == 1
    store.set_status(db, r2, "shadow")
    store.set_status(db, r2, "active", approved_by="user:me")
    assert store.get_active(db, "p", "prompt", "t").version == 2
    db.refresh(r1)
    assert r1.status == "retired"
    store.rollback(db, "p", "prompt", "t", 1, actor="user:me")
    assert store.get_active(db, "p", "prompt", "t").version == 1
    with pytest.raises(store.ConfigError):
        store.set_status(db, r1, "draft")
    assert audit.verify_chain(db) == (True, None)


def test_validation_is_lint_style_and_enforces_hard_limits(db):
    with pytest.raises(store.ConfigError, match="trust_tier"):
        store.propose(db, pack="p", kind="agent", key="a", body={"front": {"id": "a"}, "text": ""})
    with pytest.raises(store.ConfigError, match="tool-less"):
        store.propose(db, pack="p", kind="agent", key="a",
                      body={"front": {"id": "a", "trust_tier": "reader", "tools": ["web_search"]}, "text": ""})
    with pytest.raises(store.ConfigError, match="infrastructure"):
        store.propose(db, pack="p", kind="block", key="b",
                      body={"block": "b", "infrastructure": True, "impl": {"kind": "agent", "agent": "x"}})
    with pytest.raises(store.ConfigError, match="unknown step"):
        store.propose(db, pack="p", kind="preset", key="x",
                      body={"name": "x", "steps": [{"id": "a", "depends_on": ["zz"]}]})


def test_view_pins_versions_and_frozen_replay(db):
    store.propose(db, pack="p", kind="rules", key="gates", body={"id": "gates", "table": {"v": 1}}, status="active")
    v = store.ConfigView(db=db, pack="p")
    assert v.body("rules", "gates")["table"] == {"v": 1}
    pins = dict(v.pins)
    store.propose(db, pack="p", kind="rules", key="gates", body={"id": "gates", "table": {"v": 2}}, status="active")
    replay = store.ConfigView(db=db, pack="p", pins=pins, frozen=True)
    assert replay.body("rules", "gates")["table"] == {"v": 1}
    with pytest.raises(store.ConfigNotFound):
        replay.body("rules", "other")


def test_import_export_roundtrip_and_reimport_as_draft(db, tmp_path: Path):
    src = tmp_path / "demo"
    (src / "prompts").mkdir(parents=True)
    (src / "rules").mkdir()
    (src / "theses").mkdir()
    (src / "pack.yaml").write_text("name: demo\ntitle: Demo\n")
    (src / "prompts" / "triage.md").write_text("---\nid: triage\nversion: 1\n---\n# system\nS\n# user\n{{x}}\n")
    (src / "rules" / "gates.json").write_text('{"id": "gates", "table": {"rows": []}}')
    (src / "theses" / "all.yaml").write_text("- {id: T1, title: One}\n- {id: T2, title: Two}\n")
    stats = import_pack(db, src)
    assert stats == {"created": 5, "unchanged": 0, "drafts": 0}
    assert import_pack(db, src)["unchanged"] == 5
    (src / "rules" / "gates.json").write_text('{"id": "gates", "table": {"rows": [1]}}')
    assert import_pack(db, src)["drafts"] == 1
    assert store.get_active(db, "demo", "rules", "gates").body["table"] == {"rows": []}
    out = tmp_path / "out"
    assert export_pack(db, "demo", out) == 5
    assert (out / "prompts" / "triage.md").read_text().startswith("---\nid: triage")
    db2_stats = import_pack(db, out, pack="demo")
    assert db2_stats["drafts"] == 0
