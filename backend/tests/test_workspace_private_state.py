"""Private background state and artifact ownership through API, ORM and files."""
import pytest
from sqlalchemy import select

from db.background_models import BackgroundTask, TaskNotification, ThreadMessage
from db.base import SessionLocal
from db.types import now
from infra.workspace import workspace_scope
from services.background import notifier
from services.background import runner as tasks
from services.files.safe_paths import read_text, write_text
from tests import test_workspace_storage as storage
from tests.test_workspace_storage import h

world = storage.world


def test_background_outputs_and_thread_inboxes_are_private_even_from_workspace_admins(world, tmp_path, monkeypatch):
    client, a, b = world
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    for wid, text in ((a, "Fund A private research"), (b, "Fund B private research")):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            task = BackgroundTask(id="same-task", kind="tool", target="research", user_id="alice", spawned_by="user:alice",
                                  thread_id="same-thread", status="succeeded", summary=text, created_at=now())
            db.add(task)
            db.commit()
            write_text(tmp_path, tasks.task_dir("same-task") / "summary.json", text)
            notifier.enqueue(db, task)
            db.commit()
            notifier.drain(db, "same-thread")
            db.commit()
            assert len(list(db.scalars(select(ThreadMessage)))) == 1
            assert tasks.output("same-task")["output"] == text
    for wid in (a, b):
        # Alice gets the current workspace's independent result under the same ID.
        response = client.get(f"/api/workspaces/{wid}/system/tasks/same-task", headers=h())
        assert response.status_code == 200, response.text
        assert response.json()["output"] == ("Fund A private research" if wid == a else "Fund B private research")
    assert client.get(f"/api/workspaces/{a}/system/tasks/same-task", headers=h("bob")).status_code == 404
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert db.get(BackgroundTask, "same-task") is None
        assert list(db.scalars(select(TaskNotification))) == []
        assert list(db.scalars(select(ThreadMessage))) == []
        with pytest.raises(tasks.BackgroundError):
            tasks.output("same-task")


def test_task_artifact_reads_and_writes_reject_leaf_and_directory_symlinks(tmp_path):
    root = tmp_path / "data"
    task = root / "tasks" / "mine"
    task.mkdir(parents=True)
    outside = tmp_path / "secret.txt"
    outside.write_text("Other workspace secret")
    (task / "summary.json").symlink_to(outside)
    with pytest.raises(OSError):
        read_text(root, task / "summary.json")
    with pytest.raises(OSError):
        write_text(root, task / "summary.json", "overwrite")
    assert outside.read_text() == "Other workspace secret"
    external_directory = tmp_path / "external"
    external_directory.mkdir()
    (external_directory / "file.txt").write_text("Other private attachment")
    (task / "linked-directory").symlink_to(external_directory, target_is_directory=True)
    with pytest.raises(OSError):
        read_text(root, task / "linked-directory" / "file.txt")
    write_text(root, task / "normal.json", "Own research")
    assert read_text(root, task / "normal.json") == "Own research"
