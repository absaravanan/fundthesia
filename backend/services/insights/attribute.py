"""Attribute items to registered entities (generic: works for any pack's register).

Signals, strongest first: the connection's channel entity (a lab's own blog) → identity handles in the item
(author / URL / @mentions) → names and aliases in title and text (word-boundary match, longest first).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.kg_models import Identity, Node
from db.platform_models import Connection, SourceItem

MIN_ALIAS = 3


@dataclass
class EntityIndex:
    names: list[tuple[re.Pattern, str]]
    handles: dict[tuple[str, str], str]

    def match_text(self, text: str) -> list[str]:
        hits = []
        for rx, nid in self.names:
            if rx.search(text):
                hits.append(nid)
        return list(dict.fromkeys(hits))


def build_index(db: Session, kinds: Iterable[str] = ("lab", "person", "private_company", "org", "issuer")) -> EntityIndex:
    pairs: list[tuple[str, str]] = []
    for n in db.execute(select(Node).where(Node.kind.in_(tuple(kinds)), Node.redirect_to.is_(None))).scalars():
        for name in [n.name, *(n.attrs or {}).get("aliases", [])]:
            name = re.sub(r"\s*\(.*?\)", "", name or "").strip()
            if len(name) >= MIN_ALIAS:
                pairs.append((name, n.id))
    pairs.sort(key=lambda p: -len(p[0]))
    names = [(re.compile(rf"(?<![\w-]){re.escape(nm)}(?![\w-])", re.IGNORECASE if len(nm) > 4 else 0), nid)
             for nm, nid in pairs]
    handles = {(i.platform, i.handle.lower()): i.node_id
               for i in db.execute(select(Identity).where(Identity.superseded_at.is_(None))).scalars()}
    return EntityIndex(names=names, handles=handles)


_MENTION = re.compile(r"@([A-Za-z0-9_]{2,30})")
_GH = re.compile(r"github\.com/([A-Za-z0-9-]+)")
_HF = re.compile(r"huggingface\.co/([A-Za-z0-9-]+)")


def attribute(item: SourceItem, idx: EntityIndex, channel_entity: str | None = None) -> list[str]:
    ents: list[str] = []
    if channel_entity and channel_entity.startswith(("lab:", "person:", "org:")) and channel_entity != "org:frontier_sources":
        from services.kg.paper_authors import attributable
        if attributable(item, channel_entity):  # a name search returns namesakes: papers need a resolved author
            ents.append(channel_entity)
    blob = " ".join(filter(None, [item.title, (item.text or "")[:6000]]))
    for a in item.authors or []:
        nid = idx.handles.get(("x", str(a).lstrip("@").lower())) or idx.handles.get(("github", str(a).lower()))
        if nid:
            ents.append(nid)
    for m in _MENTION.finditer(blob):
        nid = idx.handles.get(("x", m.group(1).lower()))
        if nid:
            ents.append(nid)
    for rx, plat in ((_GH, "github"), (_HF, "hf")):
        for m in rx.finditer((item.url or "") + " " + blob):
            nid = idx.handles.get((plat, m.group(1).lower()))
            if nid:
                ents.append(nid)
    ents += idx.match_text(blob)
    return list(dict.fromkeys(ents))



def channel_entities(db: Session, connection_ids: Iterable[str]) -> dict[str, str | None]:
    ids = list(set(connection_ids))
    if not ids:
        return {}
    rows = db.execute(select(Connection.connection_id, Connection.meta).where(Connection.connection_id.in_(ids)))
    return {cid: (meta or {}).get("entity") for cid, meta in rows}


def attribute_items(db: Session, items: list[SourceItem]) -> dict[str, list[str]]:
    idx = build_index(db)
    chans = channel_entities(db, [i.connection_id for i in items])
    out: dict[str, Any] = {}
    for it in items:
        ents = attribute(it, idx, chans.get(it.connection_id))
        it.entities = ents
        out[it.item_id] = ents
    db.flush()
    return out
