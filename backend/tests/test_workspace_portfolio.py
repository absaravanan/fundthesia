"""Fund selection is workspace configuration, including graph tools and reports."""
from db.base import SessionLocal
from db.insight_models import Product
from infra.workspace import workspace_scope
from services.kg import register
from services.kg.queries import positions
from tests import test_workspace_storage as storage

world = storage.world


def configure(client, wid, fund):
    base = f"/api/workspaces/{wid}/configuration"
    current = client.get(base, headers=storage.h()).json()
    body = current["settings"]
    body["runtime"]["portfolio_fund"] = fund
    if not any(view["capability"] == "portfolio" for view in body["views"]):
        body["views"].append({"capability": "portfolio", "label": "Fund holdings", "enabled": True})
    proposed = client.post(base + "/drafts", headers=storage.h(), json={"based_on": current["revision"], "settings": body})
    assert proposed.status_code == 201, proposed.text
    activated = client.post(base + f'/revisions/{proposed.json()["version"]}/activate', headers=storage.h(), json={"expected_version": current["revision"]})
    assert activated.status_code == 200, activated.text


async def test_default_fund_and_review_provenance_are_independent_of_frontier_and_other_workspaces(world):
    import mcp_server
    client, a, b = world
    for wid, label, ticker in ((a, "Credit fund", "AAA"), (b, "Growth fund", "BBB")):
        with workspace_scope(wid, "alice"), SessionLocal() as db:
            assert positions(db) == []
            register.upsert_node(db, id="fund:own", kind="fund", name=label, pack="research")
            register.upsert_node(db, id="fund:other", kind="fund", name="Second local fund", pack="research")
            register.upsert_node(db, id=f"instrument:{ticker}", kind="instrument", name=ticker, attrs={"ticker": ticker}, pack="research")
            register.add_edge(db, src="fund:own", dst=f"instrument:{ticker}", kind="holds", attrs={"weight": .1})
            db.commit()
        configure(client, wid, "fund:own")
        response = client.get(f"/api/workspaces/{wid}/intel/book", headers=storage.h())
        assert response.status_code == 200, response.text
        assert response.json()["fund"]["name"] == label and response.json()["positions"][0]["ticker"] == ticker
        p = mcp_server.principal_for_header("Bearer storage-alice", wid)
        result = await mcp_server.call("kg_positions", {}, p)
        assert result["ok"] and result["data"][0]["ticker"] == ticker
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(Product(id="specific-fund-review", kind="book_review", key="book", title="Credit fund review", body="Saved review",
                       sections={"fund_id": "fund:own"}, status="published"))
        db.commit()
    configure(client, a, "fund:other")
    switched = client.get(f"/api/workspaces/{a}/intel/book", headers=storage.h()).json()
    assert switched["fund"]["id"] == "fund:other" and switched["review"] is None and switched["positions"] == []
    original = client.get(f"/api/workspaces/{a}/intel/book?fund=fund:own", headers=storage.h()).json()
    assert original["review"]["id"] == "specific-fund-review" and original["positions"][0]["ticker"] == "AAA"


def test_optional_technical_profiles_are_workspace_catalog_data_not_frontier_defaults(world):
    from services.config import store
    from services.insights.products._common import stack_profile, theme_map
    _, a, b = world
    with workspace_scope(a, "alice"):
        assert stack_profile() == {"models": []} and theme_map() == {}
        with SessionLocal() as db:
            store.propose(db, pack="research", kind="rules", key="stack_profile", status="active",
                body={"id": "stack_profile", "table": {"models": [{"id": "credit/model", "lab": "organization:cedar"}]}})
            store.propose(db, pack="research", kind="rules", key="theme_map", status="active",
                body={"id": "theme_map", "table": {"credit": [{"ticker": "AAA", "direction": "long"}]}})
            db.commit()
        assert stack_profile()["models"][0]["id"] == "credit/model"
        assert theme_map()["credit"][0]["ticker"] == "AAA"
    with workspace_scope(b, "alice"):
        assert stack_profile() == {"models": []} and theme_map() == {}
