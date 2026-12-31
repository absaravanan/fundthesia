import httpx

from infra.connectors.sources.rss import RssConnector
from infra.connectors.testing import collect, make_connector, mock_transport

FEED = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Lab blog</title>
<item><guid>p1</guid><title>Model one</title><link>https://lab.example/p1</link>
<description>&lt;p&gt;Hello &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;</description>
<pubDate>Tue, 10 Nov 2026 10:00:00 GMT</pubDate><author>a@lab (Ada)</author></item>
<item><guid>p2</guid><title>Model two</title><link>https://lab.example/p2</link>
<pubDate>Wed, 11 Nov 2026 10:00:00 GMT</pubDate></item>
</channel></rss>"""


async def test_rss_reads_and_normalizes():
    transport = mock_transport(
        {"https://lab.example/feed": httpx.Response(200, content=FEED, headers={"ETag": '"v1"'})}
    )
    conn = make_connector(RssConnector, {"feeds": ["https://lab.example/feed"]}, transport=transport)
    batches, items, cursor = await collect(conn, "entries")
    assert [i.external_id for i in items] == ["p1", "p2"]
    assert items[0].text == "Hello world"
    assert items[0].published_at.year == 2026
    assert cursor["feeds"]["https://lab.example/feed"]["etag"] == '"v1"'


async def test_rss_not_modified_yields_nothing():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("if-none-match") == '"v1"'
        return httpx.Response(304)

    conn = make_connector(RssConnector, {"feeds": ["https://lab.example/feed"]}, transport=mock_transport(handler))
    cursor = {"feeds": {"https://lab.example/feed": {"etag": '"v1"'}}}
    batches, items, final = await collect(conn, "entries", cursor=cursor)
    assert batches == [] and items == []
    assert final == cursor
