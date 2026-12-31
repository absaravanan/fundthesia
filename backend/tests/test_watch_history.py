"""Replay uses the watch state known then, including edits and repeated reopenings."""
from datetime import timedelta

from sqlalchemy import select, update

from db.base import SessionLocal
from db.insight_models import FollowUp, Insight
from db.types import now
from infra.workspace import workspace_scope
from tests import test_workspace_storage as storage

world = storage.world


def test_reopened_watch_keeps_earlier_confirmed_state(world):
    client, a, _ = world
    root = f"/api/workspaces/{a}/intel/watch"
    created = client.post(root, headers=storage.h(), json={"text": "Historical acquisition condition"}).json()
    resolved = client.patch(root + "/" + created["id"], headers=storage.h(), json={"status": "confirmed"})
    assert resolved.status_code == 200
    cutoff = now()
    assert client.patch(root + "/" + created["id"], headers=storage.h(), json={"status": "open"}).status_code == 200
    response = client.get(root, headers=storage.h(), params={"as_of": cutoff.isoformat(), "status": "confirmed"})
    assert response.status_code == 200
    assert [(row["id"], row["status"]) for row in response.json()] == [(created["id"], "confirmed")]


def test_watch_replay_keeps_original_text_due_date_and_rule(world):
    client, a, _ = world
    root = f"/api/workspaces/{a}/intel/watch"
    due = (now() + timedelta(days=2)).date().isoformat()
    created = client.post(root, headers=storage.h(), json={"text": "Original historical condition", "due_at": due}).json()
    cutoff = now()
    changed = client.patch(root + "/" + created["id"], headers=storage.h(), json={
        "text": "Later edited condition", "due_at": None})
    assert changed.status_code == 200
    rows = client.get(root, headers=storage.h(), params={"as_of": cutoff.isoformat(), "status": "all"}).json()
    assert len(rows) == 1
    assert rows[0]["text"] == "Original historical condition"
    assert rows[0]["due_at"].startswith(due)
    assert client.get(root, headers=storage.h("bob"), params={"as_of": cutoff.isoformat(), "status": "all"}).json() == []


def test_shared_watch_edits_do_not_rewrite_overview_or_insight_history(world):
    client, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(Insight(id="watch-history-parent", story_id="watch-history-story", type="research",
                       claim="Shared historical research", status="published", available_at=now()-timedelta(days=1)))
        db.flush()
        db.add(FollowUp(id="shared-history", insight_id="watch-history-parent", kind="catalyst",
                        text="Original shared milestone", due_at=now()+timedelta(days=1)))
        db.commit()
    cutoff = now()
    assert client.patch(f"/api/workspaces/{a}/intel/watch/shared-history", headers=storage.h(),
                        json={"status": "confirmed", "text": "Changed milestone", "due_at": None}).status_code == 200
    params = {"as_of": cutoff.isoformat()}
    rail = client.get(f"/api/workspaces/{a}/intel/rail", headers=storage.h("bob"), params=params)
    assert rail.status_code == 200, rail.text
    assert rail.json()["watching"][0]["text"] == "Original shared milestone"
    assert rail.json()["catalysts"][0]["text"] == "Original shared milestone"
    detail = client.get(f"/api/workspaces/{a}/intel/insights/watch-history-parent", headers=storage.h("bob"), params=params)
    assert detail.status_code == 200, detail.text
    assert [(f["text"], f["status"]) for f in detail.json()["followups"]] == [("Original shared milestone", "open")]


def test_history_tracks_bulk_expiration_and_withholds_unrecorded_legacy_values(world):
    client, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(FollowUp(id="old-unknown-watch", kind="watch", text="Current text must not leak into old replay",
                        owner="alice", created_at=now()-timedelta(days=2)))
        db.commit()
    old = now()-timedelta(days=1)
    root = f"/api/workspaces/{a}/intel/watch"
    response = client.get(root, headers=storage.h(), params={"as_of": old.isoformat(), "with_history": True})
    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "history_unavailable": 1}
    assert client.get(root, headers=storage.h("bob"), params={"as_of": old.isoformat(), "with_history": True}).json() == {
        "items": [], "history_unavailable": 0}
    cutoff = now()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.execute(update(FollowUp).where(FollowUp.id == "old-unknown-watch").values(status="expired", closed_at=now()))
        db.commit()
        state = db.scalar(select(FollowUp).where(FollowUp.id == "old-unknown-watch"))
        assert len(state.history) == 2
    before = client.get(root, headers=storage.h(), params={"as_of": cutoff.isoformat()}).json()
    assert before[0]["status"] == "open"
    assert client.get(root, headers=storage.h()).json() == []


def test_reopened_watch_notifies_on_each_new_resolution_but_not_on_due_date_edits(world):
    from db.platform_models import Notification

    client, a, _ = world
    root = f"/api/workspaces/{a}/intel/watch"
    watch = client.post(root, headers=storage.h(), json={"text": "Repeated watch resolution"}).json()
    path = root + "/" + watch["id"]
    for body in ({"status": "confirmed"}, {"status": "confirmed"}, {"due_at": (now()+timedelta(days=2)).date().isoformat()},
                 {"status": "open"}, {"status": "confirmed"}):
        response = client.patch(path, headers=storage.h(), json=body)
        assert response.status_code == 200, response.text
    with workspace_scope(a, "alice"), SessionLocal() as db:
        notices = list(db.scalars(select(Notification).where(Notification.source_kind == "watch", Notification.source_ref == watch["id"])))
        assert len(notices) == 2
        assert all(n.user_id == "alice" for n in notices)


def test_editing_a_legacy_resolved_watch_does_not_reissue_its_old_alert(world):
    from db.platform_models import Notification
    from infra.notifications import notify

    client, a, _ = world
    root = f"/api/workspaces/{a}/intel/watch"
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(FollowUp(id="legacy-notified-watch", kind="rule", owner="alice", text="Already notified legacy resolution",
                        status="confirmed", closed_at=now()))
        notify("Watch confirmed", "Already notified legacy resolution", kind="alert", user_id="alice",
               source_kind="watch", source_ref="legacy-notified-watch", dedupe_key="watch:legacy-notified-watch:confirmed", db=db)
        db.commit()
    response = client.patch(root + "/legacy-notified-watch", headers=storage.h(), json={"due_at": "2026-12-01"})
    assert response.status_code == 200, response.text
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert len(list(db.scalars(select(Notification).where(Notification.source_ref == "legacy-notified-watch")))) == 1
