import uuid
from datetime import datetime, timezone

import pytest

from db.platform_models import Connection, RawItem, SourceItem
from services.evidence import lineage, render, store


def _item(db, text="Anthropic agreed to pay about $22m per MW over five years."):
    cid, rid, iid = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    db.add(Connection(connection_id=cid, connector_type="rss", category="source", name="t", slug=cid, config={},
                      secrets={}))
    db.flush()
    db.add(RawItem(raw_id=rid, connection_id=cid, stream="entries", external_id="e1", content_hash="h",
                   payload={"x": 1}))
    db.add(SourceItem(item_id=iid, connection_id=cid, connector_type="rss", stream="entries", external_id="e1",
                      kind="article", url="https://ex.com/a", title="t", text=text, content_hash="c", raw_id=rid,
                      published_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
                      available_at=datetime(2026, 10, 1, tzinfo=timezone.utc)))
    db.flush()
    return iid, rid


def test_ids_are_content_addressed_and_quotes_get_spans(db):
    iid, _ = _item(db)
    q = store.put(db, kind="quote", value="about $22m per MW", source_item_id=iid, producer="step:extract")
    q2 = store.put(db, kind="quote", value="about $22m per MW", source_item_id=iid, producer="step:extract")
    assert q.id == q2.id and q.id.startswith("ev-") and len(q.id) == 67
    assert (q.span_start, q.span_end) == (24, 41) and q.url == "https://ex.com/a"
    with pytest.raises(store.EvidenceError):
        store.put(db, kind="vibes", value=1, producer="x")


def test_lineage_walks_to_raw_and_prev_refs_resolve(db):
    iid, rid = _item(db)
    q = store.put(db, kind="quote", value="$22m per MW", source_item_id=iid, producer="step:extract")
    n = store.put(db, kind="number", value={"usd_per_mw": 22e6, "years": 5}, unit="USD/MW", inputs=[q.id],
                  producer="tool:calc")
    tree = lineage.lineage(db, n.id)
    assert lineage.roots(tree)[0]["raw_id"] == rid
    assert n.available_at == q.available_at  # inherits from inputs
    assert store.resolve_ref(db, f"prev:{n.id}.years") == 5
    with pytest.raises(store.EvidenceError):
        store.resolve_ref(db, f"prev:{n.id}.nope")


def test_footnotes_strip_unknown_ids(db):
    iid, _ = _item(db)
    q = store.put(db, kind="quote", value="$22m per MW", source_item_id=iid, producer="step:extract")
    out = render.render_footnotes(db, f"IREN terms are priced [{q.id}] and also [ev-deadbeef].")
    assert out["text"] == "" and out["stripped"] == ["ev-deadbeef"]
    assert not out["cited"]
    assert out["footnotes"] == []
    valid = render.render_footnotes(db, f"IREN terms are priced [{q.id}].")
    assert "(2026-10-01)" in valid["footnotes"][0]
