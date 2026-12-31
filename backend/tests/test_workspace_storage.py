"""Cross-workspace config versions and document privacy through every public path."""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from db.base import SessionLocal
from db.config_models import ConfigObject, PackHead
from db.knowledge_models import DocumentChunk, KnowledgeItem
from db.workspace import WorkspaceScopeError
from infra.workspace import workspace_scope
from services.auth import create_user, issue_token
from services.config import store
from services.workspaces import create
from tests.helpers import prompt_body

os.environ.setdefault("BOOTSTRAP_ON_START", "0")


def h(user="alice", workspace=None):
    result = {"Authorization": f"Bearer storage-{user}"}
    if workspace:
        result["X-Workspace-ID"] = workspace
    return result


@pytest.fixture
def world(db, monkeypatch):
    monkeypatch.setenv("EMBED_BACKEND", "hash")
    from main import app
    for name in ("alice", "bob"):
        create_user(db, user_id=name, email=f"{name}@storage.test", role="admin", audiences=["investment"])
        issue_token(db, name, token=f"storage-{name}")
    a = create(db, name="Workspace A", slug="storage-a", user_id="alice", request_id="storage-a")
    b = create(db, name="Workspace B", slug="storage-b", user_id="alice", request_id="storage-b")
    # Only exercise the newly scoped routes while the rest of the migration stays gated.
    a.runtime_ready = b.runtime_ready = True
    db.commit()
    with TestClient(app) as client:
        r = client.put(f"/api/workspaces/{a.id}/members/bob", headers=h(), json={"user_id": "bob", "role": "admin"})
        assert r.status_code == 200, r.text
        yield client, a.id, b.id


def endpoint(wid, path=""):
    return f"/api/workspaces/{wid}/admin/knowledge{path}"


def test_config_versions_heads_fallbacks_and_pins_are_workspace_owned(world):
    _, a, b = world
    ids = {}
    for wid, value in ((a, "ALPHA"), (b, "BETA")):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            row = store.propose(db, pack="research", kind="prompt", key="summary", body=prompt_body("summary", 1, value, "Research"), status="active")
            ids[wid] = row.id
            assert row.version == 1
            assert store.latest_version(db, "research", "prompt", "summary") == 1
            assert db.get(PackHead, {"pack": "research", "workspace_id": wid}).release_id
            db.commit()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        store.propose(db, pack=store.GLOBAL_PACK, kind="prompt", key="only-a", body=prompt_body("only-a", 1, "PRIVATE CONFIG", "Research"), status="active")
        view = store.ConfigView(db, "research")
        db.commit()
    with workspace_scope(b, "alice"), SessionLocal() as db:
        assert "BETA" in store.get_active(db, "research", "prompt", "summary").body["text"]
        assert db.get(ConfigObject, ids[a]) is None
        assert {r.id for r in store.list_objects(db, kind="prompt")} == {ids[b]}
        with pytest.raises(store.ConfigNotFound):
            store.get_active(db, "research", "prompt", "only-a")
        with pytest.raises(store.ConfigNotFound):
            view.get("prompt", "summary")
        db.execute(update(ConfigObject).where(ConfigObject.id == ids[a]).values(status="retired"))
        db.commit()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert db.get(ConfigObject, ids[a]).status == "active"


def test_session_cannot_reuse_identity_map_across_workspaces_or_users(world):
    _, a, b = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        row = store.propose(db, pack="research", kind="prompt", key="summary", body=prompt_body("summary", 1, "A", "B"))
        db.commit()
        assert db.get(ConfigObject, row.id) is row
        with workspace_scope(b, "alice"), pytest.raises(WorkspaceScopeError):
            db.get(ConfigObject, row.id)
        with workspace_scope(a, "bob"), pytest.raises(WorkspaceScopeError):
            db.execute(select(ConfigObject))
        assert db.get(ConfigObject, row.id) is row


def test_private_documents_search_chunks_compile_and_explicit_share(world):
    client, a, b = world
    payload = {"kind": "document", "title": "Private memo", "text": "Private acquisition analysis secret phrase", "visibility": "private"}
    r = client.post(endpoint(a), headers=h(), json=payload)
    assert r.status_code == 201, r.text
    private = r.json()
    kid = private["id"]
    for user, wid in (("bob", a), ("alice", b)):
        assert client.get(endpoint(wid, f"/{kid}"), headers=h(user)).status_code == 404
        assert client.get(endpoint(wid) + "?kind=document", headers=h(user)).json() == []
        assert client.get(endpoint(wid, "/search?q=acquisition"), headers=h(user)).json() == []
    assert client.get(endpoint(a, "/search?q=acquisition"), headers=h()).json()[0]["item_id"] == kid
    with workspace_scope(a, "alice"), SessionLocal() as db:
        chunk_id = db.scalar(select(DocumentChunk.id).where(DocumentChunk.item_id == kid))
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(DocumentChunk, chunk_id) is None
        assert db.scalar(select(DocumentChunk.id).where(DocumentChunk.id == chunk_id)) is None
    assert client.post(endpoint(a, "/compile-wiki"), headers=h(), json={"title": "Shared wiki", "document_ids": [kid]}).status_code == 422
    private_wiki = client.post(endpoint(a, "/compile-wiki"), headers=h(), json={"title": "My wiki", "document_ids": [kid], "visibility": "private"})
    assert private_wiki.status_code == 201, private_wiki.text
    assert client.get(endpoint(a, "/" + private_wiki.json()["id"]), headers=h("bob")).status_code == 404
    # Ordinary editing never turns a private document into shared material.
    assert client.put(endpoint(a, "/" + kid), headers=h(), json={**payload, "visibility": "workspace"}).status_code == 422
    share = {"expected_updated_at": private["updated_at"], "confirm_workspace_sharing": True}
    assert client.post(endpoint(a, f"/{kid}/share"), headers=h("bob"), json=share).status_code == 404
    assert client.post(endpoint(a, f"/{kid}/share"), headers=h(), json={**share, "expected_updated_at": "stale"}).status_code == 409
    r = client.post(endpoint(a, f"/{kid}/share"), headers=h(), json=share)
    assert r.status_code == 200, r.text
    assert client.get(endpoint(a, f"/{kid}"), headers=h("bob")).json()["visibility"] == "workspace"
    assert client.get(endpoint(a, "/search?q=acquisition"), headers=h("bob")).json()[0]["item_id"] == kid
    assert client.get(endpoint(b, f"/{kid}"), headers=h()).status_code == 404
    # Sharing the source does not silently share an already-created private wiki.
    assert client.get(endpoint(a, "/" + private_wiki.json()["id"]), headers=h("bob")).status_code == 404


def test_private_upload_download_and_blob_namespace(world):
    client, a, b = world
    r = client.post(endpoint(a, "/upload?filename=secret.txt&visibility=private"), headers=h(), content=b"private attachment bytes")
    assert r.status_code == 201, r.text
    kid = r.json()["id"]
    assert client.get(endpoint(a, f"/{kid}/download"), headers=h()).content == b"private attachment bytes"
    assert client.get(endpoint(a, f"/{kid}/download"), headers=h("bob")).status_code == 404
    assert client.get(endpoint(b, f"/{kid}/download"), headers=h()).status_code == 404
    with workspace_scope(a, "alice"), SessionLocal() as db:
        key = db.get(KnowledgeItem, kid).blob_key
        assert key.startswith("knowledge/")


def test_cross_workspace_parent_relationship_is_rejected_by_database(world):
    client, a, b = world
    r = client.post(endpoint(a), headers=h(), json={"kind": "document", "title": "Shared A", "text": "Evidence"})
    kid = r.json()["id"]
    with workspace_scope(b, "alice"), SessionLocal() as db:
        db.add(DocumentChunk(id="forged-chunk", item_id=kid, ordinal=0, text="foreign", embedding=[0.] * 384, model="test"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_owned_tables_reject_unscoped_core_sql_and_bulk_ownership_changes(world):
    from sqlalchemy import text
    from sqlalchemy.dialects.postgresql import insert
    _, a, b = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        row = store.propose(db, pack="research", kind="prompt", key="summary", body=prompt_body("summary", 1, "A", "B"))
        db.commit()
        with pytest.raises(WorkspaceScopeError):
            db.execute(select(ConfigObject.__table__))
        with pytest.raises(WorkspaceScopeError):
            db.execute(text("select * from config_objects"))
        with pytest.raises(WorkspaceScopeError):
            db.execute(update(ConfigObject).where(ConfigObject.id == row.id).values(workspace_id=b))
        with pytest.raises(WorkspaceScopeError):
            db.execute(insert(ConfigObject).values(id="forged", workspace_id=b))


def test_config_file_mount_cannot_be_reused_for_another_workspace(world):
    from services.config.backend import ConfigBackend
    _, a, b = world
    with workspace_scope(a, "alice"):
        mount = ConfigBackend(author="user:alice")
    with workspace_scope(b, "alice"), pytest.raises(store.ConfigError):
        mount.read("/packs/research/prompts/summary.md")


def make_source(db, suffix):
    from db.platform_models import Connection, SourceItem
    from db.types import new_id, now, sha256
    claim = "The company announced a new research product."
    connection = Connection(connection_id=new_id("conn"), connector_type="rss", category="source", name="Research", slug="same-source")
    db.add(connection)
    db.flush()
    item = SourceItem(item_id=f"item-{suffix}", connection_id=connection.connection_id, connector_type="rss", stream="feed",
                      external_id="same-external-item", kind="article", title="Research update", text=claim,
                      available_at=now(), published_at=now(), first_seen_at=now(), content_hash=sha256(claim))
    db.add(item)
    db.flush()
    return item


def test_shared_insights_and_evidence_belong_to_workspace_not_creator(world):
    from db.insight_models import Insight, InsightLedger, Story
    from db.types import new_id, now
    from services.evidence import store as evidence
    from services.verify import ledger
    client, a, b = world
    recorded = {}
    for wid, suffix in ((a, "a"), (b, "b")):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            item = make_source(db, suffix)
            ev = evidence.put(db, kind="quote", value=item.text, source_item_id=item.item_id, producer="step:extract")
            story = Story(id=new_id("sto"), title="Research update")
            db.add(story)
            db.flush()
            insight = Insight(id=new_id("ins"), story_id=story.id, type="research", claim=item.text,
                              evidence_ids=[ev.id], citations=[{"text": item.text, "ev": [ev.id], "status": "ok"}],
                              audience_takes={"general": {"summary": "A shared research update"}},
                              status="published", tier="medium", available_at=now())
            db.add(insight)
            db.flush()
            entry = ledger.append(db, insight, "published")
            assert entry.seq == 1
            assert db.get(InsightLedger, 1).insight_id == insight.id
            assert ledger.verify_insight_ledger(db) == (True, None)
            db.commit()
            recorded[wid] = (insight.id, ev.id)
    for user in ("alice", "bob"):
        r = client.get(f"/api/workspaces/{a}/intel/feed?audience=general&days=3", headers=h(user))
        assert r.status_code == 200, r.text
        cards = r.json()["insights"]
        assert [c["id"] for c in cards] == [recorded[a][0]]
        assert cards[0]["take"]["summary"] == "A shared research update"
        assert client.get(f"/api/workspaces/{a}/intel/insights/{recorded[b][0]}", headers=h(user)).status_code == 404
        assert client.get(f"/api/workspaces/{a}/intel/evidence/{recorded[b][1]}", headers=h(user)).status_code == 404
        assert client.get(f"/api/workspaces/{a}/intel/evidence/{recorded[a][1]}", headers=h(user)).status_code == 200


def test_tool_evidence_is_private_and_content_identity_includes_workspace_and_owner(world):
    from db.data_models import Evidence
    from db.types import now
    from services.evidence import store as evidence
    client, a, b = world
    ids = {}
    for wid, user in ((a, "alice"), (a, "bob"), (b, "alice")):
        with workspace_scope(wid, user), SessionLocal() as db:
            private = evidence.put(db, kind="tool_result", value={"private_query": "Confidential research"}, producer="tool:research", available_at=now())
            shared = evidence.put(db, kind="number", value=42, producer="feature:research", available_at=now())
            db.commit()
            ids[(wid, user)] = (private.id, shared.id)
    assert len({row[0] for row in ids.values()}) == 3
    assert ids[(a, "alice")][1] == ids[(a, "bob")][1]
    assert ids[(a, "alice")][1] != ids[(b, "alice")][1]
    assert client.get(f"/api/workspaces/{a}/intel/evidence/{ids[(a, 'alice')][0]}", headers=h("bob")).status_code == 404
    assert client.get(f"/api/workspaces/{a}/intel/evidence/{ids[(a, 'alice')][0]}", headers=h()).status_code == 200
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(Evidence, ids[(a, "alice")][0]) is None
        assert ids[(a, "alice")][0] not in {r.id for r in db.scalars(select(Evidence))}


def test_source_cursor_upsert_and_evidence_cannot_reference_another_workspace(world):
    from sqlalchemy.dialects.postgresql import insert

    from db.data_models import Evidence
    from db.platform_models import SourceCursor
    from db.types import now
    _, a, b = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        item = make_source(db, "a")
        source_id, connection_id = item.item_id, item.connection_id
        db.execute(insert(SourceCursor).values(connection_id=connection_id, stream="feed", cursor={"page": 1})
                   .on_conflict_do_update(index_elements=["connection_id", "stream"], set_={"cursor": {"page": 1}}))
        db.commit()
    with workspace_scope(b, "alice"), SessionLocal() as db:
        # A colliding upsert cannot overwrite the other workspace's cursor.
        db.execute(insert(SourceCursor).values(connection_id=connection_id, stream="feed", cursor={"page": 9})
                   .on_conflict_do_update(index_elements=["connection_id", "stream"], set_={"cursor": {"page": 9}}))
        db.commit()
        assert db.get(SourceCursor, (connection_id, "feed")) is None
        db.add(Evidence(id="forged-source-evidence", kind="quote", value="foreign", source_item_id=source_id,
                        producer="step:extract", available_at=now()))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert db.get(SourceCursor, (connection_id, "feed")).cursor == {"page": 1}
