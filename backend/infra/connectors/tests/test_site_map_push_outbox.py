import hashlib
import hmac

import httpx
import pytest

from infra import push
from infra.connectors import robots
from infra.connectors.base import MemorySnapshots
from infra.connectors.sources.site_map import SiteMapConnector, classify, parse_sitemap
from infra.connectors.testing import collect, make_connector, mock_transport

SITEMAP = b"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://lab.ai/news/a</loc></url><url><loc>https://lab.ai/about</loc></url></urlset>"""
SITEMAP2 = SITEMAP.replace(b"</urlset>", b"<url><loc>https://lab.ai/research/x</loc></url>"
                           b"<url><loc>https://lab.ai/careers/eng</loc></url><url><loc>https://lab.ai/zzz/q</loc></url></urlset>")


def test_classify_and_parse():
    assert classify("https://lab.ai/research/paper") == "index"
    assert classify("https://boards.greenhouse.io/lab") == "jobs"
    assert classify("https://lab.ai/system-card-v2.pdf") == "cards"
    assert parse_sitemap(SITEMAP)[0] == ["https://lab.ai/news/a", "https://lab.ai/about"]


async def test_site_map_baseline_then_new_prefixes_with_robots():
    robots.clear()
    state = {"sm": SITEMAP}

    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if u.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\nSitemap: https://lab.ai/sm.xml\n")
        if u.endswith("/sm.xml"):
            return httpx.Response(200, content=state["sm"])
        return httpx.Response(404)

    snaps = MemorySnapshots()
    conn = make_connector(SiteMapConnector, {"domains": ["https://lab.ai"]}, transport=mock_transport(handler),
                          snapshots=snaps)
    batches, _, _ = await collect(conn, "sections")
    assert sum(len(b.records) for b in batches) == 0  # silent baseline
    for b in batches:
        snaps.apply("sections", b)
    state["sm"] = SITEMAP2
    robots.clear()
    conn = make_connector(SiteMapConnector, {"domains": ["https://lab.ai"]}, transport=mock_transport(handler),
                          snapshots=snaps)
    batches, _, _ = await collect(conn, "sections")
    recs = [r for b in batches for r in b.records]
    got = {r.payload["prefix"]: r.payload["classification"] for r in recs}
    assert got == {"/research": "index", "/careers": "jobs", "/zzz": "unclassified"}
    assert not await robots.allowed(conn.ctx.http, "https://lab.ai/private/x", "frontier-intel")


def test_hub_signature_and_dedupe(db):
    body = b'{"a":1}'
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    push.verify_hub_signature("s3cret", body, sig)
    with pytest.raises(push.SignatureError):
        push.verify_hub_signature("s3cret", body + b"x", sig)
    with pytest.raises(push.SignatureError):
        push.verify_shared_secret("abc", "abd")
    assert push.record(db, channel="websub", delivery_id="d1", topic="t", connection_id=None, payload={})
    assert not push.record(db, channel="websub", delivery_id="d1", topic="t", connection_id=None, payload={})


def test_outbox_emits_in_transaction_and_processes(db):
    from db.base import SessionLocal
    from infra import outbox

    calls = []
    outbox.HANDLERS["test_topic"] = lambda s, p: calls.append(p)
    outbox.emit(db, "test_topic", {"x": 1})
    db.rollback()  # rolled back with the change → never processed
    assert outbox.process(SessionLocal)["done"] == 0
    outbox.emit(db, "test_topic", {"x": 2})
    db.commit()
    assert outbox.process(SessionLocal)["done"] == 1 and calls == [{"x": 2}]
