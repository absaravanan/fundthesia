"""Shared robots.txt cache for every crawler (ARCHITECTURE §4.1a): disallow rules, crawl-delay, sitemaps.

Cached per host for 24 h in-process. A missing or unreadable robots.txt allows everything (RFC 9309).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

TTL_S = 24 * 3600


@dataclass
class RobotsEntry:
    parser: RobotFileParser
    fetched_at: float
    sitemaps: list[str] = field(default_factory=list)


_CACHE: dict[str, RobotsEntry] = {}


def _host(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def parse(host: str, text: str) -> RobotsEntry:
    rp = RobotFileParser()
    rp.set_url(f"{host}/robots.txt")
    rp.parse(text.splitlines())
    return RobotsEntry(parser=rp, fetched_at=time.time(), sitemaps=list(rp.site_maps() or []))


async def entry(http, url: str) -> RobotsEntry:
    host = _host(url)
    e = _CACHE.get(host)
    if e is not None and time.time() - e.fetched_at < TTL_S:
        return e
    text = ""
    try:
        res = await http.request("GET", f"{host}/robots.txt", allow_status=(401, 403, 404, 410), _skip_robots=True)
        if res.status_code < 400:
            text = res.text
    except Exception:  # noqa: BLE001 - unreachable robots.txt: allow
        text = ""
    e = parse(host, text)
    _CACHE[host] = e
    return e


async def allowed(http, url: str, user_agent: str) -> bool:
    e = await entry(http, url)
    return e.parser.can_fetch(user_agent, url)


async def crawl_delay(http, url: str, user_agent: str) -> float | None:
    e = await entry(http, url)
    d = e.parser.crawl_delay(user_agent)
    return float(d) if d else None


def clear() -> None:
    _CACHE.clear()
