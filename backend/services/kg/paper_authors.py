"""Entity resolution for paper authors: does this arXiv author string refer to the registered person?

An arXiv channel for a person searches by name (``au:"Mark Chen"``), so it returns every Mark Chen. Before the
channel's person is attributed to a paper, the matching author on that paper is resolved against the register with
the same Fellegi–Sunter model as person-to-person resolution (``services.kg.resolve.score``):

* **name**: first and last name levels against the registered name (the author string that matches best);
* **org**: tracked labs named in that author's arXiv affiliation, in the title, abstract or comment (lab names and
  aliases, e.g. "Nemotron" → NVIDIA Research), or the lab of a co-author who is a registered person;
* **co-authors**: the paper's other authors against the person's known co-authors.

``same`` attributes the paper to the person; ``queue`` (a plausible but unconfirmed match, or an ambiguous surname
such as Chen, which never auto-merges) and ``drop`` do not. The decision and its evidence are stored on the item
(``meta.author_resolution``) so the attribution is explainable and re-runnable. Deterministic, no model call; the
queued middle band is what an LLM adjudicator or a human would look at.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from rapidfuzz.distance import JaroWinkler
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.kg_models import Node
from db.platform_models import Connection, SourceItem
from services.kg import resolve

VERSION = "fs-paper/v2"


def _best_author(person: str, authors: list[str]) -> str | None:
    target = resolve.norm(person)
    tf, tl = resolve.split_name(person)
    best, score = None, 0.0
    for a in authors:
        af, al = resolve.split_name(a)
        if al != tl:
            # "Zhilin Yang" vs registered "Yang Zhilin": accept the swapped order, a common romanisation case.
            if not (af == tl and al == tf):
                continue
        fa, ft = (al, tf) if (af == tl and al == tf) else (af, tf)
        if not (fa == ft or JaroWinkler.similarity(fa, ft) >= 0.88 or (fa[:1] == ft[:1] and min(len(fa), len(ft)) == 1)):
            continue  # same surname, different first name: another person, not a candidate
        s = JaroWinkler.similarity(resolve.norm(a), target)
        if s > score:
            best, score = a, s
    return best


def lab_patterns(db: Session) -> list[tuple[re.Pattern, str]]:
    """Lab names and aliases as case-sensitive proper nouns. A trailing hyphen still matches ("DeepSeek-V4.1"), and
    case matters so the word "minimax" is not the lab MiniMax."""
    out = []
    for n in db.execute(select(Node).where(Node.kind == "lab", Node.redirect_to.is_(None))).scalars():
        for name in [n.name, *(n.attrs or {}).get("aliases", [])]:
            name = re.sub(r"\s*\(.*?\)", "", name or "").strip()
            if len(name) >= 3:
                out.append((re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])"), n.id))
    return out


def _labs_in(text: str, patterns: list[tuple[re.Pattern, str]]) -> set[str]:
    return {nid for rx, nid in patterns if rx.search(text or "")}


def resolve_item(item: SourceItem, person: resolve.PersonRecord, *, patterns: list[tuple[re.Pattern, str]],
                 registered_by_name: dict[str, resolve.PersonRecord]) -> dict[str, Any]:
    author = _best_author(person.name, item.authors or [])
    if author is None:
        return {"version": VERSION, "person": person.id, "decision": "drop", "reason": "no matching author name"}
    meta = item.meta or {}
    aff = (meta.get("affiliations") or {}).get(author, "")
    text = " ".join(filter(None, [aff, item.title, item.text, meta.get("comment")]))
    orgs = _labs_in(text, patterns)
    others = [a for a in item.authors or [] if a != author]
    for a in others:  # a registered co-author lends their lab
        reg = registered_by_name.get(resolve.norm(a))
        if reg is not None:
            orgs |= reg.orgs
    af, al = resolve.split_name(author)
    swapped = (af, al) == (person.last, person.first) and af != al
    mention = resolve.PersonRecord(id=f"paper:{item.item_id}", name=f"{al} {af}" if swapped else author, orgs=orgs,
                                   coauthors={resolve.norm(a) for a in others})
    p = resolve.score(person, mention)
    evidence = [*p.evidence, {"comparison": "name_order", "swapped": True}] if swapped else p.evidence
    return {"version": VERSION, "person": person.id, "author": author, "decision": p.decision,
            "probability": p.probability, "orgs_found": sorted(orgs), "evidence": evidence}


def resolve_items(db: Session, items: list[SourceItem], *, force: bool = False) -> Counter:
    """Resolve arXiv papers that came from a person's channel. Writes ``meta.author_resolution``."""
    papers = [i for i in items if i.connector_type == "arxiv"]
    if not papers:
        return Counter()
    conns = {cid: (m or {}).get("entity") for cid, m in db.execute(
        select(Connection.connection_id, Connection.meta).where(
            Connection.connection_id.in_({i.connection_id for i in papers})))}
    records = {r.id: r for r in resolve.records_from_db(db)}
    by_name = {resolve.norm(r.name): r for r in records.values()}
    patterns = lab_patterns(db)
    out: Counter = Counter()
    for it in papers:
        pid = conns.get(it.connection_id)
        if not (pid and pid.startswith("person:")) or pid not in records:
            continue
        prior = (it.meta or {}).get("author_resolution")
        if prior and prior.get("version") == VERSION and prior.get("person") == pid and not force:
            out[prior["decision"]] += 1
            continue
        res = resolve_item(it, records[pid], patterns=patterns, registered_by_name=by_name)
        it.meta = {**(it.meta or {}), "author_resolution": res}
        out[res["decision"]] += 1
    db.flush()
    return out


def attributable(item: SourceItem, channel_entity: str | None) -> bool:
    """A person's arXiv channel only attributes papers whose author resolved as ``same``."""
    if item.connector_type != "arxiv" or not (channel_entity or "").startswith("person:"):
        return True
    res = (item.meta or {}).get("author_resolution") or {}
    return res.get("person") == channel_entity and res.get("decision") == "same"
