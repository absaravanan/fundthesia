import httpx

from infra.connectors.sources import youtube
from infra.connectors.sources.youtube import YouTubeConnector
from infra.connectors.testing import collect, make_connector, mock_transport

FEED_URL = "https://www.youtube.com/feeds/videos.xml"
CHANNEL = "UCabcdefghijklmnopqrstuv"

FEED = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <title>Lab Channel</title>
 <yt:channelId>{CHANNEL}</yt:channelId>
 <entry>
  <id>yt:video:vid00000002</id>
  <yt:videoId>vid00000002</yt:videoId>
  <yt:channelId>{CHANNEL}</yt:channelId>
  <title>Launch keynote</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=vid00000002"/>
  <author><name>Lab Channel</name></author>
  <published>2026-11-11T17:00:00+00:00</published>
  <updated>2026-11-12T01:00:00+00:00</updated>
  <media:group>
   <media:title>Launch keynote</media:title>
   <media:thumbnail url="https://i.ytimg.com/vi/vid00000002/hqdefault.jpg" width="480" height="360"/>
   <media:description>We announce the new model.</media:description>
   <media:community><media:starRating count="120" average="5.00" min="1" max="5"/><media:statistics views="4321"/></media:community>
  </media:group>
 </entry>
 <entry>
  <id>yt:video:vid00000001</id>
  <yt:videoId>vid00000001</yt:videoId>
  <title>Older talk</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=vid00000001"/>
  <author><name>Lab Channel</name></author>
  <published>2026-11-01T17:00:00+00:00</published>
  <media:group><media:description>Talk.</media:description></media:group>
 </entry>
</feed>""".encode()


async def test_youtube_reads_and_normalizes():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=FEED, headers={"ETag": '"y1"'})

    conn = make_connector(YouTubeConnector, {"channel_ids": [CHANNEL]}, transport=mock_transport({FEED_URL: handler}))
    _, items, cursor = await collect(conn, "videos")
    assert seen[0].url.params["channel_id"] == CHANNEL
    assert [i.external_id for i in items] == ["vid00000002", "vid00000001"]
    v = items[0]
    assert v.kind == "video"
    assert v.url == "https://www.youtube.com/watch?v=vid00000002"
    assert v.text == "We announce the new model."
    assert v.authors == ["Lab Channel"]
    assert v.published_at.day == 11
    assert v.meta["transcript"] == "off"
    assert cursor["channels"][CHANNEL]["etag"] == '"y1"'


async def test_youtube_etag_and_seen_ids():
    def not_modified(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("if-none-match") == '"y1"'
        return httpx.Response(304)

    cursor = {"channels": {CHANNEL: {"etag": '"y1"', "seen": ["vid00000001"]}}}
    conn = make_connector(YouTubeConnector, {"channel_ids": [CHANNEL]}, transport=mock_transport(not_modified))
    batches, items, final = await collect(conn, "videos", cursor=cursor)
    assert batches == [] and final == cursor

    conn = make_connector(YouTubeConnector, {"channel_ids": [CHANNEL]}, transport=mock_transport({FEED_URL: FEED}))
    _, items, final = await collect(conn, "videos", cursor=cursor)
    assert [i.external_id for i in items] == ["vid00000002"]
    assert final["channels"][CHANNEL]["seen"][:2] == ["vid00000002", "vid00000001"]


async def test_youtube_transcripts(monkeypatch):
    monkeypatch.setattr(youtube, "fetch_transcript", lambda vid: "hello world" if vid == "vid00000002" else None)
    conn = make_connector(
        YouTubeConnector, {"channel_ids": [CHANNEL], "fetch_transcripts": True}, transport=mock_transport({FEED_URL: FEED})
    )
    _, items, _ = await collect(conn, "videos")
    assert items[0].text == "hello world" and items[0].meta["transcript"] == "ok"
    assert items[1].text == "Talk." and items[1].meta["transcript"] == "unavailable"


def test_fetch_transcript_without_package_is_none():
    # youtube_transcript_api is optional and not installed in the test env.
    try:
        import youtube_transcript_api  # noqa: F401
    except ImportError:
        assert youtube.fetch_transcript("vid00000002") is None
