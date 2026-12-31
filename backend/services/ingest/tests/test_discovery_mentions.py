"""Mentions as discovery: handles that ≥2 tracked entities mention on X / Bluesky become identity candidates."""

from __future__ import annotations

import uuid
from datetime import timedelta

from db.kg_models import Candidate, Identity
from db.platform_models import Connection, SourceItem
from db.types import now
from services.ingest import discovery_jobs as dj
from services.kg import register


def _conn(db, cid, ctype, entity=None):
    db.add(Connection(connection_id=cid, connector_type=ctype, category="source", name=cid, slug=cid, config={},
                      secrets={}, meta={"entity": entity} if entity else {}))
    db.flush()


def _item(db, cid, ctype, author, text, *, meta=None, days_ago=1):
    iid = str(uuid.uuid4())
    at = now() - timedelta(days=days_ago)
    db.add(SourceItem(item_id=iid, connection_id=cid, connector_type=ctype, stream="s", external_id=iid,
                      kind="tweet" if ctype == "x" else "post", url=f"https://{ctype}.example/{author}/{iid}",
                      text=text, authors=[author], content_hash=iid, first_seen_at=at, published_at=at,
                      meta={"username" if ctype == "x" else "handle": author, **(meta or {})}))


def _ident(db, node, platform, handle):
    db.add(Identity(id=f"id-{platform}-{handle}", node_id=node, platform=platform, handle=handle))


def test_extract_handles_text_and_structured():
    found = dj.extract_handles("x", "great work @NewLab_AI and @karpathy! mail me a@b.com",
                               meta={"in_reply_to_username": "Someone", "referenced_tweets": []})
    assert found == {"someone": "reply", "newlab_ai": "mention", "karpathy": "mention"}
    bs = dj.extract_handles("bluesky", "welcome @nova.bsky.social. and @lab.example.org", meta={})
    assert set(bs) == {"nova.bsky.social", "lab.example.org"}


def test_two_tracked_entities_make_a_candidate(db):
    for i, kind in (("person:a", "person"), ("person:b", "person"), ("lab:c", "lab")):
        register.upsert_node(db, id=i, kind=kind, name=i.split(":")[1] + " node", status="watch")
    _ident(db, "person:a", "x", "alice")
    _ident(db, "person:b", "x", "bob")
    _ident(db, "lab:c", "x", "known_lab")
    _conn(db, "c-x", "x")
    _conn(db, "c-bs", "bluesky", entity="lab:c")
    _item(db, "c-x", "x", "alice", "Excited to see what @stealthco ships, cc @known_lab")
    _item(db, "c-x", "x", "bob", "Agreed", meta={"quoted_username": "StealthCo"})
    _item(db, "c-x", "x", "bob", "self plug @bob and @onlyonce")
    _item(db, "c-x", "x", "stranger", "@stealthco @onlyonce")  # untracked author: no vote
    _item(db, "c-x", "x", "alice", "@onlyonce old news", days_ago=40)  # outside the window
    _item(db, "c-bs", "bluesky", "lab-c.bsky.social", "hello @nova.bsky.social")
    db.commit()

    assert dj.mention_candidates(db) == 1
    db.commit()
    c = db.query(Candidate).one()
    assert c.kind == "identity" and c.name == "x:@stealthco" and c.sources == ["mentions"]
    assert c.features["mentioned_by"] == 2 and c.features["entities"] == ["person:a", "person:b"]
    assert c.features["relations"] == {"mention": 1, "quote": 1}
    urls = {e["url"] for e in c.evidence[0]["items"]}
    assert len(urls) == 2 and all("x.example" in u for u in urls)
    assert any("Excited to see what @stealthco" in e["quote"] for e in c.evidence[0]["items"])

    # once the handle is registered, it is no longer a candidate source
    _ident(db, "person:a", "x", "stealthco")
    db.query(Candidate).delete()
    db.commit()
    assert dj.mention_candidates(db) == 0
    assert "mentions" in dj.SOURCES
