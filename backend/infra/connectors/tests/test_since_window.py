"""Backfill windows (``since``) on "what is listed now" connectors: drop records older than the
window and report when one page did not reach back to it (``window_covered: false``)."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from infra.connectors.base import BudgetExceeded, MemorySnapshots, WindowCoverage
from infra.connectors.sources.bluesky import API as BSKY_FEED
from infra.connectors.sources.bluesky import SEARCH_API as BSKY_SEARCH
from infra.connectors.sources.bluesky import BlueskyConnector
from infra.connectors.sources.crawl import CrawlConnector
from infra.connectors.sources.github import GitHubConnector
from infra.connectors.sources.huggingface import HuggingFaceConnector
from infra.connectors.sources.rss import RssConnector
from infra.connectors.sources.x import XConnector
from infra.connectors.testing import collect, make_connector, mock_transport

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
SINCE = NOW - timedelta(days=7)


def iso(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def last_stats(batches) -> dict:
    return batches[-1].stats


# -- WindowCoverage ---------------------------------------------------------


def test_window_coverage_unit():
    cov = WindowCoverage(SINCE)
    assert cov.in_window(NOW) and cov.in_window(None)
    assert not cov.in_window(SINCE - timedelta(seconds=1))
    assert cov.observe("a", [NOW, SINCE - timedelta(days=1)], more=True)  # reached back
    assert cov.observe("b", [NOW], more=False)  # everything there was read
    assert not cov.observe("c", [NOW - timedelta(days=1)], more=True)  # full page, still newer
    stats = cov.stats()
    assert stats["window_covered"] is False
    assert stats["window_uncovered"] == ["c"]
    assert stats["dropped_before_since"] == 1
    assert stats["oldest_seen_at"] == (SINCE - timedelta(days=1)).isoformat()
    assert WindowCoverage(None).stats() == {}


# -- RSS --------------------------------------------------------------------


def feed(days: list[float]) -> str:
    entries = "".join(
        f"<item><guid>id-{d}</guid><title>post {d}</title><link>https://lab.example/{d}</link>"
        f"<pubDate>{(NOW - timedelta(days=d)).strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate></item>"
        for d in days
    )
    return f"<rss version='2.0'><channel><title>Lab</title>{entries}</channel></rss>"


async def test_rss_drops_old_entries_and_reports_coverage():
    routes = {"https://a.example/feed": feed([1, 3, 10]), "https://b.example/feed": feed([1, 2])}
    conn = make_connector(
        RssConnector, {"feeds": list(routes)}, transport=mock_transport(routes), now=NOW
    )
    batches, items, _ = await collect(conn, "entries", since=SINCE)
    assert sorted(i.title for i in items) == ["post 1", "post 1", "post 2", "post 3"]
    stats = last_stats(batches)
    assert stats["window_covered"] is False
    assert stats["window_uncovered"] == ["https://b.example/feed"]
    assert stats["dropped_before_since"] == 1


async def test_rss_without_since_keeps_everything_and_no_stats():
    conn = make_connector(
        RssConnector, {"feeds": ["https://a.example/feed"]},
        transport=mock_transport({"https://a.example/feed": feed([1, 30])}), now=NOW,
    )
    batches, items, _ = await collect(conn, "entries")
    assert len(items) == 2
    assert batches[-1].stats == {}


# -- Hugging Face -----------------------------------------------------------


async def test_hf_repos_window():
    full = [{"id": f"org/m{i}", "createdAt": iso(i * 0.5)} for i in range(3)]  # all inside the window
    reach = [{"id": "lab/new", "createdAt": iso(1)}, {"id": "lab/old", "createdAt": iso(20)}]

    def handler(request: httpx.Request) -> httpx.Response:
        author = request.url.params["author"]
        return httpx.Response(200, json=full if author == "org" else reach)

    conn = make_connector(
        HuggingFaceConnector, {"authors": ["org", "lab"], "limit_per_author": 3},
        transport=mock_transport(handler), now=NOW,
    )
    batches, items, _ = await collect(conn, "models", since=SINCE)
    assert sorted(i.external_id for i in items) == ["lab/new", "org/m0", "org/m1", "org/m2"]
    stats = last_stats(batches)
    assert stats["window_covered"] is False
    assert stats["window_uncovered"] == ["org"]
    assert stats["dropped_before_since"] == 1


async def test_hf_daily_papers_walks_back_to_since():
    dates: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        day = request.url.params["date"]
        dates.append(day)
        return httpx.Response(200, json=[{"paper": {"id": f"2611.{day[-2:]}", "title": day, "publishedAt": day}}])

    conn = make_connector(HuggingFaceConnector, {}, transport=mock_transport(handler), now=NOW)
    batches, items, _ = await collect(conn, "daily_papers", since=SINCE)
    assert len(dates) == 8 and dates[0] == "2026-11-19" and dates[-1] == "2026-11-12"
    assert len(items) == 8
    assert last_stats(batches)["window_covered"] is True

    dates.clear()
    conn = make_connector(HuggingFaceConnector, {}, transport=mock_transport(handler), now=NOW)
    await collect(conn, "daily_papers")
    assert dates == ["2026-11-19", "2026-11-18"]


# -- GitHub -----------------------------------------------------------------


async def test_github_releases_and_repos_window():
    releases_busy = [{"id": i, "tag_name": f"v{i}", "published_at": iso(i * 0.1)} for i in range(30)]
    releases_quiet = [{"id": 100, "tag_name": "v2", "published_at": iso(2)},
                      {"id": 101, "tag_name": "v1", "published_at": iso(40)}]
    repos = [
        {"full_name": "lab/new", "created_at": iso(1), "pushed_at": iso(0)},
        {"full_name": "lab/old", "created_at": iso(400), "pushed_at": iso(0)},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/orgs/lab/repos":
            return httpx.Response(200, json=repos)
        if path == "/repos/lab/busy/releases":
            return httpx.Response(200, json=releases_busy)
        if path == "/repos/lab/quiet/releases":
            return httpx.Response(200, json=releases_quiet)
        return httpx.Response(404)

    conn = make_connector(
        GitHubConnector, {"repos": ["lab/busy", "lab/quiet"]}, transport=mock_transport(handler), now=NOW
    )
    batches, items, cursor = await collect(conn, "releases", since=SINCE)
    assert len(items) == 31 and "lab/quiet@v1" not in {i.external_id for i in items}
    stats = last_stats(batches)
    assert stats["window_covered"] is False and stats["window_uncovered"] == ["lab/busy"]
    assert "101" in cursor["seen"]["releases"]["lab/quiet"]  # remembered, not emitted

    conn = make_connector(GitHubConnector, {"orgs": ["lab"]}, transport=mock_transport(handler), now=NOW)
    batches, items, _ = await collect(conn, "repos", since=SINCE)
    kinds = sorted((i.kind, i.external_id.split("@")[0]) for i in items)
    assert kinds == [("repo", "lab/new"), ("repo_stats", "lab/new"), ("repo_stats", "lab/old")]
    assert last_stats(batches)["window_covered"] is True


# -- Crawl ------------------------------------------------------------------

INDEX = "https://lab.example/news"


def crawl_routes(slugs: list[str], dates: dict[str, str]):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        if url == INDEX:
            links = "".join(f'<a href="/news/{s}">{s}</a>' for s in slugs)
            return httpx.Response(200, text=f"<html><body>{links}</body></html>")
        slug = url.rsplit("/", 1)[-1]
        body = f"<p>{slug} is a long enough paragraph of article text to be extracted by trafilatura.</p>" * 3
        return httpx.Response(
            200,
            text=f"<html><head><title>{slug}</title>"
            f'<meta property="article:published_time" content="{dates[slug]}"></head>'
            f"<body><article><h1>{slug}</h1>{body}</article></body></html>",
        )

    return mock_transport(handler)


async def test_crawl_drops_old_articles_and_reports_cap():
    dates = {"c": "2026-11-18T09:00:00Z", "b": "2026-11-17T09:00:00Z", "a": "2026-10-01T09:00:00Z"}
    cfg = {"index_urls": [INDEX], "link_pattern": r"/news/[^/]+$", "max_new_pages_per_run": 2, "max_backfill_pages": 2}
    conn = make_connector(CrawlConnector, cfg, transport=crawl_routes(["c", "b", "a"], dates),
                          snapshots=MemorySnapshots(), now=NOW)
    batches, items, _ = await collect(conn, "articles", since=SINCE)
    assert [i.title for i in items] == ["c", "b"]
    stats = last_stats(batches)
    assert stats["window_covered"] is False and stats["window_uncovered"] == [INDEX]

    cfg["max_new_pages_per_run"] = 5
    conn = make_connector(CrawlConnector, cfg, transport=crawl_routes(["c", "b", "a"], dates),
                          snapshots=MemorySnapshots(), now=NOW)
    batches, items, _ = await collect(conn, "articles", since=SINCE)
    assert [i.title for i in items] == ["c", "b"]
    stats = last_stats(batches)
    assert stats["window_covered"] is True and stats["dropped_before_since"] == 1


# -- Bluesky ----------------------------------------------------------------


def bpost(rkey: str, days_ago: float, handle: str = "alice.bsky.social") -> dict:
    return {
        "uri": f"at://did:plc:{handle[:5]}/app.bsky.feed.post/{rkey}",
        "cid": f"cid-{rkey}",
        "author": {"handle": handle},
        "record": {"text": f"post {rkey}", "createdAt": iso(days_ago)},
        "indexedAt": iso(days_ago),
    }


class FakeFeed:
    """Pages of 2 posts, one day apart, newest first; cursor = page index."""

    def __init__(self, n_pages: int):
        self.pages = [[bpost(f"p{p}{k}", p * 2 + k + 0.5) for k in range(2)] for p in range(n_pages)]
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        page = int(request.url.params.get("cursor") or 0)
        body = {"feed": [{"post": p} for p in self.pages[page]]}
        if page + 1 < len(self.pages):
            body["cursor"] = str(page + 1)
        return httpx.Response(200, json=body)


async def test_bluesky_pages_back_to_since_and_stops():
    fake = FakeFeed(n_pages=10)  # posts every day back 20 days
    conn = make_connector(BlueskyConnector, {"handles": ["alice.bsky.social"], "limit": 2, "max_pages": 10},
                          transport=mock_transport({BSKY_FEED: fake}), now=NOW)
    batches, items, _ = await collect(conn, "posts", since=SINCE)
    assert len(fake.requests) == 4  # page 4 (days 6.5, 7.5) crosses since
    assert [r.url.params.get("cursor") for r in fake.requests] == [None, "1", "2", "3"]
    assert len(items) == 7
    stats = last_stats(batches)
    assert stats["window_covered"] is True and stats["dropped_before_since"] == 1


async def test_bluesky_max_pages_reports_uncovered():
    fake = FakeFeed(n_pages=10)
    conn = make_connector(BlueskyConnector, {"handles": ["alice.bsky.social"], "limit": 2, "max_pages": 2},
                          transport=mock_transport({BSKY_FEED: fake}), now=NOW)
    batches, items, _ = await collect(conn, "posts", since=SINCE)
    assert len(fake.requests) == 2 and len(items) == 4
    stats = last_stats(batches)
    assert stats["window_covered"] is False and stats["window_uncovered"] == ["alice.bsky.social"]


async def test_bluesky_search_queries():
    seen: list[httpx.Request] = []

    def search(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"posts": [bpost("s1", 1, "carol.bsky.social"),
                                                   bpost("s0", 9, "dave.bsky.social")]})

    conn = make_connector(
        BlueskyConnector,
        {"queries": [{"name": "TTT", "query": '"test-time training"'}]},
        transport=mock_transport({BSKY_SEARCH: search, BSKY_FEED: {"feed": []}}),
        now=NOW,
    )
    batches, items, cursor = await collect(conn, "posts", since=SINCE)
    params = seen[0].url.params
    assert params["q"] == '"test-time training"' and params["sort"] == "latest"
    assert params["since"].startswith("2026-11-12")
    assert len(items) == 1
    item = items[0]
    assert item.meta["search_query"] == '"test-time training"' and item.meta["search_name"] == "TTT"
    assert item.url == "https://bsky.app/profile/carol.bsky.social/post/s1"
    assert last_stats(batches)["window_covered"] is True
    assert list(cursor["queries"].values())[0]["name"] == "TTT"


async def test_bluesky_search_refused_keeps_handle_posts():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("searchPosts"):
            return httpx.Response(403, json={"error": "Forbidden"})
        return httpx.Response(200, json={"feed": [{"post": bpost("h1", 1)}]})

    conn = make_connector(BlueskyConnector, {"handles": ["alice.bsky.social"], "queries": ["a", "b"]},
                          transport=mock_transport(handler), now=NOW)
    batches, items, _ = await collect(conn, "posts", since=SINCE)
    assert [i.text for i in items] == ["post h1"]
    stats = last_stats(batches)
    assert "403" in stats["search_unavailable"] and stats["window_uncovered"] == ["search:a"]


# -- X ----------------------------------------------------------------------

X_SECRETS = {"bearer_token": "t"}
X_USERS = {"data": [{"id": "111", "username": "alice", "name": "Alice", "description": "x"}]}


class FakeX:
    def __init__(self, timeline: list[tuple[int, float]], search: list[tuple[int, float]] | None = None):
        self.timeline = timeline
        self.search = search or []
        self.requests: list[httpx.Request] = []

    @staticmethod
    def _tweets(rows):
        return [{"id": str(i), "text": f"t{i}", "created_at": iso(d), "author_id": "999"} for i, d in rows]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/2/users/by":
            return httpx.Response(200, json=X_USERS)
        n = int(request.url.params["max_results"])
        if path == "/2/tweets/search/recent":
            rows = self.search[:n]
            body = {"data": self._tweets(rows), "includes": {"users": [{"id": "999", "username": "zed"}]},
                    "meta": {"newest_id": str(rows[0][0])}}
            return httpx.Response(200, json=body)
        rows = self.timeline[:n]
        return httpx.Response(200, json={"data": self._tweets(rows), "meta": {"newest_id": str(rows[0][0])}})

    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]


async def test_x_timeline_start_time_and_coverage_search_off_by_default():
    fake = FakeX(timeline=[(i, i * 0.5) for i in range(9, 0, -1)])  # 5 newest are all within 3 days
    conn = make_connector(XConnector, {"usernames": ["alice"]}, secrets=X_SECRETS,
                          transport=mock_transport(fake), now=NOW)
    batches, items, cursor = await collect(conn, "timelines", since=SINCE)
    timeline = [r for r in fake.requests if r.url.path.endswith("/tweets")][0]
    assert timeline.url.params["start_time"] == "2026-11-12T12:00:00Z"
    assert "/2/tweets/search/recent" not in fake.paths()
    stats = last_stats(batches)
    assert stats["window_covered"] is False and stats["window_uncovered"] == ["@alice"]
    assert "search_since_ids" not in cursor


async def test_x_drops_posts_older_than_since():
    fake = FakeX(timeline=[(3, 1), (2, 9)])  # provider ignored start_time: still dropped
    conn = make_connector(XConnector, {"usernames": ["alice"]}, secrets=X_SECRETS,
                          transport=mock_transport(fake), now=NOW)
    batches, items, _ = await collect(conn, "timelines", since=SINCE)
    assert [i.external_id for i in items if i.kind == "tweet"] == ["3"]
    assert last_stats(batches)["window_covered"] is True


async def test_x_search_opt_in_shares_budget():
    fake = FakeX(timeline=[(5, 1)], search=[(50, 1), (49, 2)])
    cfg = {"usernames": ["alice"], "queries": [{"name": "model", "query": '"frontier-7b"'}], "search_max_results": 10}
    conn = make_connector(XConnector, cfg, secrets=X_SECRETS, transport=mock_transport(fake), now=NOW)
    batches, items, cursor = await collect(conn, "timelines", since=SINCE)
    search_req = [r for r in fake.requests if r.url.path == "/2/tweets/search/recent"][0]
    assert search_req.url.params["query"] == '"frontier-7b"'
    assert search_req.url.params["max_results"] == "10"
    assert search_req.url.params["start_time"] == "2026-11-12T12:01:00Z"  # clamped inside 7 days
    found = [i for i in items if i.meta.get("search_query")]
    assert [i.external_id for i in found] == ["50", "49"]
    assert found[0].url == "https://x.com/zed/status/50" and found[0].meta["search_name"] == "model"
    # 1 user lookup + 1 timeline post + 2 search posts + 1 expanded author
    assert cursor["usage"]["reads"] == 5
    assert list(cursor["search_since_ids"].values())[0]["since_id"] == "50"
    # since is older than the 7-day search reach: honestly not covered
    assert "search:model" in last_stats(batches)["window_uncovered"]

    # Second run: since_id is used, and a tight cap stops the search before it is sent.
    fake2 = FakeX(timeline=[(6, 0.1)], search=[(51, 0.1)])
    conn2 = make_connector(XConnector, {**cfg, "monthly_read_cap": cursor["usage"]["reads"] + 10 + 5},
                           secrets=X_SECRETS, transport=mock_transport(fake2), now=NOW)
    with pytest.raises(BudgetExceeded):
        async for _ in conn2.list_changes("timelines", since=None, cursor=cursor):
            pass
    assert "/2/tweets/search/recent" not in [r.url.path for r in fake2.requests]


# -- runtime: connector stats reach connector_runs.stats ----------------------


async def test_runtime_records_window_stats_on_the_run(db):
    from db.platform_models import Connection, ConnectorRun
    from db.types import new_id
    from infra.connectors import runtime

    now = datetime.now(timezone.utc)

    def rfc(days: float) -> str:
        return (now - timedelta(days=days)).strftime("%a, %d %b %Y %H:%M:%S +0000")

    body = (
        "<rss version='2.0'><channel><title>t</title>"
        f"<item><guid>n</guid><title>new</title><link>https://ex.com/n</link><pubDate>{rfc(1)}</pubDate></item>"
        f"<item><guid>o</guid><title>newer</title><link>https://ex.com/o</link><pubDate>{rfc(2)}</pubDate></item>"
        "</channel></rss>"
    )
    runtime.HTTP_TRANSPORT_OVERRIDE = httpx.MockTransport(lambda r: httpx.Response(200, text=body))
    try:
        cid = new_id("conn")
        db.add(Connection(connection_id=cid, connector_type="rss", category="source", name="window", slug=cid,
                          config={"feeds": ["https://ex.com/feed"]}))
        db.commit()
        res = await runtime.sync_connection(cid, backfill_days=7)
    finally:
        runtime.HTTP_TRANSPORT_OVERRIDE = None
    entries = res["streams"]["entries"]
    assert entries["window_covered"] is False and entries["window_uncovered"] == ["https://ex.com/feed"]
    db.expire_all()
    run = db.get(ConnectorRun, res["run_id"])
    assert run.stats["streams"]["entries"]["window_covered"] is False
    assert run.stats["streams"]["entries"]["oldest_seen_at"]


def test_backfill_keeps_publish_date_inside_window_only():
    """A backfill insert keeps the source's publish date; live syncs and out-of-window dates keep the fetch clamp."""
    from datetime import timedelta

    from infra.connectors.base import Item
    from infra.connectors.standard import available_at

    fetched = datetime(2026, 11, 19, 12, tzinfo=timezone.utc)
    since = fetched - timedelta(days=90)
    old = Item(kind="post", external_id="a", published_at=datetime(2026, 9, 1, tzinfo=timezone.utc))
    assert available_at(old, fetched) == fetched  # live: cannot be visible before we fetched it
    assert available_at(old, fetched, backfill_since=since) == old.published_at
    ancient = Item(kind="post", external_id="b", published_at=datetime(2025, 1, 1, tzinfo=timezone.utc))
    assert available_at(ancient, fetched, backfill_since=since) == fetched
    future = Item(kind="post", external_id="c", published_at=fetched + timedelta(days=2))
    assert available_at(future, fetched, backfill_since=since) == future.published_at
    undated = Item(kind="post", external_id="d")
    assert available_at(undated, fetched, backfill_since=since) == fetched
