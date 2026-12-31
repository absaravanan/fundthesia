"""Directory records share generic routes and explicitly configured research panels."""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from services.workspaces.settings import ResearchPanels, WorkspaceSettings, generic_settings
from tests.test_workspaces import client as workspace_client
from tests.test_workspaces import headers, new_workspace

client = workspace_client


def test_panel_options_validate_metrics_without_domain_defaults():
    assert ResearchPanels().sections == []
    assert ResearchPanels().metrics == []
    body = generic_settings()
    body["entity_types"][0]["research"] = {"metrics": ["customers"], "sections": ["metrics"]}
    assert WorkspaceSettings.model_validate(body).entity_types[0].research.metrics == ["customers"]
    with pytest.raises(ValidationError):
        ResearchPanels(metrics=["headcount", "headcount"])
    with pytest.raises(ValidationError):
        ResearchPanels(sections=["arbitrary_panel"])
    old = deepcopy(body)
    old["views"].append({"capability": "labs", "label": "Labs", "enabled": True})
    with pytest.raises(ValidationError):
        WorkspaceSettings.model_validate(old)


def test_multiple_types_share_directory_and_research_without_implicit_panels(client):
    wid = new_workspace(client, slug="directory-test")
    base = f"/api/workspaces/{wid}"
    settings = generic_settings()
    settings["entity_types"] = [
        {"id": "company", "name": "Company", "plural": "Companies", "node_kind": "organization", "fields": {},
         "research": {"metrics": ["customers"], "sections": ["metrics"]}},
        {"id": "supplier", "name": "Supplier", "plural": "Suppliers", "node_kind": "organization", "fields": {},
         "research": {"sections": ["affiliations"]}},
        {"id": "person", "name": "Person", "plural": "People", "fields": {}},
    ]
    draft = client.post(f"{base}/configuration/drafts", headers=headers(), json={"based_on": 1, "settings": settings})
    assert draft.status_code == 201, draft.text
    version = draft.json()["version"]
    activated = client.post(f"{base}/configuration/revisions/{version}/activate", headers=headers(), json={"expected_version": 1})
    assert activated.status_code == 200, activated.text
    assert client.post(f"{base}/activate-runtime", headers=headers(), json={"expected_version": version}).status_code == 200
    for kind in ("company", "supplier", "person"):
        created = client.post(f"{base}/intel/entities", headers=headers(), json={"id": f"{kind}:acme", "kind": kind,
                              "name": f"Acme {kind}", "status": "watch", "fields": {}, "configuration_revision": version})
        assert created.status_code == 201, created.text
    listing = client.get(f"{base}/intel/entities?kind=company&q=acme&limit=1", headers=headers())
    assert listing.status_code == 200, listing.text
    assert [row["id"] for row in listing.json()["entities"]] == ["company:acme"]
    assert listing.json()["total"] == 1
    page = client.get(f"{base}/intel/entities?limit=1", headers=headers()).json()
    assert page["total"] == 3 and page["next_offset"] == 1
    second = client.get(f"{base}/intel/entities?limit=1&offset=1", headers=headers()).json()
    assert second["entities"][0]["id"] != page["entities"][0]["id"]
    for kind, sections in [("company", ["metrics"]), ("supplier", ["affiliations"]), ("person", [])]:
        detail = client.get(f"{base}/intel/entities/{kind}:acme", headers=headers())
        assert detail.status_code == 200, detail.text
        research = client.get(f"{base}/intel/entities/{kind}:acme/research", headers=headers())
        assert research.status_code == 200, research.text
        assert research.json()["sections"] == sections
        assert research.json()["contracts"] == [] and research.json()["tickers"] == []
        assert research.json()["identities"] == []
    summary = client.get(f"{base}/intel/entities/research/summary?kind=company", headers=headers())
    assert summary.status_code == 200, summary.text
    assert summary.json() == {"sections": ["metrics"], "contracts": [], "talent": []}
    coverage = client.get(f"{base}/system/register/coverage", headers=headers())
    assert coverage.status_code == 200, coverage.text
    assert {row["entity"] for row in coverage.json()["entities"]} == {"company:acme", "supplier:acme", "person:acme"}
    from db.base import SessionLocal
    from db.kg_models import Candidate
    from infra.workspace import workspace_scope
    with workspace_scope(wid, "alice"), SessionLocal() as db:
        db.add(Candidate(id="generic-candidate", kind="supplier", key="beta", name="Beta", sources=[], evidence=[]))
        db.commit()
    promoted = client.post(f"{base}/system/register/candidates/generic-candidate", headers=headers(), json={"status": "promoted"})
    assert promoted.status_code == 200, promoted.text
    record = client.get(f"{base}/intel/entities/{promoted.json()['entity']}", headers=headers()).json()["entity"]
    assert record["kind"] == "supplier" and record["node_kind"] == "organization"
    for route in ("labs", "labs/company:acme", "people/person:acme"):
        assert client.get(f"{base}/intel/{route}", headers=headers()).status_code == 404
    assert client.get(f"{base}/intel/entities/company:missing/research", headers=headers()).status_code == 404


def test_directory_metrics_use_configured_names_and_cutoff(db):
    from datetime import datetime, timedelta, timezone
    from api.intel.entity_research import _kpis
    from db.data_models import Feature
    at = datetime.now(timezone.utc)
    for key, metric, timestamp in [("custom", "customers", at), ("legacy", "arr_usd_bn", at),
                                    ("future", "customers", at + timedelta(days=1))]:
        db.add(Feature(id=key, entity="organization:acme", name=metric, value=12, as_of=timestamp, available_at=timestamp))
    db.flush()
    options = {"metrics": ["customers"], "sections": ["metrics"]}
    result = _kpis(db, "organization:acme", at, options)
    assert list(result) == ["customers"]
    assert len(result["customers"]) == 1
    options["sections"] = []
    assert _kpis(db, "organization:acme", at, options) == {}
