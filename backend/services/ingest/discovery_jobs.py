"""Discovery source jobs (ARCHITECTURE §4.1b): fetch the lists, diff them into ``register_candidates``.

Each source is deterministic; the register agent decides. Fetchers are minimal HTTP readers (an httpx
``transport`` can be injected for tests):

* Epoch notable-models CSV → ``from_epoch_models``
* Hugging Face trending models → ``from_hf_trending``
* OpenRouter ``/api/v1/models`` (new providers) → ``from_openrouter_models``
* co-authors of registered people, from stored ``paper`` items → ``from_coauthors``
* contributor lists on stored card items (PDF text) → ``from_card_contributors``
* Form D → ``services.ingest.form_d.ingest_form_d`` (→ ``from_form_d``)
* handles mentioned / replied to / quoted by ≥2 tracked entities on X and Bluesky → ``mention_candidates``
* people, organisations and moves named in triaged items (LLM reader, verbatim-checked) → ``text_candidates``
"""

from __future__ import annotations

import csv
import io
import logging
import os
import re
from collections import Counter
from datetime import timedelta
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.kg_models import Identity, Node
from db.platform_models import Connection, SourceItem
from db.types import now
from db.workflow_models import ItemStage
from services.kg import discovery
from services.kg.resolve import norm

logger = logging.getLogger(__name__)

EPOCH_CSV = "https://epoch.ai/data/notable_ai_models.csv"
HF_TRENDING = "https://huggingface.co/api/models"
OPENROUTER_MODELS = "https://openrouter.ai/api/v1/models"
UA = "fundthesia/0.2 (discovery)"


async def _get(url: str, *, params: dict | None = None, transport: Any = None) -> httpx.Response:
    async with httpx.AsyncClient(timeout=60, transport=transport, follow_redirects=True,
                                 headers={"User-Agent": UA}) as c:
        r = await c.get(url, params=params)
        r.raise_for_status()
        return r


async def fetch_epoch_models(*, url: str = EPOCH_CSV, transport: Any = None, since_year: int | None = None
                             ) -> list[dict[str, Any]]:
    """Epoch AI notable-models CSV → rows with normalised keys ``model``, ``organization``,
    ``publication_date`` (other columns kept as-is)."""
    text = (await _get(url, transport=transport)).text
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        row = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        row["model"] = row.get("model") or row.get("Model") or row.get("System") or ""
        row["organization"] = row.get("organization") or row.get("Organization") or ""
        row["publication_date"] = row.get("publication_date") or row.get("Publication date") or ""
        if since_year and row["publication_date"][:4].isdigit() and int(row["publication_date"][:4]) < since_year:
            continue
        rows.append(row)
    return rows


async def fetch_hf_trending(*, limit: int = 50, transport: Any = None) -> list[dict[str, Any]]:
    r = await _get(HF_TRENDING, params={"sort": "trendingScore", "direction": "-1", "limit": str(limit)},
                   transport=transport)
    return list(r.json() or [])


async def fetch_openrouter_models(*, transport: Any = None) -> list[dict[str, Any]]:
    """OpenRouter's public model list (no key needed): ``[{id: "provider/model", name, created, ...}]``."""
    return list(((await _get(OPENROUTER_MODELS, transport=transport)).json() or {}).get("data") or [])


def known_providers(db: Session) -> set[str]:
    """Provider slugs we already track: lab names / aliases (normalised, spaces → dashes) and HF / OpenRouter
    handles linked to register entities."""
    out: set[str] = set()
    for n in db.execute(select(Node).where(Node.kind.in_(("lab", "org", "private_company")))).scalars():
        for name in [n.name, *((n.attrs or {}).get("aliases") or [])]:
            k = norm(str(name))
            out |= {k, k.replace(" ", "-"), k.replace(" ", "")}
        for k in ("openrouter", "hf_org", "openrouter_provider"):
            if (n.attrs or {}).get(k):
                out.add(str(n.attrs[k]).lower())
    for h in db.execute(select(Identity.handle).where(Identity.platform.in_(("hf", "openrouter")))).scalars():
        out.add(h.lower())
    return out


# ---------------------------------------------------------------------------
# Sources computed from data we already store
# ---------------------------------------------------------------------------


def coauthor_candidates(db: Session, *, days: int = 90) -> int:
    """Co-authors of registered people on in-window papers (``items.kind = paper``)."""
    people = {norm(n.name): n.id for n in db.execute(select(Node).where(Node.kind == "person",
                                                                        Node.redirect_to.is_(None))).scalars()}
    if not people:
        return 0
    since = now() - timedelta(days=days)
    by_person: dict[str, Counter] = {}
    paper_of: dict[tuple[str, str], str] = {}
    for it in db.execute(select(SourceItem).where(SourceItem.kind == "paper", SourceItem.first_seen_at >= since)
                         ).scalars():
        authors = [a for a in (it.authors or []) if a]
        tracked = [people[norm(a)] for a in authors if norm(a) in people]
        for pid in tracked:
            for a in authors:
                if norm(a) in people:
                    continue
                by_person.setdefault(pid, Counter())[a] += 1
                paper_of[(pid, a)] = it.title or it.external_id
    n = 0
    for pid, counter in by_person.items():
        n += discovery.from_coauthors(db, pid, [{"name": a, "papers": c, "paper": paper_of[(pid, a)]}
                                                for a, c in counter.items()])
    return n


def card_contributor_candidates(db: Session, *, days: int = 30) -> int:
    """Contributor lists on card items (connections tagged ``channel:cards``) fetched in the window."""
    from infra.outbox import contributor_names

    since = now() - timedelta(days=days)
    conns = {c.connection_id: (c.meta or {}).get("entity") for c in db.execute(select(Connection)).scalars()
             if "channel:cards" in (c.tags or [])}
    if not conns:
        return 0
    n = 0
    for it in db.execute(select(SourceItem).where(SourceItem.connection_id.in_(list(conns)),
                                                  SourceItem.first_seen_at >= since)).scalars():
        names = contributor_names(it.text or "")
        if names:
            n += discovery.from_card_contributors(db, conns[it.connection_id] or "", names, it.url or it.item_id)
    return n


# ---------------------------------------------------------------------------
# Mentions as discovery (review §8 #1): code counts, the register agent decides
# ---------------------------------------------------------------------------

SOCIAL_PLATFORMS = ("x", "bluesky")
# X handles: 1-15 word chars. Bluesky handles are domains (``name.bsky.social``). The look-behind skips e-mails.
_HANDLE_RE = {
    "x": re.compile(r"(?<![\w@./])@([A-Za-z0-9_]{1,15})(?![\w@])"),
    "bluesky": re.compile(r"(?<![\w@./])@([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9-]+)+)"),
}
_REL_KEYS = {"mentions": "mention", "in_reply_to_username": "reply", "reply_to_handle": "reply",
             "quoted_username": "quote", "quoted_handle": "quote"}


def _handle_of(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("username") or value.get("handle") or value.get("screen_name")
    if not isinstance(value, str):
        return None
    h = value.strip().lstrip("@").rstrip(".").lower()
    return h or None


def _structured_handles(blob: dict[str, Any]) -> list[tuple[str, str]]:
    """(handle, relation) pairs from connector meta / std (``mentions``, ``in_reply_to_username``, ``quoted_*``,
    X ``entities.mentions``)."""
    out: list[tuple[str, str]] = []
    for key, rel in _REL_KEYS.items():
        v = blob.get(key)
        for x in (v if isinstance(v, list) else [v]):
            if (h := _handle_of(x)):
                out.append((h, rel))
    for x in ((blob.get("entities") or {}).get("mentions") or []) if isinstance(blob.get("entities"), dict) else []:
        if (h := _handle_of(x)):
            out.append((h, "mention"))
    return out


def extract_handles(platform: str, text: str | None, meta: dict | None = None, std: dict | None = None
                    ) -> dict[str, str]:
    """Handles an item refers to → relation (``reply`` / ``quote`` win over a plain ``mention``)."""
    found: dict[str, str] = {}
    for blob in (meta or {}, std or {}):
        for h, rel in _structured_handles(blob):
            if found.get(h) in (None, "mention"):
                found[h] = rel
    rx = _HANDLE_RE.get(platform)
    for m in (rx.finditer(text or "") if rx else ()):
        found.setdefault(m.group(1).rstrip(".").lower(), "mention")
    return found


def _author_handle(it: SourceItem) -> str | None:
    meta = it.meta or {}
    return _handle_of(meta.get("username") or meta.get("handle") or ((it.authors or [None])[0]))


def mention_candidates(db: Session, *, days: int = 14, min_mentioners: int = 2, max_items: int = 5000) -> int:
    """Handles that ≥ ``min_mentioners`` distinct tracked entities mention, reply to or quote on X / Bluesky, and
    that are not a registered identity yet → ``identity`` candidates (the agent decides person vs lab)."""
    since = now() - timedelta(days=days)
    owner: dict[tuple[str, str], str] = {}
    for ident in db.execute(select(Identity).where(Identity.platform.in_(SOCIAL_PLATFORMS),
                                                   Identity.superseded_at.is_(None))).scalars():
        owner[(ident.platform, ident.handle.lstrip("@").lower())] = ident.node_id
    conn_entity = {c.connection_id: (c.meta or {}).get("entity") for c in db.execute(
        select(Connection).where(Connection.connector_type.in_(SOCIAL_PLATFORMS))).scalars()}
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    rows = db.execute(select(SourceItem).where(SourceItem.connector_type.in_(SOCIAL_PLATFORMS),
                                               SourceItem.first_seen_at >= since)
                      .order_by(SourceItem.first_seen_at.desc()).limit(max_items)).scalars()
    for it in rows:
        platform = it.connector_type
        author = _author_handle(it)
        entity = (owner.get((platform, author)) if author else None) or conn_entity.get(it.connection_id) \
            or next((e for e in (it.entities or []) if isinstance(e, str)), None)
        if not entity:
            continue  # only accounts we already track count as a vote
        for handle, rel in extract_handles(platform, it.text, it.meta, it.std).items():
            if handle == author or (platform, handle) in owner:
                continue
            row = seen.setdefault((platform, handle), {"entities": set(), "items": [], "relations": Counter()})
            row["relations"][rel] += 1
            if entity not in row["entities"] and len(row["items"]) < 10:
                row["items"].append({"url": it.url, "item_id": it.item_id, "entity": entity, "relation": rel,
                                     "quote": (it.text or "")[:280]})
            row["entities"].add(entity)
    n = 0
    for (platform, handle), row in seen.items():
        ents = sorted(row["entities"])
        if len(ents) < min_mentioners:
            continue
        if discovery.add_candidate(
                db, kind="identity", name=f"{platform}:@{handle}", source="mentions",
                evidence={"platform": platform, "handle": handle, "items": row["items"]},
                features={"mentioned_by": len(ents), "entities": ents, "platform": platform, "handle": handle,
                          "relations": dict(row["relations"]), "recent_output": len(ents)}):
            n += 1
    return n


# ---------------------------------------------------------------------------
# Discovery from text (review §7 #1): an LLM reads, code verifies the quotes, the register agent decides
# ---------------------------------------------------------------------------

TEXT_PROMPT = "discovery_mentions"
TEXT_STEP = "discovery.text"
TEXT_KINDS = ("post", "tweet", "article", "news", "paper", "release", "page_change")


class MentionedPerson(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=120)
    org: str | None = Field(default=None, max_length=120)
    role: str | None = Field(default=None, max_length=120)
    change: Literal["joined", "left", "founded", "none"] = "none"
    quote: str = Field(max_length=600)


class MentionedOrg(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=120)
    kind: Literal["lab", "startup", "other"] = "other"
    quote: str = Field(max_length=600)


class DiscoveryMentions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    people: list[MentionedPerson] = Field(default_factory=list, max_length=20)
    orgs: list[MentionedOrg] = Field(default_factory=list, max_length=20)


def _text_max_items() -> int:
    try:
        return max(0, int(os.getenv("DISCOVERY_TEXT_MAX_ITEMS", "50")))
    except ValueError:
        return 50


def _default_pack(db: Session) -> str:
    try:
        from services.workspaces.runtime import resolve
        return resolve(db).default_pack
    except Exception:  # noqa: BLE001
        return "frontier"


def text_items(db: Session, *, days: int = 7, limit: int = 50, version: int = 1,
               fallback_kinds: tuple[str, ...] | None = None) -> list[SourceItem]:
    """Recent items whose story passed triage (live ledger), newest first, not yet read at this prompt version.
    With ``fallback_kinds`` (off by default), recent items of those kinds are used when no story passed triage."""
    from db.insight_models import StoryItem

    since = now() - timedelta(days=days)
    done = set(db.execute(select(ItemStage.unit_id).where(
        ItemStage.unit_kind == "item", ItemStage.step == TEXT_STEP, ItemStage.version >= version)).scalars())
    kept = select(ItemStage.unit_id).where(ItemStage.unit_kind == "story", ItemStage.step == "insights.triage",
                                           ItemStage.status == "done", ItemStage.namespace.like("live:%"),
                                           ItemStage.updated_at >= since)
    q = (select(SourceItem).join(StoryItem, StoryItem.item_id == SourceItem.item_id)
         .where(StoryItem.story_id.in_(kept), SourceItem.text.is_not(None))
         .order_by(SourceItem.first_seen_at.desc().nullslast()))
    rows = [it for it in db.execute(q.limit(limit * 4)).scalars().unique() if it.item_id not in done]
    if not rows and fallback_kinds:
        q = (select(SourceItem).where(SourceItem.kind.in_(fallback_kinds), SourceItem.text.is_not(None),
                                      SourceItem.first_seen_at >= since)
             .order_by(SourceItem.first_seen_at.desc()))
        rows = [it for it in db.execute(q.limit(limit * 4)).scalars() if it.item_id not in done]
    out, ids = [], set()
    for it in rows:
        if it.item_id not in ids:
            ids.add(it.item_id)
            out.append(it)
    return out[:limit]


def _named_in(name: str, quote: str) -> bool:
    """The quote must actually name the person / org (last token for people, full name for orgs)."""
    q = f" {norm(quote)} "
    n = norm(name)
    return bool(n) and (f" {n} " in q or f" {n.split()[-1]} " in q)


def text_candidates_from(db: Session, item: dict[str, Any], out: DiscoveryMentions) -> dict[str, int]:
    """Verify each quote verbatim in the item text (dropping the rest), then add candidates with quote + URL."""
    from services.kg.register import find_by_name
    from services.verify.quotes import is_verbatim

    text, url, entity = item["text"], item["url"], item.get("entity")
    stats = {"people": 0, "orgs": 0, "dropped": 0}
    for p in out.people:
        name = " ".join(p.name.split())
        if len(name.split()) < 2 or not is_verbatim(p.quote, text, min_len=8) or not _named_in(name, p.quote):
            stats["dropped"] += 1
            continue
        ev = {"url": url, "quote": p.quote, "item_id": item["item_id"], "org": p.org, "role": p.role,
              "change": p.change}
        feats = {"text_change": p.change, "org": p.org, "role": p.role,
                 **({"talent_move": True} if p.change != "none" else {})}
        if discovery.add_candidate(db, kind="person", name=name, source="text_mentions", evidence=ev,
                                   linked_entity=entity, features=feats):
            stats["people"] += 1
    for o in out.orgs:
        name = " ".join(o.name.split())
        if o.kind == "other":
            continue
        if not name or not is_verbatim(o.quote, text, min_len=8) or not _named_in(name, o.quote):
            stats["dropped"] += 1
            continue
        if find_by_name(db, name):  # registered under any kind (lab, org, private_company …)
            continue
        if discovery.add_candidate(db, kind="lab", name=name, source="text_mentions", linked_entity=entity,
                                   evidence={"url": url, "quote": o.quote, "item_id": item["item_id"],
                                             "org_kind": o.kind},
                                   features={"org_kind": o.kind}):
            stats["orgs"] += 1
    return stats


def _mark_read(db: Session, pack: str, item_id: str, version: int, res: Any) -> None:
    from services.llm.types import Abstain

    abstained = isinstance(res, Abstain)
    row = db.execute(select(ItemStage).where(ItemStage.unit_kind == "item", ItemStage.unit_id == item_id,
                                             ItemStage.step == TEXT_STEP)).scalars().first()
    if row is None:
        row = ItemStage(namespace=f"discovery:{pack}", unit_kind="item", unit_id=item_id, step=TEXT_STEP)
        db.add(row)
    row.version, row.status, row.updated_at = version, "abstained" if abstained else "done", now()
    row.cost_usd = 0.0 if abstained else (res.cost_usd or 0.0)
    row.drop_reason = res.reason if abstained else None
    row.attempts = (row.attempts or 0) + 1


async def text_candidates(*, db_factory: Any = None, pack: str | None = None, max_items: int | None = None,
                          days: int = 7, fallback_kinds: tuple[str, ...] | None = None) -> dict[str, Any]:
    """LLM discovery over triaged items: cheap ``triage``-class profile, capped items per run, no-op unless the
    LLM gateway is live. Each item is read at most once per prompt version (``item_stages`` step
    ``discovery.text``)."""
    from services.config.store import ConfigNotFound, ConfigView
    from services.llm import gateway
    from services.llm.prompts import parse as parse_prompt
    from services.llm.types import Abstain

    if gateway.mode() != "live":
        return {"skipped": f"llm_mode={gateway.mode()}"}
    cap = _text_max_items() if max_items is None else max_items
    if cap <= 0:
        return {"skipped": "max_items=0"}
    if db_factory is None:
        from db.base import SessionLocal
        db_factory = SessionLocal
    with db_factory() as db:
        pack = pack or _default_pack(db)
        try:
            prompt = parse_prompt(ConfigView(db=db, pack=pack).body("prompt", TEXT_PROMPT))
        except ConfigNotFound:
            return {"skipped": f"prompt {TEXT_PROMPT} not configured for pack {pack}"}
        conn_entity = {c.connection_id: (c.meta or {}).get("entity") for c in db.execute(select(Connection)).scalars()}
        items = [{"item_id": it.item_id, "url": it.url or it.canonical_url or "", "title": it.title or "",
                  "text": (it.text or "")[:6000], "kind": it.kind,
                  "entity": next((e for e in (it.entities or []) if isinstance(e, str)), None)
                  or conn_entity.get(it.connection_id)}
                 for it in text_items(db, days=days, limit=cap, version=prompt.version, fallback_kinds=fallback_kinds)]
    stats: dict[str, Any] = {"items": 0, "people": 0, "orgs": 0, "dropped": 0, "abstained": 0, "cost_usd": 0.0}
    for item in items:
        res = await gateway.call("triage", prompt, {"item": {k: item[k] for k in ("title", "url", "kind", "text")}},
                                 schema=DiscoveryMentions,
                                 ref={"workflow": f"{pack}/discovery", "step": TEXT_STEP, "unit": item["item_id"]})
        with db_factory() as db:
            if isinstance(res, Abstain):
                stats["abstained"] += 1
                if res.reason in ("budget_skip", "budget_hold", "cache_miss"):
                    break  # out of budget: stop the run, the item stays unread
                if res.reason not in ("schema", "truncated", "policy"):
                    continue  # transient (provider error): retry next run
            else:
                stats["cost_usd"] += res.cost_usd or 0.0
                for k, v in text_candidates_from(db, item, res.parsed).items():
                    stats[k] += v
            _mark_read(db, pack, item["item_id"], prompt.version, res)
            db.commit()
        stats["items"] += 1
    stats["cost_usd"] = round(stats["cost_usd"], 6)
    return stats


# ---------------------------------------------------------------------------
# The job
# ---------------------------------------------------------------------------

SOURCES = ("epoch", "hf_trending", "openrouter", "coauthors", "card_contributors", "form_d", "mentions",
           "text_mentions")


async def run_discovery(sources: tuple[str, ...] | list[str] = SOURCES, *, transport: Any = None,
                        db_factory: Any = None) -> dict[str, Any]:
    """Run the discovery sources; one failing source is reported and the rest still run. ``text_mentions`` is the
    one LLM source (capped, no-op unless the LLM gateway is live)."""
    from db.base import SessionLocal

    db_factory = db_factory or SessionLocal
    out: dict[str, Any] = {}
    for src in sources:
        try:
            if src == "form_d":
                from services.ingest.form_d import ingest_form_d

                out[src] = (await ingest_form_d(transport=transport, db_factory=db_factory))["candidates"]
                continue
            if src == "text_mentions":
                out[src] = await text_candidates(db_factory=db_factory)
                with db_factory() as db:
                    discovery.expire_stale(db)
                    db.commit()
                continue
            fetched: Any = None
            if src == "epoch":
                fetched = await fetch_epoch_models(transport=transport)
            elif src == "hf_trending":
                fetched = await fetch_hf_trending(transport=transport)
            elif src == "openrouter":
                fetched = await fetch_openrouter_models(transport=transport)
            with db_factory() as db:
                if src == "epoch":
                    out[src] = discovery.from_epoch_models(db, fetched)
                elif src == "hf_trending":
                    out[src] = discovery.from_hf_trending(db, fetched)
                elif src == "openrouter":
                    out[src] = discovery.from_openrouter_models(db, fetched, known_providers(db))
                elif src == "coauthors":
                    out[src] = coauthor_candidates(db)
                elif src == "card_contributors":
                    out[src] = card_contributor_candidates(db)
                elif src == "mentions":
                    out[src] = mention_candidates(db)
                else:
                    out[src] = {"error": "unknown source"}
                discovery.expire_stale(db)
                db.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("discovery source %s failed: %s", src, exc)
            out[src] = {"error": f"{type(exc).__name__}: {exc}"[:300]}
    return out
