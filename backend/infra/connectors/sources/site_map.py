"""``site_map`` stream (ARCHITECTURE §4.1a): weekly URL inventory per lab domain, diffed for new sections.

1. robots.txt (shared cache) — disallow rules and sitemaps.
2. sitemap.xml and nested sitemaps; without one, a bounded same-host crawl (depth 2, ≤ max_pages, HTML only).
3. Snapshot the inventory; diff against last run's copy.
4. Classify **new path prefixes** with rules (index / job board / leader page / card) → ``site_section``
   records that land in the register agent's inbox as channel candidates; unclassified prefixes are flagged.

First run stores the baseline silently.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

from lxml import etree
from lxml import html as lhtml

from infra.connectors import robots
from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorSpec,
    Item,
    RateLimit,
    RawRecord,
    Snapshot,
    SourceConnector,
    StreamSpec,
    as_list,
)
from infra.connectors.registry import register

RULES: list[tuple[str, str]] = [
    (r"^/(news|blog|research|posts|updates|engineering|index)(/|$)", "index"),
    (r"^/(careers|jobs|join|join-us|work-with-us)(/|$)", "jobs"),
    (r"^/(team|about|people|leadership|company)(/|$)", "leaders"),
    (r"(system-?card|model-?card|card).*\.pdf$|^/(cards|system-cards|model-cards)(/|$)", "cards"),
    (r"^/(pricing|api/pricing)(/|$)", "pricing"),
    (r"^/(changelog|release-notes|releases|docs/changelog)(/|$)", "changelog"),
]
JOB_HOSTS = ("greenhouse.io", "ashbyhq.com", "lever.co", "workable.com")


def prefix_of(path: str, depth: int = 1) -> str:
    parts = [p for p in path.split("/") if p]
    if not parts:
        return "/"
    if parts[-1].lower().endswith(".pdf") and len(parts) <= depth:
        return "/" + "/".join(parts)
    return "/" + "/".join(parts[:depth])


def classify(url: str) -> str:
    p = urlsplit(url)
    if any(h in p.netloc for h in JOB_HOSTS):
        return "jobs"
    for pattern, label in RULES:
        if re.search(pattern, p.path, re.IGNORECASE):
            return label
    return "unclassified"


def parse_sitemap(xml: bytes) -> tuple[list[str], list[str]]:
    """Returns (urls, nested_sitemaps)."""
    try:
        root = etree.fromstring(xml)
    except etree.XMLSyntaxError:
        return [], []
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [e.text.strip() for e in root.findall(".//s:loc", ns) if e.text]
    if not locs:  # namespace-less sitemaps
        locs = [e.text.strip() for e in root.iter() if isinstance(e.tag, str) and e.tag.endswith("loc") and e.text]
    if root.tag.endswith("sitemapindex"):
        return [], locs
    return locs, []


@register
class SiteMapConnector(SourceConnector):
    spec = ConnectorSpec(
        type="site_map",
        name="Site map (new sections)",
        category=Category.WEB,
        description="Weekly URL inventory per domain from robots.txt + sitemaps (or a bounded crawl); emits new "
                    "path prefixes, classified as index / jobs / leaders / cards / pricing / changelog.",
        config_schema={
            "type": "object",
            "required": ["domains"],
            "properties": {
                "domains": {"type": "array", "items": {"type": "string"}, "title": "Domains (https://host)"},
                "max_pages": {"type": "integer", "default": 300},
                "max_depth": {"type": "integer", "default": 2},
                "prefix_depth": {"type": "integer", "default": 1},
            },
        },
        streams=(StreamSpec(name="sections", description="New path prefixes", sync_mode="snapshot_diff",
                            item_kind="site_section"),),
        cursor="snapshot",
        default_cron="0 4 * * 1",
        rate_limit=RateLimit(1, 1, "A", "Polite; a sitemap diff costs a few requests a week"),
        status="stable",
        icon="sitemap",
    )

    def __init__(self, config, secrets, ctx):
        super().__init__(config, secrets, ctx)
        if getattr(ctx.http, "respect_robots", None) is not None:
            ctx.http.respect_robots = True

    async def _inventory(self, domain: str) -> list[str]:
        base = domain if domain.startswith("http") else f"https://{domain}"
        host = urlsplit(base).netloc
        entry = await robots.entry(self.ctx.http, base)
        queue = list(entry.sitemaps) or [urljoin(base, "/sitemap.xml")]
        urls: list[str] = []
        seen_maps: set[str] = set()
        max_pages = int(self.config.get("max_pages", 300))
        while queue and len(seen_maps) < 50:
            sm = queue.pop(0)
            if sm in seen_maps:
                continue
            seen_maps.add(sm)
            try:
                res = await self.ctx.http.get(sm, allow_status=(404, 410, 403))
            except Exception:  # noqa: BLE001
                continue
            if res.status_code >= 400:
                continue
            found, nested = parse_sitemap(res.content)
            urls.extend(u for u in found if urlsplit(u).netloc.endswith(host.split(":")[0].removeprefix("www.")))
            queue.extend(nested)
        if not urls:
            urls = await self._bounded_crawl(base, max_pages=max_pages, max_depth=int(self.config.get("max_depth", 2)))
        return sorted(set(urls))[: max_pages * 20]

    async def _bounded_crawl(self, base: str, *, max_pages: int, max_depth: int) -> list[str]:
        host = urlsplit(base).netloc
        frontier, seen, out = [(base, 0)], set(), []
        while frontier and len(seen) < max_pages:
            url, depth = frontier.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                res = await self.ctx.http.get(url, allow_status=(404, 410, 403))
            except Exception:  # noqa: BLE001
                continue
            if res.status_code >= 400 or "html" not in res.headers.get("content-type", "text/html"):
                continue
            out.append(url)
            if depth >= max_depth:
                continue
            try:
                doc = lhtml.fromstring(res.content)
            except Exception:  # noqa: BLE001
                continue
            for href in doc.xpath("//a/@href"):
                nxt = urljoin(url, href).split("#")[0]
                if urlsplit(nxt).netloc == host and nxt not in seen:
                    frontier.append((nxt, depth + 1))
        return out

    async def list_changes(self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
                           ) -> AsyncIterator[ChangeBatch]:
        depth = int(self.config.get("prefix_depth", 1))
        for domain in as_list(self.config.get("domains")):
            urls = await self._inventory(domain)
            prefixes: dict[str, str] = {}
            for u in urls:
                pref = prefix_of(urlsplit(u).path, depth)
                prefixes.setdefault(pref, u)
            previous = await self.ctx.snapshots.get(stream, domain)
            content = {"prefixes": sorted(prefixes), "count": len(urls)}
            records: list[RawRecord] = []
            if isinstance(previous, dict) and "prefixes" in previous:
                old = set(previous["prefixes"])
                for pref in sorted(set(prefixes) - old):
                    example = prefixes[pref]
                    records.append(RawRecord(stream=stream, external_id=f"{domain}:{pref}", payload={
                        "domain": domain, "prefix": pref, "example_url": example, "classification": classify(example),
                        "detected_at": self.ctx.now.isoformat(), "inventory_size": len(urls)}))
            yield ChangeBatch(records=records, cursor={"checked_at": self.ctx.now.isoformat()},
                              snapshots=[Snapshot(key=domain, content=content, stream=stream)])

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        return [Item(kind="site_section", external_id=record.external_id,
                     title=f"New section on {p['domain']}: {p['prefix']} ({p['classification']})",
                     url=p.get("example_url"), meta={"domain": p["domain"], "prefix": p["prefix"],
                                                     "classification": p["classification"],
                                                     "available_at": p.get("detected_at")})]
