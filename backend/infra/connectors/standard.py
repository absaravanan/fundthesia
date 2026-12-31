"""Standard models per data family (OpenBB TET), so providers are swappable (HARNESS §3.1).

Each connector's ``normalize`` yields generic ``Item`` rows; :func:`to_standard` maps an item
into its family model, stored on ``items.std`` / ``items.std_kind``. :func:`available_at`
computes the earliest time a replay may see an item.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
from typing import Any

from pydantic import BaseModel, Field

from infra.connectors.base import Item, parse_datetime


class _Std(BaseModel):
    model_config = {"extra": "allow"}


class PriceBar(_Std):
    ticker: str
    date: str
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float
    adj_close: float | None = None
    volume: float | None = None
    provider: str | None = None


class Filing(_Std):
    cik: str | None = None
    company: str | None = None
    form: str
    accession: str
    filed_at: str | None = None
    period: str | None = None
    url: str | None = None


class FilingItem(_Std):
    accession: str
    item: str
    text: str = ""


class Holding13F(_Std):
    filer_cik: str
    accession: str
    filed_at: str
    period: str
    cusip: str
    issuer: str
    value_usd: float
    shares: float
    put_call: str | None = None


class Fundamental(_Std):
    cik: str
    concept: str
    period_end: str
    value: float
    unit: str | None = None
    accession: str
    filed_at: str


class NewsItem(_Std):
    title: str
    url: str | None = None
    outlet: str | None = None
    published_at: str | None = None


class Post(_Std):
    platform: str
    author: str | None = None
    text: str = ""
    url: str | None = None
    published_at: str | None = None


class Paper(_Std):
    title: str
    authors: list[str] = Field(default_factory=list)
    arxiv_id: str | None = None
    doi: str | None = None
    published_at: str | None = None


class Repo(_Std):
    full_name: str
    event: str | None = None  # release | repo | contributor
    url: str | None = None


class JobPosting(_Std):
    org: str | None = None
    title: str
    team: str | None = None
    location: str | None = None
    status: str = "posted"  # posted | removed


class PageChange(_Std):
    url: str
    added: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    trivial: bool = False


class Person(_Std):
    name: str
    handle: str | None = None
    platform: str | None = None
    company: str | None = None
    bio: str | None = None


class Org(_Std):
    name: str
    platform: str | None = None
    url: str | None = None


class HubArtifact(_Std):
    """A model, dataset or Space on a model hub (Hugging Face)."""

    repo_id: str
    artifact: str  # model | dataset | space
    author: str | None = None
    url: str | None = None
    created_at: str | None = None
    pipeline_tag: str | None = None
    likes: int | None = None
    downloads: int | None = None
    tags: list[str] = Field(default_factory=list)


class ProfileChange(_Std):
    """A watched field changed on a person or org profile (GitHub, S2, OpenAlex, Crunchbase …)."""

    platform: str
    subject: str
    changed_fields: list[str] = Field(default_factory=list)
    changes: dict[str, Any] = Field(default_factory=dict)


class FundingRound(_Std):
    org: str
    org_name: str | None = None
    round_id: str | None = None
    investment_type: str | None = None
    money_raised_usd: float | None = None
    announced_on: str | None = None
    lead_investors: list[str] = Field(default_factory=list)


class SiteSection(_Std):
    domain: str
    prefix: str
    classification: str
    url: str | None = None


class RepoStats(_Std):
    full_name: str
    date: str
    stars: int | None = None
    forks: int | None = None
    open_issues: int | None = None
    watchers: int | None = None


class ContributorStats(_Std):
    repo: str
    date: str | None = None
    window_days: int | None = None
    contributors: list[dict[str, Any]] = Field(default_factory=list)


KIND_MAP = {
    "price_bar": "PriceBar", "filing": "Filing", "filing_item": "FilingItem", "holding_13f": "Holding13F",
    "fundamental": "Fundamental", "news": "NewsItem", "article": "NewsItem", "post": "Post", "tweet": "Post",
    "video": "Post", "paper": "Paper", "release": "Repo", "repo": "Repo", "contributor": "Repo",
    "job_posted": "JobPosting", "job_removed": "JobPosting", "page_change": "PageChange",
    # people and orgs
    "profile": "Person", "github_profile": "Person", "scholar_author": "Person", "openalex_author": "Person",
    "author_candidate": "Person", "org": "Org",
    # hub artifacts (were wrongly mapped to Org)
    "model": "HubArtifact", "dataset": "HubArtifact", "space": "HubArtifact",
    # changes and stats
    "profile_change": "ProfileChange", "org_change": "ProfileChange", "funding_round": "FundingRound",
    "site_section": "SiteSection", "repo_stats": "RepoStats", "contributor_stats": "ContributorStats",
}
# Kinds that deliberately have no family model (generic database rows).
UNMAPPED_KINDS = {"record"}
MODELS = {c.__name__: c for c in (PriceBar, Filing, FilingItem, Holding13F, Fundamental, NewsItem, Post, Paper, Repo,
                                   JobPosting, PageChange, Person, Org, HubArtifact, ProfileChange, FundingRound,
                                   SiteSection, RepoStats, ContributorStats)}


def _iso(dt: Any) -> str | None:
    d = parse_datetime(dt) if not isinstance(dt, datetime) else dt
    return d.isoformat() if d else None


def _first(m: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if m.get(k) not in (None, ""):
            return m[k]
    return None


def _int(v: Any) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def to_standard(connector_type: str, item: Item) -> tuple[str | None, dict[str, Any] | None]:
    name = KIND_MAP.get(item.kind)
    if name is None:
        return None, None
    m = dict(item.meta or {})
    pub = _iso(item.published_at)
    try:
        obj = _build(name, connector_type, item, m, pub)
    except Exception:  # noqa: BLE001 - a family mismatch must not drop the item
        return name, None
    return name, obj.model_dump(mode="json", exclude_none=True)


def _build(name: str, connector_type: str, item: Item, m: dict[str, Any], pub: str | None) -> _Std:
    if name == "PriceBar":
        return PriceBar(**{k: m.get(k) for k in ("ticker", "date", "open", "high", "low", "close", "adj_close",
                                                 "volume")}, provider=m.get("provider"))
    if name == "Filing":
        return Filing(cik=str(m.get("cik") or "") or None, company=(item.authors or [None])[0],
                      form=str(m.get("form") or m.get("form_type") or "?"),
                      accession=str(m.get("accession") or item.external_id), filed_at=pub,
                      period=m.get("report_date") or m.get("period"), url=item.url)
    if name == "FilingItem":
        return FilingItem(accession=str(_first(m, "accession", "accession_no") or item.external_id.split("#")[0]),
                          item=str(_first(m, "item", "item_no", "section") or "?"), text=item.text or "",
                          **{k: m[k] for k in ("form", "cik", "company") if m.get(k)})
    if name == "Holding13F":
        return Holding13F(filer_cik=str(_first(m, "filer_cik", "cik")), accession=str(m.get("accession") or
                                                                                   item.external_id),
                          filed_at=str(_first(m, "filed_at", "filing_date") or pub), period=str(
                              _first(m, "period", "report_date", "period_of_report")),
                          cusip=str(m.get("cusip")), issuer=str(_first(m, "issuer", "name_of_issuer") or item.title),
                          value_usd=float(_first(m, "value_usd", "value")), shares=float(
                              _first(m, "shares", "ssh_prnamt", "sshPrnamt")), put_call=m.get("put_call"))
    if name == "Fundamental":
        return Fundamental(cik=str(m.get("cik")), concept=str(m.get("concept")),
                           period_end=str(_first(m, "period_end", "end")), value=float(_first(m, "value", "val")),
                           unit=m.get("unit"), accession=str(_first(m, "accession", "accn")),
                           filed_at=str(_first(m, "filed_at", "filed") or pub))
    if name == "NewsItem":
        return NewsItem(title=item.title or "", url=item.url, outlet=m.get("domain") or m.get("source"),
                        published_at=pub)
    if name == "Post":
        return Post(platform=connector_type, author=(item.authors or [None])[0], text=item.text or "",
                    url=item.url, published_at=pub)
    if name == "Paper":
        return Paper(title=item.title or "", authors=item.authors or [], arxiv_id=m.get("arxiv_id"),
                     doi=m.get("doi"), published_at=pub)
    if name == "Repo":
        return Repo(full_name=m.get("repo") or m.get("full_name") or item.title or "", event=item.kind, url=item.url)
    if name == "JobPosting":
        return JobPosting(org=m.get("org") or m.get("board"), title=item.title or "", team=m.get("team")
                          or m.get("department"), location=m.get("location"),
                          status="removed" if item.kind == "job_removed" else "posted")
    if name == "PageChange":
        return PageChange(url=item.url or "", added=m.get("added") or [], removed=m.get("removed") or [],
                          trivial=bool(m.get("trivial")))
    if name == "Person":
        person_name = _first(m, "name", "display_name") or (item.title or "").split(" (")[0].removeprefix(
            "GitHub @")
        return Person(name=person_name or "", handle=_first(m, "login", "handle", "author_id", "authorId",
                                                            "openalex_id"),
                      platform=m.get("platform") or connector_type, company=m.get("company"), bio=m.get("bio"))
    if name == "HubArtifact":
        return HubArtifact(repo_id=item.title or item.external_id, artifact=item.kind, author=m.get("author"),
                           url=item.url, created_at=pub, pipeline_tag=m.get("pipeline_tag"), likes=_int(m.get("likes")),
                           downloads=_int(m.get("downloads")), tags=list(m.get("tags") or []))
    if name == "ProfileChange":
        changes = m.get("changes") or {}
        return ProfileChange(platform=m.get("platform") or connector_type,
                             subject=str(_first(m, "login", "org", "author_id", "authorId", "openalex_id", "handle")
                                         or item.external_id),
                             changed_fields=list(m.get("changed_fields") or (changes.keys() if isinstance(changes, dict)
                                                                             else [])),
                             changes=changes if isinstance(changes, dict) else {"value": changes})
    if name == "FundingRound":
        leads = m.get("lead_investors") or []
        return FundingRound(org=str(m.get("org") or ""), org_name=m.get("org_name"),
                            round_id=_first(m, "round_uuid", "round_id"), investment_type=m.get("investment_type"),
                            money_raised_usd=m.get("money_raised_usd"), announced_on=_first(m, "announced_on") or pub,
                            lead_investors=[str(x) for x in leads] if isinstance(leads, list) else [str(leads)])
    if name == "SiteSection":
        return SiteSection(domain=m["domain"], prefix=m["prefix"], classification=m.get("classification") or
                           "unclassified", url=item.url)
    if name == "RepoStats":
        return RepoStats(full_name=str(m.get("full_name") or item.title or ""), date=str(m.get("date") or pub),
                         stars=_int(m.get("stargazers_count")), forks=_int(m.get("forks")),
                         open_issues=_int(m.get("open_issues")), watchers=_int(m.get("watchers")))
    if name == "ContributorStats":
        return ContributorStats(repo=str(m.get("repo") or ""), date=m.get("date"), window_days=_int(m.get("window_days")),
                                contributors=list(m.get("contributors") or []))
    return MODELS[name](**{"name": item.title or "", **{k: v for k, v in m.items() if isinstance(k, str)}})


# Session closes (UTC) for price availability: a bar is visible after its session closes.
SESSION_CLOSE_UTC = {"": time(21, 0), ".HK": time(8, 0), ".T": time(6, 0), ".KS": time(6, 30), ".DE": time(15, 30),
                     ".SS": time(7, 0), ".SZ": time(7, 0)}


def session_close(ticker: str, d: datetime) -> datetime:
    suffix = next((s for s in SESSION_CLOSE_UTC if s and ticker.upper().endswith(s.upper())), "")
    return datetime.combine(d.date(), SESSION_CLOSE_UTC[suffix], tzinfo=timezone.utc)


def available_at(item: Item, first_seen: datetime, *, backfill_since: datetime | None = None) -> datetime | None:
    """Earliest time a replay may see the item.

    * explicit ``meta.available_at`` (connectors that know better: filings' accepted time, 13F filing date);
    * price bars: the session close of their date;
    * otherwise ``published_at``, clamped to ``first_seen`` (a source cannot be visible before we could fetch it
      live, unless it is a backfill of something already public — then the claimed date stands);
    * undated items → None (excluded from replays).

    ``backfill_since`` marks a backfill insert: a public date inside ``[backfill_since, first_seen]`` stands, so
    history fetched today keeps its own dates. Outside a backfill, or for a date outside that window, the clamp holds.
    """
    m = item.meta or {}
    public = parse_datetime(m.get("filed_at") or m.get("accepted_at") or m.get("available_at"))
    if public is None and item.kind == "price_bar" and m.get("date"):
        d = parse_datetime(m["date"])
        public = session_close(str(m.get("ticker") or ""), d) if d else None
    public = public or item.published_at
    if public is not None and public.tzinfo is None:
        public = public.replace(tzinfo=timezone.utc)
    first_seen = first_seen if first_seen.tzinfo else first_seen.replace(tzinfo=timezone.utc)
    if public is not None and backfill_since is not None:
        since = backfill_since if backfill_since.tzinfo else backfill_since.replace(tzinfo=timezone.utc)
        if since <= public <= first_seen:
            return public
    # Operational eligibility cannot precede observation; a future date is not clamped backwards.
    return max(public, first_seen) if public is not None else first_seen
