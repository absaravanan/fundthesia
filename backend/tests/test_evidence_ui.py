# ruff: noqa: F811
"""Evidence readers must retain the quoted bytes and obey replay cutoffs."""
from datetime import datetime, timedelta, timezone

from tests.test_ather_port import client, h  # noqa: F401


def test_drawer_uses_pinned_quote_and_original_source_revision_after_refresh(client, db, monkeypatch):
    from db.platform_models import Connection, RawItem, SourceItem
    from services.evidence import snapshots, store
    before = datetime(2026, 11, 1, tzinfo=timezone.utc)
    after = before + timedelta(days=3)
    db.add(Connection(connection_id="evidence-ui-source", slug="evidence-ui-source", name="Source", connector_type="rss", category="source"))
    db.flush()
    for key, when in [("raw-original", before), ("raw-refreshed", after)]:
        db.add(RawItem(raw_id=key, connection_id="evidence-ui-source", stream="posts", external_id="post", content_hash=key, payload={}, fetched_at=when))
    item = SourceItem(item_id="evidence-ui-item", connection_id="evidence-ui-source", stream="posts", connector_type="rss", external_id="post", kind="news", title="Original title", text="Before. The contract is 500 megawatts. After.", content_hash="original", raw_id="raw-original", url="https://example.com/original", available_at=before, published_at=before, fetched_at=before, updated_at=before)
    db.add(item)
    db.flush()
    snapshots.capture(db, item, observed_at=before)
    # Import a historical fixture at creation; content-addressed evidence may
    # not be mutated after store.put has persisted it.
    monkeypatch.setattr(store.Evidence.created_at.default, "arg", lambda ctx: before + timedelta(hours=1))
    ev = store.put(db, kind="quote", value="The contract is 500 megawatts.", producer="step:extract", source_item_id=item.item_id)
    item.title, item.text, item.content_hash, item.raw_id = "Refreshed title", "Different context. The contract is 900 megawatts. New context.", "refreshed", "raw-refreshed"
    item.url, item.updated_at, item.fetched_at = "https://example.com/refreshed", after, after
    snapshots.capture(db, item, observed_at=after)
    db.commit()
    for suffix in ["", "?as_of=2026-11-02T00:00:00Z"]:
        response = client.get(f"/api/intel/evidence/{ev.id}" + suffix, headers=h())
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["source"]["title"] == "Original title"
        assert data["source"]["url"] == "https://example.com/original"
        assert data["context"] == {"before": "Before. ", "match": "The contract is 500 megawatts.", "after": " After."}
        assert data["lineage"]["raw"]["raw_id"] == "raw-original"
        assert "900 megawatts" not in response.text
        assert "Refreshed title" not in response.text


def test_legacy_offsets_are_checked_and_future_lineage_is_withheld(client, db):
    from db.data_models import Evidence
    from db.platform_models import Connection, SourceItem
    before = datetime(2026, 11, 1, tzinfo=timezone.utc)
    after = before + timedelta(days=3)
    db.add(Connection(connection_id="legacy-ui-source", slug="legacy-ui-source", name="Source", connector_type="rss", category="source"))
    db.flush()
    item = SourceItem(item_id="legacy-ui-item", connection_id="legacy-ui-source", stream="posts", connector_type="rss", external_id="post", kind="news", title="Legacy source", text="Wrong offset. The contract is 500 megawatts. End.", content_hash="legacy", available_at=before, fetched_at=before, updated_at=before)
    db.add(item)
    db.flush()
    db.add(Evidence(id="ev-legacy-ui", kind="quote", value="The contract is 500 megawatts.", producer="extract", source_item_id=item.item_id, available_at=before, created_at=before+timedelta(hours=1), span_start=0, span_end=5, inputs=["ev-future-ui"]))
    db.add(Evidence(id="ev-future-ui", kind="number", value=900, producer="Future producer", available_at=after, created_at=after))
    db.commit()
    query = "?as_of=2026-11-02T00:00:00Z"
    data = client.get("/api/intel/evidence/ev-legacy-ui" + query, headers=h()).json()
    assert data["context"]["match"] == "The contract is 500 megawatts."
    assert data["lineage"]["inputs"] == [{"id": "ev-future-ui", "unavailable": True}]
    assert client.get("/api/intel/evidence/ev-future-ui" + query, headers=h()).status_code == 404
    item.text, item.updated_at, item.fetched_at = "Future text without the quote", after, after
    db.commit()
    data = client.get("/api/intel/evidence/ev-legacy-ui" + query, headers=h()).json()
    assert data["source_unavailable"] is True
    assert data.get("source") is None and data["context"] is None
    assert "item" not in data["lineage"]


def test_malformed_saved_quote_spans_are_not_treated_as_verified():
    from types import SimpleNamespace

    from services.verify.quotes import pinned_valid
    for snapshot in [[], "bad", {"text": "Quote", "start": "0", "end": 5}, {"text": "Quote", "start": -1, "end": 5}, {"text": "Quote", "start": 0, "end": 50}]:
        assert pinned_valid(SimpleNamespace(meta={"quote_snapshot": snapshot}, value="Quote")) is False
