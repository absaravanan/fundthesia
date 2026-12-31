"""Crawl index pages of sites without RSS (e.g. a lab's /news page).

Each run fetches the configured index pages, extracts article links, diffs
them against the link set seen last time (a Snapshot per index URL) and
fetches + extracts only the new pages (trafilatura, or crawl4ai if enabled
and installed). Linked PDFs (model and system cards are usually PDFs, often on
a CDN host) are extracted with pdfminer; ``pdf_any_domain`` lets them through
the same-domain filter.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorError,
    ConnectorSpec,
    ErrorClass,
    Item,
    RateLimit,
    RawRecord,
    Snapshot,
    SourceConnector,
    StreamSpec,
    WindowCoverage,
    as_list,
    parse_datetime,
)
from infra.connectors.pdf import extract_pdf, is_pdf
from infra.connectors.registry import register

logger = logging.getLogger(__name__)

# Bound on the remembered link set per index page (links that rotate off the
# index stay remembered for a while so they are not re-fetched).
MAX_SEEN_LINKS = 2000
# Sitemap backfill bounds: nested sitemap files read per site, and article fetches per backfill.
MAX_SITEMAP_FILES = 40
DEFAULT_MAX_BACKFILL_PAGES = 200


def parse_sitemap(content: bytes) -> tuple[list[str], list[tuple[str, datetime | None]]]:
    """(child sitemap URLs, [(page URL, lastmod)]) from a sitemap or sitemap index; gzip is unpacked."""
    import gzip

    import lxml.etree

    if content[:2] == b"\x1f\x8b":
        try:
            content = gzip.decompress(content)
        except OSError:
            return [], []
    try:
        root = lxml.etree.fromstring(content, parser=lxml.etree.XMLParser(recover=True, resolve_entities=False))
    except lxml.etree.XMLSyntaxError:
        return [], []
    if root is None:
        return [], []

    def text(el, name):
        found = [c for c in el if isinstance(c.tag, str) and c.tag.rsplit("}", 1)[-1] == name]
        return (found[0].text or "").strip() if found else ""

    kind = root.tag.rsplit("}", 1)[-1] if isinstance(root.tag, str) else ""
    entries = [el for el in root if isinstance(el.tag, str)]
    if kind == "sitemapindex":
        return [text(e, "loc") for e in entries if text(e, "loc")], []
    return [], [(text(e, "loc"), parse_datetime(text(e, "lastmod") or None)) for e in entries if text(e, "loc")]


def _host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def extract_links(html: str | bytes, base_url: str) -> list[str]:
    """All <a href> links, absolute, without fragments, deduped in page order."""
    import lxml.html

    if not html:
        return []
    try:
        doc = lxml.html.fromstring(html)
    except Exception:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for el in doc.iter("a"):
        href = (el.get("href") or "").strip()
        if not href or href.startswith(("mailto:", "javascript:", "tel:", "#")):
            continue
        url, _ = urldefrag(urljoin(base_url, href))
        if urlparse(url).scheme not in ("http", "https"):
            continue
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def extract_article(html: str | bytes, url: str | None = None) -> dict[str, Any]:
    """Main text + metadata with trafilatura; falls back to lxml text."""
    text_html = html.decode("utf-8", errors="replace") if isinstance(html, (bytes, bytearray)) else html
    data: dict[str, Any] = {}
    try:
        import trafilatura

        raw = trafilatura.extract(
            text_html, url=url, output_format="json", with_metadata=True, include_comments=False,
            date_extraction_params={"extensive_search": False}
        )
        if raw:
            data = json.loads(raw)
    except Exception as exc:  # extraction must never break the sync
        logger.debug("trafilatura failed for %s: %s", url, exc)
    if not data.get("text"):
        try:
            import lxml.html

            doc = lxml.html.fromstring(text_html)
            for bad in doc.xpath("//script|//style|//noscript"):
                bad.drop_tree()
            title = doc.findtext(".//title")
            data = {**data, "text": " ".join(doc.text_content().split()), "title": data.get("title") or title}
        except Exception:
            pass
    return {
        "title": (data.get("title") or "").strip() or None,
        "text": data.get("text"),
        "published": data.get("date"),
        "author": data.get("author"),
        "description": data.get("description") or data.get("excerpt"),
        "site_name": data.get("sitename") or data.get("hostname"),
        "extractor": "trafilatura",
    }


@register
class CrawlConnector(SourceConnector):
    spec = ConnectorSpec(
        type="crawl",
        name="Web crawl (index pages)",
        category=Category.WEB,
        description=(
            "For sites without RSS: watches index pages (e.g. /news), detects new article links "
            "and extracts title, date and main text from each new page."
        ),
        config_schema={
            "type": "object",
            "required": ["index_urls"],
            "properties": {
                "index_urls": {
                    "type": "array",
                    "items": {"type": "string", "format": "uri"},
                    "title": "Index page URLs",
                    "description": "Pages that list articles, e.g. https://www.anthropic.com/news. One per line.",
                },
                "link_pattern": {
                    "type": "string",
                    "title": "Article link pattern",
                    "description": "Optional regex an article URL must match, e.g. ^https://www\\.anthropic\\.com/news/.+",
                    "default": "",
                },
                "same_domain_only": {
                    "type": "boolean",
                    "title": "Same domain only",
                    "description": "Ignore links pointing to other domains than the index page.",
                    "default": True,
                },
                "max_new_pages_per_run": {
                    "type": "integer",
                    "title": "Max new pages per run",
                    "description": (
                        "Cap on article fetches per index page per run (also the first-run backfill limit). During a "
                        "backfill, articles dated before the window are dropped, and an index page with new links left "
                        "unfetched whose fetched articles are all newer than the window start is reported as "
                        "window_covered: false."
                    ),
                    "default": 20,
                    "minimum": 1,
                },
                "sitemap_urls": {
                    "type": "array",
                    "items": {"type": "string", "format": "uri"},
                    "title": "Sitemap URLs",
                    "description": (
                        "Used only during a backfill, to reach articles that have rotated off the index page. Leave "
                        "empty to use the sitemaps listed in the site's robots.txt. Article links must still pass the "
                        "link pattern; pages whose lastmod is before the window start are skipped."
                    ),
                    "default": [],
                },
                "max_backfill_pages": {
                    "type": "integer",
                    "title": "Max backfill pages",
                    "description": "Cap on article fetches per index page during a backfill (sitemap articles included).",
                    "default": DEFAULT_MAX_BACKFILL_PAGES,
                    "minimum": 1,
                },
                "pdf_any_domain": {
                    "type": "boolean",
                    "title": "PDFs from any domain",
                    "description": "Follow linked PDFs on other hosts too (system cards often live on a CDN).",
                    "default": True,
                },
                "max_pdf_pages": {
                    "type": "integer",
                    "title": "Max PDF pages",
                    "description": "Pages extracted per PDF; longer documents are truncated and flagged.",
                    "default": 200,
                    "minimum": 1,
                },
                "use_crawl4ai": {
                    "type": "boolean",
                    "title": "Use crawl4ai",
                    "description": "Render pages with crawl4ai (headless browser) when installed; falls back to trafilatura.",
                    "default": False,
                },
            },
        },
        streams=(
            StreamSpec(
                name="articles",
                description="New articles linked from the index pages",
                sync_mode="snapshot_diff",
                cursor_field="links",
                item_kind="article",
            ),
        ),
        cursor="snapshot",
        default_cron="0 * * * *",
        rate_limit=RateLimit(1, 1, "A", "Polite default for crawling publisher sites"),
        status="stable",
        supports_backfill=False,
        icon="globe",
    )

    # -- helpers ------------------------------------------------------------
    def __init__(self, config, secrets, ctx):
        super().__init__(config, secrets, ctx)
        if getattr(ctx.http, 'respect_robots', None) is not None:
            ctx.http.respect_robots = True

    def _link_filter(self, index_url: str):
        pattern = (self.config.get("link_pattern") or "").strip()
        regex = re.compile(pattern) if pattern else None
        same_domain = self.config.get("same_domain_only", True)
        index_host = _host(index_url)
        index_clean = urldefrag(index_url)[0].rstrip("/")

        pdf_any = self.config.get("pdf_any_domain", True)

        def keep(url: str) -> bool:
            if url.rstrip("/") == index_clean:
                return False
            pdf_link = urlparse(url).path.lower().endswith(".pdf")
            if same_domain and _host(url) != index_host and not (pdf_any and pdf_link):
                return False
            if regex and not regex.search(url):
                return False
            return True

        return keep

    async def _fetch_article(self, url: str) -> dict[str, Any] | None:
        if self.config.get("use_crawl4ai") and not urlparse(url).path.lower().endswith(".pdf"):
            data = await self._fetch_crawl4ai(url)
            if data is not None:
                return data
        try:
            res = await self.ctx.http.get(url)
        except ConnectorError as exc:
            if exc.error_class in (ErrorClass.NOT_FOUND, ErrorClass.PERMANENT):
                logger.info("crawl: skipping %s (%s)", url, exc)
                return None
            raise
        if is_pdf(res.content, res.headers.get("content-type"), res.url or url):
            try:
                pages = int(self.config.get("max_pdf_pages") or 200)
                return await asyncio.to_thread(extract_pdf, res.content, max_pages=pages)
            except ValueError as exc:
                logger.info("crawl: unreadable PDF %s (%s)", url, exc)
                return None
        return extract_article(res.content, res.url or url)

    async def _fetch_crawl4ai(self, url: str) -> dict[str, Any] | None:
        try:
            from crawl4ai import AsyncWebCrawler  # optional dependency
        except ImportError:
            return None
        try:
            async with AsyncWebCrawler() as crawler:
                result = await crawler.arun(url=url)
            if not getattr(result, "success", True):
                return None
            html = getattr(result, "html", None) or ""
            base = extract_article(html, url) if html else {}
            meta = getattr(result, "metadata", None) or {}
            markdown = getattr(result, "markdown", None)
            text = str(getattr(markdown, "raw_markdown", None) or markdown or "") or base.get("text")
            return {
                **base,
                "title": base.get("title") or meta.get("title"),
                "text": text,
                "description": base.get("description") or meta.get("description"),
                "extractor": "crawl4ai",
            }
        except Exception as exc:
            logger.warning("crawl4ai failed for %s, falling back to trafilatura: %s", url, exc)
            return None

    # -- sitemap backfill -----------------------------------------------------
    async def _sitemap_links(self, index_url: str, since: datetime, keep) -> list[str]:
        """Article URLs from the site's sitemaps that pass ``keep`` and were modified inside the window, newest first.

        Pages without a lastmod are kept (after the dated ones); the fetched article's own date still decides."""
        roots = [u for u in as_list(self.config.get("sitemap_urls")) if u]
        if not roots:
            origin = f"{urlparse(index_url).scheme}://{urlparse(index_url).netloc}"
            try:
                robots = await self.ctx.http.get(f"{origin}/robots.txt")
                roots = [line.split(":", 1)[1].strip() for line in robots.text.splitlines()
                         if line.lower().startswith("sitemap:")]
            except Exception as exc:  # noqa: BLE001 - no robots.txt means no sitemap backfill
                logger.info("crawl: no robots.txt sitemap for %s: %s", origin, exc)
            roots = roots or [f"{origin}/sitemap.xml"]
        queue, read, dated, undated = list(roots), 0, [], []
        index_path = urlparse(index_url).path.rstrip("/")
        while queue and read < MAX_SITEMAP_FILES:
            url = queue.pop(0)
            read += 1
            try:
                res = await self.ctx.http.get(url)
            except Exception as exc:  # noqa: BLE001 - one bad sitemap file should not stop the backfill
                logger.info("crawl: sitemap %s unavailable: %s", url, exc)
                continue
            children, pages = parse_sitemap(res.content)
            # Prefer child sitemaps whose name mentions the index section (e.g. /news), then the rest.
            hint = index_path.rsplit("/", 1)[-1].lower()
            queue.extend(sorted(children, key=lambda c: (hint not in c.lower()) if hint else 0))
            for loc, lastmod in pages:
                if not keep(loc):
                    continue
                if lastmod is None:
                    undated.append(loc)
                elif lastmod >= since:
                    dated.append((lastmod, loc))
        dated.sort(reverse=True)
        return list(dict.fromkeys([loc for _, loc in dated] + undated))

    # -- read path ------------------------------------------------------------
    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        state: dict[str, Any] = dict(cursor.get("index") or {})
        limit = int(self.config.get("max_new_pages_per_run") or 20)
        if since is not None:
            limit = max(limit, int(self.config.get("max_backfill_pages") or DEFAULT_MAX_BACKFILL_PAGES))
        cov = WindowCoverage(since)
        for index_url in as_list(self.config.get("index_urls")):
            entry = dict(state.get(index_url) or {})
            res = await self.ctx.http.get(index_url)
            keep = self._link_filter(index_url)
            links = [u for u in extract_links(res.content, res.url or index_url) if keep(u)]
            if since is not None:
                # Backfill: the index only lists recent articles; the sitemap reaches the rest of the window.
                links = list(dict.fromkeys(links + await self._sitemap_links(index_url, since, keep)))

            previous = await self.ctx.snapshots.get(stream, index_url)
            first_run = previous is None
            prev_links: list[str] = list((previous or {}).get("links") or [])
            prev_set = set(prev_links)
            new_links = [u for u in links if u not in prev_set]

            records: list[RawRecord] = []
            fetched: list[str] = []
            dates: list[datetime | None] = []
            for url in new_links[:limit]:
                article = await self._fetch_article(url)
                if article or not self.ctx.historical_scope:
                    fetched.append(url)  # historical failures remain retryable
                if not article:
                    continue
                published = parse_datetime(article.get("published"))
                dates.append(published)
                if not cov.in_window(published):
                    continue  # dated before the backfill window: seen, not ingested
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=url,
                        payload={"url": url, "index_url": index_url, "first_run": first_run, **article},
                    )
                )

            # Index pages carry no dates: the window is covered only if every new link was fetched
            # or a fetched article already reaches back to ``since``.
            cov.observe(index_url, dates, more=len(new_links) > len(fetched))
            if self.ctx.historical_scope and len(new_links) > len(fetched):
                cov.mark_uncovered(index_url)
            if first_run and not self.ctx.historical_scope:
                # Backfill guard: everything on the index now counts as seen.
                seen_now = links
            else:
                # Unfetched new links (over the cap) stay unseen for the next run.
                seen_now = [u for u in links if u in prev_set or u in fetched]
            merged = list(dict.fromkeys(seen_now + prev_links))[:MAX_SEEN_LINKS]

            entry.update({"last_links": len(links), "last_new": len(new_links), "checked_at": self.ctx.now.isoformat()})
            state[index_url] = entry
            yield ChangeBatch(
                records=records,
                cursor={"index": dict(state)},
                snapshots=[Snapshot(key=index_url, content={"links": merged}, stream=stream)],
                stats=cov.stats(),
            )

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        return [
            Item(
                kind="article",
                external_id=record.external_id,
                title=p.get("title"),
                url=p.get("url"),
                text=p.get("text"),
                authors=[a.strip() for a in (p.get("author") or "").split(";") if a.strip()],
                published_at=parse_datetime(p.get("published")),
                meta={
                    "index_url": p.get("index_url"),
                    "description": p.get("description"),
                    "site_name": p.get("site_name"),
                    "extractor": p.get("extractor"),
                    "backfill": bool(p.get("first_run")),
                    "format": "pdf" if p.get("extractor") == "pdfminer" else "html",
                    **({"page_count": p.get("page_count"), "truncated": p.get("truncated")} if p.get("extractor") == "pdfminer" else {}),
                },
            )
        ]
