from datetime import datetime, timezone

import httpx

from infra.connectors.base import MemorySnapshots
from infra.connectors.sources.page_diff import PageDiffConnector, resolve_path
from infra.connectors.testing import collect, make_connector, mock_transport

PRICING = "https://lab.example/pricing"
MODELS = "https://router.example/api/v1/models"
NOW = datetime(2026, 11, 12, 6, tzinfo=timezone.utc)


def pricing_html(price: str) -> str:
    return (
        "<html><body><nav>Home</nav><main><h1>Pricing</h1>"
        "<p>Our plans are designed for individuals and teams of every size across the world.</p>"
        f"<p>Pro plan costs {price} per month and includes higher usage limits.</p>"
        "<p>Team plan costs $30 per seat per month with central billing.</p></main></body></html>"
    )


def models(entries: list[dict]) -> dict:
    return {"data": entries}


async def test_text_mode_baseline_then_change():
    snaps = MemorySnapshots()
    conn = make_connector(
        PageDiffConnector,
        {"urls": [PRICING]},
        transport=mock_transport({PRICING: httpx.Response(200, text=pricing_html("$20"), headers={"ETag": '"a"'})}),
        snapshots=snaps,
        now=NOW,
    )
    batches, items, cursor = await collect(conn, "changes")
    assert items == []  # silent baseline
    assert len(batches) == 1 and batches[0].snapshots[0].key == PRICING
    assert cursor["pages"][PRICING]["etag"] == '"a"'

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("if-none-match") == '"a"'
        return httpx.Response(200, text=pricing_html("$25"), headers={"ETag": '"b"'})

    conn2 = make_connector(PageDiffConnector, {"urls": [PRICING]}, transport=mock_transport(handler), snapshots=snaps, now=NOW)
    _, items2, cursor2 = await collect(conn2, "changes", cursor=cursor)
    assert len(items2) == 1
    item = items2[0]
    assert item.kind == "page_change"
    assert "-Pro plan costs $20" in item.text and "+Pro plan costs $25" in item.text
    assert item.meta["added_lines"] == 1 and item.meta["removed_lines"] == 1
    assert item.url == PRICING and item.published_at == NOW
    assert cursor2["pages"][PRICING]["etag"] == '"b"'


async def test_text_mode_not_modified_and_unchanged_emit_nothing():
    snaps = MemorySnapshots()
    conn = make_connector(PageDiffConnector, {"urls": [PRICING]}, transport=mock_transport({PRICING: pricing_html("$20")}), snapshots=snaps)
    await collect(conn, "changes")
    conn2 = make_connector(PageDiffConnector, {"urls": [PRICING]}, transport=mock_transport({PRICING: pricing_html("$20")}), snapshots=snaps)
    _, items, _ = await collect(conn2, "changes")
    assert items == []
    conn3 = make_connector(PageDiffConnector, {"urls": [PRICING]}, transport=mock_transport({PRICING: httpx.Response(304)}), snapshots=snaps)
    batches, items, _ = await collect(conn3, "changes", cursor={"pages": {PRICING: {"etag": '"a"'}}})
    assert batches == [] and items == []


async def test_json_mode_added_removed_changed():
    config = {
        "pages": [
            {"url": MODELS, "mode": "json", "json_items_path": "data", "json_id_field": "id", "label": "Router models"}
        ]
    }
    v1 = [
        {"id": "lab/a", "name": "Model A", "pricing": {"prompt": "0.001"}, "context_length": 100000},
        {"id": "lab/b", "name": "Model B", "pricing": {"prompt": "0.002"}, "context_length": 200000},
    ]
    v2 = [
        {"id": "lab/a", "name": "Model A", "pricing": {"prompt": "0.0005"}, "context_length": 100000},
        {"id": "lab/c", "name": "Model C", "pricing": {"prompt": "0.003"}, "description": "Newest"},
    ]
    snaps = MemorySnapshots()
    conn = make_connector(PageDiffConnector, config, transport=mock_transport({MODELS: models(v1)}), snapshots=snaps, now=NOW)
    _, items, cursor = await collect(conn, "changes")
    assert items == []
    assert set(snaps.data[("changes", MODELS)]["items"]) == {"lab/a", "lab/b"}

    conn2 = make_connector(PageDiffConnector, config, transport=mock_transport({MODELS: models(v2)}), snapshots=snaps, now=NOW)
    _, items2, _ = await collect(conn2, "changes", cursor=cursor)
    by_kind = {i.kind: i for i in items2}
    assert set(by_kind) == {"entity_added", "entity_removed", "entity_changed"}
    assert by_kind["entity_added"].meta["entity_id"] == "lab/c"
    assert by_kind["entity_added"].text == "Newest"
    assert by_kind["entity_removed"].external_id == f"{MODELS}:lab/b:removed:2026-11-12"
    changed = by_kind["entity_changed"]
    assert changed.meta["changed_fields"] == ["pricing"]
    assert changed.title == "Router models: Model A changed (pricing)"
    assert "0.0005" in changed.text
    assert len({i.external_id for i in items2}) == 3


def test_resolve_path():
    assert resolve_path({"a": {"b": [1]}}, "a.b") == [1]
    assert resolve_path([1, 2], "") == [1, 2]
    assert resolve_path({"a": 1}, "x.y") is None
