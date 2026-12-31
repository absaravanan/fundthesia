import httpx

from infra.connectors.sources.bluesky import BlueskyConnector
from infra.connectors.testing import collect, make_connector, mock_transport

API = "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed"


def post(rkey: str, indexed: str, text: str, handle: str = "alice.bsky.social") -> dict:
    return {
        "uri": f"at://did:plc:abc123/app.bsky.feed.post/{rkey}",
        "cid": f"cid-{rkey}",
        "author": {"did": "did:plc:abc123", "handle": handle, "displayName": "Alice"},
        "record": {"$type": "app.bsky.feed.post", "text": text, "createdAt": indexed},
        "indexedAt": indexed,
        "likeCount": 4,
        "repostCount": 1,
        "replyCount": 0,
    }


FEED = {
    "feed": [
        {"post": post("3k2", "2026-11-12T10:00:00.000Z", "Joining a new lab!")},
        {
            "post": post("9zz", "2026-11-12T09:30:00.000Z", "someone else's post", handle="bob.bsky.social"),
            "reason": {"$type": "app.bsky.feed.defs#reasonRepost", "by": {"handle": "alice.bsky.social"}},
        },
        {"post": post("3k1", "2026-11-11T08:00:00.000Z", "Older post")},
    ],
    "cursor": "2026-11-11T08:00:00.000Z",
}


async def test_bluesky_reads_skips_reposts_and_normalizes():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=FEED)

    conn = make_connector(BlueskyConnector, {"handles": ["@Alice.bsky.social"]}, transport=mock_transport({API: handler}))
    _, items, cursor = await collect(conn, "posts")
    assert seen[0].url.params["actor"] == "alice.bsky.social"
    assert seen[0].url.params["filter"] == "posts_no_replies"
    assert seen[0].url.params["limit"] == "50"
    assert [i.text for i in items] == ["Joining a new lab!", "Older post"]
    first = items[0]
    assert first.kind == "post"
    assert first.url == "https://bsky.app/profile/alice.bsky.social/post/3k2"
    assert first.meta["like_count"] == 4
    assert cursor["handles"]["alice.bsky.social"]["last_indexed_at"] == "2026-11-12T10:00:00+00:00"


async def test_bluesky_incremental_no_duplicates():
    conn = make_connector(BlueskyConnector, {"handles": ["alice.bsky.social"]}, transport=mock_transport({API: FEED}))
    _, _, cursor = await collect(conn, "posts")
    newer = {"feed": [{"post": post("3k3", "2026-11-12T11:00:00.000Z", "Fresh")}] + FEED["feed"]}
    conn2 = make_connector(BlueskyConnector, {"handles": ["alice.bsky.social"]}, transport=mock_transport({API: newer}))
    _, items, _ = await collect(conn2, "posts", cursor=cursor)
    assert [i.text for i in items] == ["Fresh"]
