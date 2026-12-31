from datetime import datetime, timezone

import httpx

from infra.connectors.base import MemorySnapshots
from infra.connectors.sources.crawl import CrawlConnector, extract_links
from infra.connectors.testing import collect, make_connector, mock_transport

INDEX = "https://lab.example/news"


def index_html(slugs: list[str]) -> str:
    links = "".join(f'<li><a href="/news/{s}#top">{s}</a></li>' for s in slugs)
    return (
        "<html><body><nav><a href='/'>Home</a><a href='/careers'>Careers</a>"
        "<a href='https://other.example/news/x'>Elsewhere</a><a href='mailto:a@b'>Mail</a></nav>"
        f"<ul>{links}</ul></body></html>"
    )


def article_html(slug: str) -> str:
    body = f"<p>Today we are announcing {slug}, a new model with much better reasoning and coding abilities.</p>"
    body += "<p>It is available in the API and in our apps starting today for all paid plans worldwide.</p>"
    return (
        f"<html><head><title>{slug} launch</title>"
        '<meta property="article:published_time" content="2026-11-10T09:00:00Z"></head>'
        f"<body><nav>Menu</nav><article><h1>{slug} launch</h1>{body}</article></body></html>"
    )


def routes(slugs: list[str], fetched: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        if url == INDEX:
            return httpx.Response(200, text=index_html(slugs))
        slug = url.rsplit("/", 1)[-1]
        fetched.append(slug)
        return httpx.Response(200, text=article_html(slug))

    return mock_transport(handler)


CONFIG = {"index_urls": [INDEX], "link_pattern": r"/news/[^/]+$", "max_new_pages_per_run": 2}


def test_extract_links_absolute_dedup_no_fragments():
    html = '<a href="/a#x">1</a><a href="/a">2</a><a href="b">3</a><a href="javascript:void(0)">4</a>'
    assert extract_links(html, "https://lab.example/news/") == [
        "https://lab.example/a",
        "https://lab.example/news/b",
    ]


async def test_crawl_first_run_backfill_guard_and_second_run_diff():
    snaps = MemorySnapshots()
    fetched: list[str] = []
    conn = make_connector(CrawlConnector, CONFIG, transport=routes(["c", "b", "a"], fetched), snapshots=snaps)
    batches, items, cursor = await collect(conn, "articles")

    # First run: only max_new_pages_per_run fetched, but all links recorded as seen.
    assert len(batches) == 1
    assert fetched == ["c", "b"]
    assert [i.url for i in items] == ["https://lab.example/news/c", "https://lab.example/news/b"]
    seen = snaps.data[("articles", INDEX)]["links"]
    assert set(seen) == {f"https://lab.example/news/{s}" for s in "abc"}
    assert cursor["index"][INDEX]["last_links"] == 3

    # Second run: only the genuinely new link is fetched.
    fetched2: list[str] = []
    conn2 = make_connector(CrawlConnector, CONFIG, transport=routes(["d", "c", "b", "a"], fetched2), snapshots=snaps)
    _, items2, _ = await collect(conn2, "articles", cursor=cursor)
    assert fetched2 == ["d"]
    assert [i.external_id for i in items2] == ["https://lab.example/news/d"]
    assert items2[0].meta["backfill"] is False


async def test_crawl_over_cap_links_stay_unseen_until_next_run():
    snaps = MemorySnapshots()
    snaps.data[("articles", INDEX)] = {"links": ["https://lab.example/news/a"]}
    fetched: list[str] = []
    conn = make_connector(CrawlConnector, CONFIG, transport=routes(["d", "c", "b", "a"], fetched), snapshots=snaps)
    await collect(conn, "articles")
    assert fetched == ["d", "c"]
    fetched2: list[str] = []
    conn2 = make_connector(CrawlConnector, CONFIG, transport=routes(["d", "c", "b", "a"], fetched2), snapshots=snaps)
    await collect(conn2, "articles")
    assert fetched2 == ["b"]


async def test_crawl_normalize_article():
    conn = make_connector(CrawlConnector, CONFIG, transport=routes(["a"], []))
    _, items, _ = await collect(conn, "articles")
    item = items[0]
    assert item.kind == "article"
    assert item.title == "a launch"
    assert "new model" in (item.text or "")
    assert item.published_at == datetime(2026, 11, 10, tzinfo=timezone.utc)
    assert item.meta["index_url"] == INDEX and item.meta["backfill"] is True


async def test_crawl_skips_missing_article_and_marks_seen():
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == INDEX:
            return httpx.Response(200, text=index_html(["gone"]))
        return httpx.Response(404)

    snaps = MemorySnapshots()
    snaps.data[("articles", INDEX)] = {"links": []}
    conn = make_connector(CrawlConnector, CONFIG, transport=mock_transport(handler), snapshots=snaps)
    _, items, _ = await collect(conn, "articles")
    assert items == []
    assert snaps.data[("articles", INDEX)]["links"] == ["https://lab.example/news/gone"]


async def test_crawl4ai_missing_falls_back_to_trafilatura():
    conn = make_connector(CrawlConnector, {**CONFIG, "use_crawl4ai": True}, transport=routes(["a"], []))
    _, items, _ = await collect(conn, "articles")
    assert items and items[0].meta["extractor"] in ("trafilatura", "crawl4ai")


async def test_crawl_backfill_reads_sitemap_from_robots_for_older_articles():
    """A backfill reaches articles that rotated off the index via the robots.txt sitemap (index → child, gzip)."""
    import gzip

    from infra.connectors.sources.crawl import parse_sitemap

    child = ("<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>"
             "<url><loc>https://lab.example/news/old</loc><lastmod>2026-10-01</lastmod></url>"
             "<url><loc>https://lab.example/news/ancient</loc><lastmod>2025-01-01</lastmod></url>"
             "<url><loc>https://lab.example/careers/x</loc><lastmod>2026-11-01</lastmod></url></urlset>")
    gz = gzip.compress(child.encode())
    assert [loc for loc, _ in parse_sitemap(gz)[1]] == ["https://lab.example/news/old", "https://lab.example/news/ancient",
                                                       "https://lab.example/careers/x"]
    fetched: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nSitemap: https://lab.example/sitemap-index.xml\n")
        if url.endswith("/sitemap-index.xml"):
            return httpx.Response(200, text="<sitemapindex><sitemap><loc>https://lab.example/news-sitemap.xml.gz</loc></sitemap></sitemapindex>")
        if url.endswith("/news-sitemap.xml.gz"):
            return httpx.Response(200, content=gz)
        if url == INDEX:
            return httpx.Response(200, text=index_html(["new"]))
        fetched.append(url.rsplit("/", 1)[-1])
        return httpx.Response(200, text=article_html(url.rsplit("/", 1)[-1]))

    conn = make_connector(CrawlConnector, CONFIG, transport=mock_transport(handler), snapshots=MemorySnapshots())
    since = datetime(2026, 9, 1, tzinfo=timezone.utc)
    batches = [b async for b in conn.list_changes("articles", since=since, cursor={})]
    assert sorted(fetched) == ["new", "old"]  # out-of-window and non-article sitemap URLs are not fetched
    assert sorted(r.external_id.rsplit("/", 1)[-1] for b in batches for r in b.records) == ["new", "old"]
