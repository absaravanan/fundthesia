"""Stable product names and generic directories preserve data and ownership boundaries."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from services.workspaces.settings import CAPABILITIES, ResearchPanels, WorkspaceSettings, frontier_settings, generic_settings
from services.workspaces.runtime import settings_body
from tests.test_workspace_storage import world, h  # noqa: F401


@pytest.mark.parametrize("label", ["Labs", "AI labs", "Companies", "Stocks", "Custom research"])
def test_section_names_are_identical_for_every_workspace(label):
    settings = generic_settings()
    for view in settings["views"]:
        view["label"] = label
    canonical = WorkspaceSettings.model_validate(settings)
    assert all(view.label == CAPABILITIES[view.capability]["label"] for view in canonical.views)


def test_directory_defaults_have_no_ai_panels_and_frontier_opts_in_explicitly():
    assert ResearchPanels().metrics == []
    assert ResearchPanels().sections == []
    frontier = frontier_settings()
    directory = next(view for view in frontier["views"] if view["capability"] == "entities")
    assert directory["label"] == "Directory"
    lab = next(entity for entity in frontier["entity_types"] if entity["id"] == "lab")
    assert "contracts" in lab["research"]["sections"]


def test_reading_old_settings_does_not_rewrite_saved_revision_or_infer_ai_panels():
    body = generic_settings()
    body["entity_types"] = [{"id": "stock", "name": "Stock", "plural": "Stocks", "fields": {}}]
    body["views"].append({"capability": "labs", "label": "Stocks", "enabled": True})
    for view in body["views"]:
        view.setdefault("directory", None)
    original = deepcopy(body)
    resolved = settings_body(SimpleNamespace(created_by="alice"), SimpleNamespace(body=body))
    directory = next(view for view in resolved["views"] if view["capability"] == "entities")
    assert directory["label"] == "Directory"
    assert resolved["entity_types"][0]["research"] == {"metrics": [], "sections": []}
    assert body == original


def test_personal_preferences_are_owner_and_workspace_scoped(world):
    client, a, b = world
    endpoint = f"/api/workspaces/{a}/intel/preferences"
    response = client.put(endpoint, headers=h(), json={"language": "de", "research_preferences": "Private credit research"})
    assert response.status_code == 200, response.text
    assert client.get(endpoint, headers=h()).json()["language"] == "de"
    assert client.get(endpoint, headers=h("bob")).json() == {}
    assert client.get(f"/api/workspaces/{b}/intel/preferences", headers=h()).json() == {}
    assert client.put(endpoint, headers=h(), json={"user_id": "bob"}).status_code == 422
    assert client.put(endpoint, headers=h(), json={"research_preferences": "x" * 10001}).status_code == 422


def test_trends_use_configured_subject_types_and_respect_workspace_scope(world):
    from datetime import datetime, timedelta, timezone
    from db.base import SessionLocal
    from db.insight_models import Insight
    from infra.workspace import workspace_scope
    from services.insights.products.trends import grid
    _, a, b = world
    at = datetime.now(timezone.utc)
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(Insight(id="generic-finding", story_id="generic-story", pack="research", type="research", status="verified", tier="medium",
                       claim="Two organizations announced a collaboration", entities=["organization:acme", "organization:beta"],
                       available_at=at - timedelta(hours=1), features={"novelty": 1}))
        db.commit()
        assert set(grid(db, at)["entities"]["research"]) == {"organization:acme", "organization:beta"}
    with workspace_scope(b, "alice"), SessionLocal() as db:
        assert grid(db, at)["members"] == {}


def test_directory_includes_generic_records_without_enabling_other_capabilities():
    from fastapi import HTTPException
    from services.workspaces.capabilities import require_path
    settings = {"views": [{"capability": "entities", "enabled": True}]}
    require_path(settings, "/api/workspaces/example/intel/entities")
    with pytest.raises(HTTPException):
        require_path(settings, "/api/workspaces/example/intel/book")
    with pytest.raises(HTTPException):
        require_path({"views": []}, "/api/workspaces/example/intel/entities")
