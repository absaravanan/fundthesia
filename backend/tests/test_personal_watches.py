"""A personal watch is not a shared workspace follow-up, even for administrators."""
import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import aliased

from db.base import SessionLocal
from db.insight_models import FollowUp
from db.workspace import WorkspaceScopeError
from infra.workspace import workspace_scope
from tests import test_workspace_storage as storage
from tests.test_workspace_storage import h

world = storage.world


def test_personal_watch_is_hidden_from_other_members_and_cannot_be_changed_by_id(world):
    client, a, _ = world
    root = f"/api/workspaces/{a}/intel/watch"
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(FollowUp(id="shared-followup", kind="catalyst", text="Shared pipeline milestone"))
        db.commit()
    r = client.post(root, headers=h(), json={"text": "Synthetic personal acquisition condition"})
    assert r.status_code == 200, r.text
    private_id = r.json()["id"]
    focused = {"watch_id": private_id, "status": "all"}
    assert [r["id"] for r in client.get(root, headers=h(), params=focused).json()] == [private_id]
    assert client.get(root, headers=h("bob"), params=focused).json() == []
    assert {r["id"] for r in client.get(root, headers=h()).json()} == {private_id, "shared-followup"}
    assert {r["id"] for r in client.get(root, headers=h("bob")).json()} == {"shared-followup"}
    assert client.patch(root + "/" + private_id, headers=h("bob"), json={"status": "expired"}).status_code == 404
    assert client.patch(root + "/" + private_id, headers=h(), json={"status": "expired"}).status_code == 200
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(FollowUp, private_id) is None
        alias = aliased(FollowUp)
        assert db.scalar(select(alias).where(alias.id == private_id)) is None
        db.execute(update(FollowUp).where(FollowUp.id == private_id).values(text="Other user's edit"))
        db.commit()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        watch = db.get(FollowUp, private_id)
        assert watch.text == "Synthetic personal acquisition condition"
        watch.owner = None
        with pytest.raises(WorkspaceScopeError, match="ownership cannot change"):
            db.commit()


def test_service_matches_private_rules_per_owner_without_cross_workspace_leaks(world):
    from datetime import timedelta

    from db.insight_models import Insight
    from db.platform_models import Notification
    from db.types import now
    from services.auth.service import workspace_service
    from services.insights.followups import maintain_personal_watches

    client, a, b = world
    at = now()
    for wid, owner, ident in ((a, "alice", "alice-rule"), (a, "bob", "bob-rule"), (b, "alice", "foreign-rule")):
        with workspace_scope(wid, owner), SessionLocal() as db:
            db.add(FollowUp(id=ident, kind="rule", text=ident, owner=owner,
                            rule={"keywords": ["synthetic-acquisition"]}, created_at=at-timedelta(hours=2)))
            db.commit()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(Insight(id="watch-match", story_id="watch-story", type="research", claim="synthetic-acquisition verified",
                       status="published", available_at=at-timedelta(hours=1)))
        db.commit()
        with pytest.raises(PermissionError):
            maintain_personal_watches(at)
    with workspace_service(a):
        assert maintain_personal_watches(at) == {"resolved": 2, "expired": 0}
        assert maintain_personal_watches(at) == {"resolved": 0, "expired": 0}
    for owner, ident in (("alice", "alice-rule"), ("bob", "bob-rule")):
        with workspace_scope(a, owner), SessionLocal() as db:
            rule = db.get(FollowUp, ident)
            assert rule.status == "confirmed" and rule.matched_insight_id == "watch-match"
            notices = list(db.scalars(select(Notification).where(Notification.source_kind == "watch")))
            assert len(notices) == 1 and notices[0].user_id == owner and notices[0].body == ident
            assert notices[0].data["links"][0]["url"] == f"/intel/watch?status=all&watch_id={ident}"
        rows = client.get(f"/api/workspaces/{a}/intel/watch?status=confirmed", headers=h(owner)).json()
        assert [r["id"] for r in rows] == [ident]
    with workspace_scope(b, "alice"), SessionLocal() as db:
        assert db.get(FollowUp, "foreign-rule").status == "open"


def test_service_watch_deadlines_and_removed_members(world):
    from datetime import timedelta

    from sqlalchemy import delete

    from db.insight_models import Insight
    from db.session_models import WorkspaceMember
    from db.types import now
    from services.auth.service import workspace_service
    from services.insights.followups import maintain_personal_watches

    _, a, _ = world
    at = now()
    for owner, ident in (("alice", "overdue-rule"), ("bob", "removed-rule")):
        with workspace_scope(a, owner), SessionLocal() as db:
            db.add(FollowUp(id=ident, kind="rule", text=ident, owner=owner,
                            due_at=at-timedelta(hours=1), created_at=at-timedelta(hours=3),
                            rule={"keywords": ["deadline-keyword"]}))
            db.commit()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.execute(delete(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob"))
        db.add(Insight(id="too-late-match", story_id="late-story", type="research", claim="deadline-keyword verified",
                       status="published", available_at=at-timedelta(minutes=30)))
        db.add(Insight(id="unpublished-match", story_id="draft-story", type="research", claim="deadline-keyword draft",
                       status="draft", available_at=at-timedelta(hours=2)))
        db.commit()
    with workspace_service(a):
        assert maintain_personal_watches(at) == {"resolved": 0, "expired": 1}
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert db.get(FollowUp, "overdue-rule").status == "expired"
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(FollowUp, "removed-rule").status == "open"


def test_watch_reopen_clears_old_match_and_invalid_dates_are_actionable(world):
    from datetime import timedelta

    from db.insight_models import Insight
    from db.types import now
    from services.auth.service import workspace_service
    from services.insights.followups import maintain_personal_watches
    client, a, _ = world
    root = f"/api/workspaces/{a}/intel/watch"
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(Insight(id="old-watch-match", story_id="old-watch-story", type="research", claim="Old match",
                       status="published", available_at=now()))
        db.flush()
        db.add(FollowUp(id="reopen-watch", kind="rule", text="Watch to reopen", owner="alice", status="confirmed",
                        rule={"keywords": ["match"]}, created_at=now()-timedelta(hours=1),
                        matched_insight_id="old-watch-match", closed_at=now()))
        db.commit()
    reopened = client.patch(root + "/reopen-watch", headers=h(), json={"status": "open"})
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["status"] == "open" and reopened.json()["matched"] is None
    assert reopened.json()["closed_at"] is None
    with workspace_service(a):
        assert maintain_personal_watches(now()) == {"resolved": 0, "expired": 0}
    with workspace_scope(a, "alice"), SessionLocal() as db:
        assert db.get(FollowUp, "reopen-watch").status == "open"
        db.add(Insight(id="new-watch-match", story_id="new-watch-story", type="research", claim="New match",
                       status="published", available_at=now()+timedelta(seconds=1)))
        db.commit()
    with workspace_service(a):
        assert maintain_personal_watches(now()+timedelta(seconds=2)) == {"resolved": 1, "expired": 0}
    for due in ("2026-02-30", "10000-01-01", {"invalid": "date"}):
        response = client.patch(root + "/reopen-watch", headers=h(), json={"due_at": due})
        assert response.status_code == 422 and "due_at" in response.json()["detail"]
        response = client.post(root, headers=h(), json={"text": "Invalid date rule", "due_at": due})
        assert response.status_code == 422
