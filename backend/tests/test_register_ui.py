# ruff: noqa: F811
from sqlalchemy import select

from db.kg_models import Candidate, Channel, Identity, Node
from db.platform_models import Connection
from services.kg import register
from tests.test_ather_port import client, h  # noqa: F401


def candidate(db, cid="candidate", kind="lab", name="Review Lab", linked=None):
    row = Candidate(id=cid, kind=kind, key=cid, name=name, sources=["test-source"], evidence=[{"url": "https://example.com/research"}], linked_entity=linked)
    db.add(row)
    db.commit()
    return row


def test_promote_materializes_entity_is_idempotent_and_can_be_reverted(client, db):
    candidate(db)
    path = "/api/system/register/candidates/candidate"
    assert client.post(path, headers=h(), json={"status": "promoted"}).status_code == 403
    assert client.post(path, headers=h("admin"), json={"status": "anything"}).status_code == 422
    response = client.post(path, headers=h("admin"), json={"status": "promoted", "rationale": "Reviewed sources"})
    assert response.status_code == 200, response.text
    entity = response.json()["entity"]
    db.expire_all()
    assert db.get(Node, entity).name == "Review Lab"
    assert register.current_status(db, entity) == "watch"
    db.commit()
    before = client.get("/api/system/register/changelog", headers=h("admin")).json()
    assert client.post(path, headers=h("admin"), json={"status": "promoted"}).json()["entity"] == entity
    after = client.get("/api/system/register/changelog", headers=h("admin")).json()
    assert before == after
    creation = next(r for r in after if r["action"] == "add_entity")
    assert creation["revertible"]
    assert not next(r for r in after if r["action"] == "candidate_promoted")["revertible"]
    undo = client.post(f'/api/system/register/changelog/{creation["seq"]}/revert', headers=h("admin"), json={"reason": "Review reversed"})
    assert undo.status_code == 200, undo.text
    db.expire_all()
    assert register.current_status(db, entity) == "retired"
    db.commit()
    rows = client.get("/api/system/register/changelog", headers=h("admin")).json()
    assert next(r for r in rows if r["seq"] == creation["seq"])["reverted"]


def test_reject_does_not_create_node_and_bad_ids_do_not_crash(client, db):
    candidate(db)
    assert client.post("/api/system/register/candidates/missing", headers=h("admin"), json={"status": "promoted"}).status_code == 404
    response = client.post("/api/system/register/candidates/candidate", headers=h("admin"), json={"status": "rejected"})
    assert response.status_code == 200
    assert db.scalar(select(Node).where(Node.name == "Review Lab")) is None
    assert client.post("/api/system/register/candidates/candidate", headers=h("admin"), json={"status": "promoted"}).status_code == 409


def test_identity_and_channel_promotions_create_the_reviewed_records(client, db):
    register.upsert_node(db, id="person:review", kind="person", name="Review Person", status="watch")
    db.commit()
    candidate(db, "identity", "identity", "Review handle", "person:review")
    candidate(db, "channel", "channel", "Research feed", "person:review")
    bad = client.post("/api/system/register/candidates/identity", headers=h("admin"), json={"status": "promoted"})
    assert bad.status_code == 422
    response = client.post("/api/system/register/candidates/identity", headers=h("admin"), json={"status": "promoted", "platform": "bluesky", "handle": "review.example"})
    assert response.status_code == 200, response.text
    assert db.scalar(select(Identity).where(Identity.node_id == "person:review")).handle == "review.example"
    db.commit()
    response = client.post("/api/system/register/candidates/channel", headers=h("admin"), json={"status": "promoted", "url": "https://example.com/feed", "connector_type": "rss"})
    assert response.status_code == 200, response.text
    channel = db.scalar(select(Channel).where(Channel.node_id == "person:review"))
    assert channel.config == {"feeds": ["https://example.com/feed"]}
    assert db.get(Connection, channel.connection_id).is_enabled
    db.commit()
    candidate(db, "second-channel", "channel", "Second research feed", "person:review")
    response = client.post("/api/system/register/candidates/second-channel", headers=h("admin"), json={"status": "promoted", "url": "https://example.com/second-feed", "connector_type": "rss"})
    assert response.status_code == 200
    db.expire_all()
    assert db.get(Channel, channel.id).config["feeds"] == ["https://example.com/feed", "https://example.com/second-feed"]


def test_disabling_managed_connector_survives_reconciliation(client, db):
    from services.kg.reconcile import reconcile
    register.upsert_node(db, id="lab:managed", kind="lab", name="Managed Lab", status="watch")
    channel = register.add_channel(db, node="lab:managed", type="news", connector_type="rss", config={"feeds": ["https://example.com/feed"]})
    reconcile(db)
    db.commit()
    cid = channel.connection_id
    # Reproduce imported legacy data: a retained connection with a regenerated channel ID.
    connection = db.get(Connection, cid)
    connection.meta = {**connection.meta, "channel_id": "old-imported-channel"}
    channel.connection_id = None
    db.commit()
    assert client.patch(f"/api/admin/connectors/{cid}", headers=h("admin"), json={"active": False}).status_code == 200
    db.expire_all()
    reconcile(db)
    db.commit()
    assert db.get(Channel, channel.id).status == "paused"
    assert db.get(Connection, cid).is_enabled is False
    assert db.get(Connection, cid).meta["channel_id"] == channel.id
    db.commit()
    assert client.patch(f"/api/admin/connectors/{cid}", headers=h("admin"), json={"active": True}).status_code == 200
    db.expire_all()
    reconcile(db)
    db.commit()
    assert db.get(Channel, channel.id).status == "active"
    assert db.get(Connection, cid).is_enabled is True
