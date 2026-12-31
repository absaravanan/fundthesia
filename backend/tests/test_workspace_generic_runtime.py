"""A distinct credit workspace uses shared configuration and generic app paths."""
import asyncio
import json

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select

from db.base import SessionLocal
from db.config_models import ConfigObject
from db.types import sha256
from db.workspace_models import Workspace
from infra.workspace import workspace_scope
from services.agents_v2 import runner, spec
from services.config import store
from services.evidence import store as evidence
from services.kg import register
from services.llm.providers import ProviderResponse
from services.workspaces import catalog
from services.workspaces.runtime import resolve
from tests import test_workspace_storage as storage
from tests.helpers import seed_profiles
from tests.test_workspace_storage import h, make_source

world = storage.world


def test_generic_catalog_is_shared_idempotent_and_does_not_clone_frontier(world):
    _, a, b = world
    recorded = {}
    for wid in (a, b):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            assert resolve(db).default_pack == "research"
            rows = list(db.scalars(select(ConfigObject)))
            assert {(r.kind, r.key) for r in rows} == {("pack", "research"), ("agent", "research_assistant"),
                                                      ("insight_type", "research"), ("rules", "monitor"), ("preset", "monitor")}
            recorded[wid] = {r.id for r in rows}
            catalog.bootstrap(db, author="user:alice")
            db.commit()
            assert {r.id for r in db.scalars(select(ConfigObject))} == recorded[wid]
    assert recorded[a].isdisjoint(recorded[b])
    with workspace_scope(a, "bob"), SessionLocal() as db:
        assert {r.id for r in db.scalars(select(ConfigObject))} == recorded[a]
        assert [s.id for s in spec.roster()] == ["research_assistant"]


def test_catalog_failure_rolls_back_workspace_membership_and_configuration(world, monkeypatch):
    client, _, _ = world

    def fail(db, **kwargs):
        raise RuntimeError("catalog initialization failed")

    monkeypatch.setattr(catalog, "bootstrap", fail)
    with pytest.raises(RuntimeError, match="catalog initialization"):
        client.post("/api/workspaces", headers=h(), json={"name": "Failed setup", "slug": "failed-setup", "request_id": "failed-setup"})
    with SessionLocal() as db:
        assert db.scalar(select(Workspace.id).where(Workspace.slug == "failed-setup")) is None


async def test_credit_workspace_chat_and_selected_publication_use_configured_runtime(world, fake_llm, monkeypatch):
    client, a, b = world
    root = f"/api/workspaces/{a}"
    with workspace_scope(a, "alice"), SessionLocal() as db:
        seed_profiles(db)
        store.propose(db, pack="research", kind="agent", key="credit_researcher", status="active", body={
            "front": {"id": "credit_researcher", "trust_tier": "analyst", "model_role": "orchestrator", "tools": ["list_tools"], "max_tool_rounds": 3, "budget_usd": .5},
            "text": "Research credit risks and repayment evidence for the configured committee. Cite source evidence and state uncertainty."})
        store.propose(db, pack="research", kind="insight_type", key="credit_risk", status="active", body={
            "front": {"id": "credit_risk", "version": 1, "schema": {"type": "object", "properties": {"claim": {"type": "string"}}}}, "text": "A verified credit risk or repayment development."})
        register.upsert_node(db, id="issuer:cedar", kind="issuer", name="Cedar Holdings", pack="research")
        source = make_source(db, "credit")
        source.title, source.kind, source.entities = "Senior facility repayment filing", "filing", ["issuer:cedar"]
        source.text = "Cedar Holdings repaid its senior credit facility in full."
        source.content_hash = sha256(source.text)
        db.flush()
        quote = evidence.put(db, kind="quote", value=source.text, source_item_id=source.item_id, producer="tool:credit_research")
        claim, ev_id = source.text, quote.id
        db.commit()
    config = client.get(root + "/configuration", headers=h()).json()
    settings = config["settings"]
    settings["runtime"]["default_agent"] = "credit_researcher"
    settings["audiences"] = [{"id": "credit", "name": "Credit committee", "description": "Underwriting and repayment risk"}]
    settings["default_audience"] = "credit"
    settings["entity_types"] = [{"id": "issuer", "name": "Issuer", "plural": "Issuers", "fields": {}}]
    proposal = client.post(root + "/configuration/drafts", headers=h(), json={"based_on": config["revision"], "settings": settings})
    assert proposal.status_code == 201, proposal.text
    activation = client.post(root + f"/configuration/revisions/{proposal.json()['version']}/activate", headers=h(), json={"expected_version": config["revision"]})
    assert activation.status_code == 200, activation.text
    monkeypatch.setattr(runner, "_CHECKPOINTER", InMemorySaver())
    fake_llm.script = lambda req: ProviderResponse(content="Insufficient source evidence to make a factual claim.", finish_reason="stop")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://testserver") as http:
        response = await http.post(root + "/conversations", headers=h(), json={"title": "Private portfolio plans"})
        assert response.status_code == 201, response.text
        cid = response.json()["id"]
        sent = await http.post(root + f"/conversations/{cid}/messages", headers=h(), json={"request_id": "credit-question", "message": "Review the repayment evidence for the committee."})
        assert sent.status_code == 202, sent.text
        for _ in range(100):
            chat = (await http.get(root + f"/conversations/{cid}", headers=h())).json()
            if chat["active_turn"] is None:
                break
            await asyncio.sleep(.05)
        assert chat["active_turn"] is None
        assert any(m["role"] == "assistant" for m in chat["messages"]), chat
    assert fake_llm.calls
    messages = json.dumps(fake_llm.calls[0].messages).lower()
    assert "credit committee" in messages and "repayment" in messages
    assert client.get(root + f"/conversations/{cid}", headers=h("bob")).status_code == 404
    with workspace_scope(a, "alice"), SessionLocal() as db:
        from db.chat_models import Conversation
        assert db.get(Conversation, cid).agent_id == "research/credit_researcher"
    draft = client.post(root + "/intel/drafts", headers=h(), json={"claim": claim, "insight_type": "credit_risk", "entities": ["issuer:cedar"], "evidence_ids": [ev_id], "conversation_id": cid})
    assert draft.status_code == 201, draft.text
    did = draft.json()["id"]
    proof = client.post(root + f"/intel/drafts/{did}/verify", headers=h(), json={"expected_version": draft.json()["version"]})
    assert proof.status_code == 200 and proof.json()["verification"]["ok"], proof.text
    published = client.post(root + f"/intel/drafts/{did}/publish", headers=h(), json={"expected_version": proof.json()["version"], "request_id": "credit-publication", "confirm_workspace_publication": True, "share_selected_evidence": True})
    assert published.status_code == 200, published.text
    iid = published.json()["insight_id"]
    shared = client.get(root + f"/intel/insights/{iid}", headers=h("bob"))
    assert shared.status_code == 200 and shared.json()["insight"]["type"] == "credit_risk"
    assert "Private portfolio plans" not in shared.text and cid not in shared.text
    assert client.get(f"/api/workspaces/{b}/intel/insights/{iid}", headers=h()).status_code == 404


def test_runtime_references_and_custom_entity_kinds_are_workspace_configuration(world):
    client, a, b = world
    root = f"/api/workspaces/{a}"
    config = client.get(root + "/configuration", headers=h()).json()
    settings = config["settings"]
    settings["runtime"]["default_agent"] = "missing_assistant"
    rejected = client.post(root + "/configuration/drafts", headers=h(), json={"based_on": config["revision"], "settings": settings})
    assert rejected.status_code == 422 and "unavailable agent" in rejected.text
    assert client.get(root + "/configuration", headers=h()).json()["revision"] == config["revision"]
    settings["runtime"]["default_agent"] = "research_assistant"
    settings["entity_types"].append({"id": "credit_facility", "name": "Credit facility", "plural": "Credit facilities", "fields": {"outstanding_usd": {"type": "number"}}})
    proposal = client.post(root + "/configuration/drafts", headers=h(), json={"based_on": config["revision"], "settings": settings})
    assert proposal.status_code == 201, proposal.text
    assert client.post(root + f"/configuration/revisions/{proposal.json()['version']}/activate", headers=h(), json={"expected_version": config["revision"]}).status_code == 200
    with workspace_scope(a, "alice"), SessionLocal() as db:
        node = register.upsert_node(db, id="facility:cedar", kind="credit_facility", name="Cedar senior facility", pack="research", status="watch", attrs={"outstanding_usd": 0})
        db.commit()
        assert node.kind == "credit_facility"
    with workspace_scope(b, "alice"), SessionLocal() as db:
        with pytest.raises(register.RegisterError, match="not configured"):
            register.upsert_node(db, id="facility:cedar", kind="credit_facility", name="Must not inherit another workspace's types")
