"""Inbox HTTP contracts and concurrent per-person receipt changes."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier

from sqlalchemy import select

from db.base import SessionLocal
from db.platform_models import Notification, NotificationReceipt
from infra import notifications
from infra.workspace import workspace_scope
from tests import test_workspace_storage as storage
from tests.test_workspace_storage import h

world = storage.world


def test_broadcast_visibility_uses_workspace_role_and_keeps_receipts_personal(world):
    client, a, b = world
    assert client.put(f"/api/workspaces/{a}/members/bob", headers=h(), json={"user_id": "bob", "role": "viewer"}).status_code == 200
    ids = {}
    with workspace_scope(a), SessionLocal() as db:
        for key, audience in [("everyone", "all"), ("admins", "admins"), ("general", "general"), ("ungranted", "private-lens")]:
            ids[key] = notifications.notify(key, audience=audience, db=db)
        ids["legacy"] = "legacy-null-audience"
        db.add(Notification(notification_id=ids["legacy"], title="Legacy broadcast", audience=None))
        ids["alice"] = notifications.notify("Only Alice", user_id="alice", db=db)
        db.commit()
    with workspace_scope(b), SessionLocal() as db:
        notifications.notify("Different workspace", db=db)
        db.commit()
    root = f"/api/workspaces/{a}/notifications"
    alice = client.get(root, headers=h()).json()
    bob = client.get(root, headers=h("bob")).json()
    assert {r["notification_id"] for r in alice["items"]} == {ids[k] for k in ["everyone", "admins", "general", "legacy", "alice"]}
    assert {r["notification_id"] for r in bob["items"]} == {ids[k] for k in ["everyone", "general", "legacy"]}
    assert alice["unread"] == 5 and bob["unread"] == 3
    assert client.patch(root + "/" + ids["admins"], headers=h("bob"), json={"read": True}).status_code == 404
    assert client.patch(root + "/" + ids["alice"], headers=h("bob"), json={"read": True}).status_code == 404
    assert client.patch(root + "/" + ids["everyone"], headers=h(), json={"read": True}).status_code == 200
    assert client.get(root, headers=h()).json()["unread"] == 4
    assert client.get(root, headers=h("bob")).json()["unread"] == 3
    assert client.patch(root + "/" + ids["everyone"], headers=h(), json={"archived": True}).status_code == 200
    archived = client.get(root + "?status=archived", headers=h()).json()
    assert [r["notification_id"] for r in archived["items"]] == [ids["everyone"]]
    assert client.patch(root + "/" + ids["everyone"], headers=h(), json={"archived": False, "read": False}).status_code == 200
    assert client.get(root, headers=h()).json()["unread"] == 5


def test_receipt_updates_from_two_tabs_preserve_independent_changes(world):
    _, a, _ = world
    with workspace_scope(a), SessionLocal() as db:
        nid = notifications.notify("Concurrent receipt", db=db)
        db.commit()
    barrier = Barrier(2)

    def change(body):
        with workspace_scope(a, "alice"), SessionLocal() as db:
            barrier.wait(timeout=10)
            notifications.update_receipt(db, nid, user_id="alice", **body)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(change, [{"read": True}, {"pinned": True}]))
    with workspace_scope(a, "alice"), SessionLocal() as db:
        receipt = db.get(NotificationReceipt, (nid, "alice"))
        assert receipt.read_at is not None and receipt.pinned and receipt.archived_at is None
        assert len(list(db.scalars(select(NotificationReceipt)))) == 1
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(NotificationReceipt, (nid, "alice")) is None


def test_equal_timestamp_notifications_have_stable_page_boundaries(world):
    client, a, _ = world
    with workspace_scope(a), SessionLocal() as db:
        for i in range(51):
            db.add(Notification(notification_id=f"same-time-{i:02}", title=f"Same time {i}", audience="all",
                                created_at=datetime(2026, 11, 1, tzinfo=timezone.utc)))
        db.commit()
    root = f"/api/workspaces/{a}/notifications"
    first = client.get(root, headers=h()).json()
    second = client.get(root + "?offset=50", headers=h()).json()
    assert first["total"] == second["total"] == 51
    assert [r["notification_id"] for r in first["items"]] == [f"same-time-{i:02}" for i in range(50, 0, -1)]
    assert [r["notification_id"] for r in second["items"]] == ["same-time-00"]
