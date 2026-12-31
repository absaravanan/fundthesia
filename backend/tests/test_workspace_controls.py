"""Configuration availability is enforced beyond navigation and CLI defaults."""
import pytest
from sqlalchemy import select

from db.base import SessionLocal
from db.kg_models import Node
from db.session_models import WorkspaceMember
from infra.workspace import current_scope, workspace_scope
from services import cli
from services.auth.service import execution_principal
from tests import test_workspace_storage as storage

world = storage.world


def test_archival_preserves_authorized_saved_reads_and_blocks_work_without_sharing_private_chats(world):
    from infra.jobs.execution import bind_execution, capture_execution
    from infra.jobs.policy import PermanentJobError
    from tests.test_publication import create_verified, route
    client, a, b = world
    verified, original = create_verified(world)
    published = client.post(route(a, f'/{verified["id"]}/publish'), headers=storage.h(), json={
        "expected_version": verified["version"], "request_id": "before-archive", "confirm_workspace_publication": True, "share_selected_evidence": True})
    assert published.status_code == 200, published.text
    with workspace_scope(a, "alice"):
        envelope = capture_execution()
    assert client.post(f"/api/workspaces/{a}/status", headers=storage.h(), json={"status": "archived"}).status_code == 200
    config = client.get(f"/api/workspaces/{a}/configuration", headers=storage.h()).json()
    assert config["me"]["read_only"] and not config["permissions"]["manage_settings"] and not config["permissions"]["publish_insights"]
    for user in ("alice", "bob"):
        feed = client.get(f"/api/workspaces/{a}/intel/feed", headers=storage.h(user))
        assert feed.status_code == 200 and feed.json()["insights"][0]["id"] == published.json()["insight_id"]
    private = f'/api/workspaces/{a}/conversations/{original["conversation_id"]}'
    assert client.get(private, headers=storage.h()).status_code == 200
    assert client.get(private, headers=storage.h("bob")).status_code == 404
    assert client.post(f"/api/workspaces/{a}/conversations", headers=storage.h(), json={"title": "Blocked new work"}).status_code == 404
    assert client.patch(private, headers=storage.h(), json={"title": "Blocked edit"}).status_code == 404
    assert client.get(f'/api/workspaces/{b}/intel/insights/{published.json()["insight_id"]}', headers=storage.h()).status_code == 404
    with pytest.raises(PermanentJobError, match="runtime is unavailable"), bind_execution(envelope):
        pytest.fail("archived workspace executed delayed work")


async def test_mcp_selects_an_explicit_authorized_workspace_and_enforces_disabled_capabilities(world):
    import mcp_server
    from services.kg import register
    _, a, b = world
    for wid, label in ((a, "Fund A issuer"), (b, "Fund B issuer")):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            register.upsert_node(db, id="organization:common", kind="organization", name=label, pack="research")
            db.commit()
        principal = mcp_server.principal_for_header("Bearer storage-alice", wid)
        assert principal.workspace_id == wid
        result = await mcp_server.call("kg_entity", {"entity_id": "organization:common"}, principal)
        assert result["ok"] and label in str(result["data"]), result
        assert all(len(identifier) == 67 for identifier in result["evidence_ids"])
        disabled = await mcp_server.call("kg_positions", {}, principal)
        assert not disabled["ok"] and "disabled" in disabled["error"]
    assert mcp_server.principal_for_header("Bearer storage-bob", b) is None
    assert mcp_server.principal_for_header("Bearer storage-alice", "unknown") is None


def test_disabled_workspace_capabilities_reject_canonical_and_legacy_operations(world):
    client, a, _ = world
    endpoint = f"/api/workspaces/{a}"
    config = client.get(endpoint + "/configuration", headers=storage.h()).json()
    settings = config["settings"]
    settings["views"] = [{**view, "enabled": view["capability"] == "feed"} for view in settings["views"]]
    settings["landing_capability"] = "feed"
    saved = client.post(endpoint + "/configuration/drafts", headers=storage.h(), json={"based_on": 1, "settings": settings})
    assert saved.status_code == 201, saved.text
    assert client.post(endpoint + f'/configuration/revisions/{saved.json()["version"]}/activate', headers=storage.h(), json={"expected_version": 1}).status_code == 200
    for path in ("/intel/entities", "/intel/reports", "/intel/book", "/conversations"):
        response = client.get(endpoint + path, headers=storage.h())
        assert response.status_code == 404 and "disabled" in response.text, (path, response.text)
        assert client.get("/api" + path, headers=storage.h(workspace=a)).status_code == 404
    assert client.post(endpoint + "/conversations", headers=storage.h(), json={"title": "Unavailable chat"}).status_code == 404
    assert client.get(endpoint + "/intel/feed", headers=storage.h()).status_code == 200


def test_cli_requires_workspace_and_binds_the_selected_members_authority(world, monkeypatch, capsys):
    _, a, b = world
    captured = []
    def report(args):
        captured.append((current_scope(), execution_principal()))
        return {"workspace": current_scope().workspace_id}
    monkeypatch.setattr(cli, "cmd_showcase", report)
    with pytest.raises(SystemExit):
        cli.main(["showcase"])
    assert captured == []
    assert cli.main(["--workspace", a, "--user", "bob", "showcase"]) == 0
    assert captured[0][0].workspace_id == a and captured[0][1].user_id == "bob"
    assert captured[0][0].authority.role == "admin"
    assert a in capsys.readouterr().out
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.scalar(select(WorkspaceMember).where(WorkspaceMember.workspace_id == a, WorkspaceMember.user_id == "bob")).role = "viewer"
        db.commit()
    with pytest.raises(SystemExit):
        cli.main(["--workspace", a, "--user", "bob", "showcase"])
    assert len(captured) == 1
    # Generic register setup uses only its selected catalog, with no phantom
    # Frontier fund, global import, credentials, ingestion or schedule activation.
    assert cli.main(["--workspace", b, "--user", "alice", "register"]) == 0
    with workspace_scope(b, "alice"), SessionLocal() as db:
        assert list(db.scalars(select(Node))) == []
