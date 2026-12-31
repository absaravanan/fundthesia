"""Card-cohort attrition (REVIEW_V4 I2): parse contributor lists from model / system card items (text or
PDF-extracted text on the source item), record ``attrs.card_contributor_of`` on registered people, diff consecutive
cards per lab and emit ``talent_move`` drafts with ``subtype = silent_departure``. A candidate is confirmed (status
``caveated``) when a second signal exists: a new affiliation elsewhere, or the lab affiliation ended, as of the date."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from db.kg_models import Node
from db.platform_models import SourceItem
from services.features import operators as op
from services.insights.products._common import emit_insight, put_evidence

HEADING = re.compile(r"^\s*(?:#+\s*)?(?:core\s+|key\s+)?(contributors|contributor list|authors|acknowledg(?:e)?ments|"
                     r"core team|research team|team)\b\s*:?\s*(.*)$", re.I)
OTHER_HEADING = re.compile(r"^\s*(?:#+\s*\S|(?:\d+(?:\.\d+)*\.?\s+)?[A-Z][A-Za-z ]{2,40}:\s*$|[A-Z][A-Z &]{3,40}$)")
NAME = re.compile(r"^(?:[A-Z]\.|[A-Z][a-zA-Z'’\-]+)(?:\s+(?:[A-Z]\.|[A-Z][a-zA-Z'’\-]+|de|van|von|der|da|del|le|la)){1,3}$")
NOISE = re.compile(r"[\d*†‡§¶#⁰¹²³⁴⁵⁶⁷⁸⁹]+|\([^)]*\)|\[[^\]]*\]")
SPLIT = re.compile(r"\s*(?:,|;|•|·|\band\b|\s{3,}|\t)\s*")
STOP = {"Contributors", "Authors", "Acknowledgements", "Acknowledgments", "Team", "Core", "Lead", "Leads"}


def parse_contributors(text: str) -> list[str]:
    """Names listed under a contributors / authors heading. Deterministic and conservative: a token is a name only if
    it looks like 2–4 capitalised words; anything else is dropped."""
    names: list[str] = []
    in_section, blanks = False, 0
    for line in (text or "").splitlines():
        m = HEADING.match(line)
        if m and len(line.strip()) < 120:
            in_section, blanks = True, 0
            rest = m.group(2)
            if rest:
                names += _names(rest)
            continue
        if not in_section:
            continue
        if not line.strip():
            blanks += 1
            if blanks >= 2:
                in_section = False
            continue
        blanks = 0
        if OTHER_HEADING.match(line) and not _names(line):
            in_section = False
            continue
        names += _names(line)
    return list(dict.fromkeys(names))


def _names(line: str) -> list[str]:
    out = []
    for tok in SPLIT.split(NOISE.sub(" ", line.strip().lstrip("-*•· "))):
        tok = re.sub(r"\s+", " ", tok).strip(" .:-")
        if tok and len(tok) <= 40 and NAME.match(tok) and not set(tok.split()) & STOP:
            out.append(tok)
    return out


def norm(name: str) -> str:
    return "name:" + re.sub(r"[^a-z]+", "_", name.lower()).strip("_")


def card_items(db: Session, lab: str, as_of: datetime) -> list[SourceItem]:
    rows = db.execute(select(SourceItem).where(
        SourceItem.entities.contains([lab]), SourceItem.available_at <= as_of,
        or_(SourceItem.title.ilike("%card%"), SourceItem.url.ilike("%card%"),
            SourceItem.meta["channel_type"].astext == "cards"))
        .order_by(SourceItem.available_at, SourceItem.item_id)).scalars().all()
    return list(rows)


def ingest_cards(db: Session, lab: str, as_of: datetime) -> list[dict[str, Any]]:
    """Parse each card once (cached on ``item.meta.card_contributors``); link registered people."""
    cards = []
    for item in card_items(db, lab, as_of):
        meta = dict(item.meta or {})
        if "card_contributors" not in meta:
            meta["card_contributors"] = parse_contributors(meta.get("pdf_text") or item.text or "")
            item.meta = meta
        card_id = f"{lab}/{item.item_id}"
        people = []
        for name in meta["card_contributors"]:
            node = next(iter(_find_person(db, name)), None)
            if node is not None:
                attrs = dict(node.attrs or {})
                if card_id not in (attrs.get("card_contributor_of") or []):
                    attrs["card_contributor_of"] = [*(attrs.get("card_contributor_of") or []), card_id]
                    node.attrs = attrs
                people.append({"key": node.id, "name": name})
            else:
                people.append({"key": norm(name), "name": name})
        cards.append({"card": card_id, "item_id": item.item_id, "title": item.title, "at": item.available_at,
                      "people": people})
    db.flush()
    return [c for c in cards if c["people"]]


def _find_person(db: Session, name: str) -> list[Node]:
    from services.kg.register import find_by_name

    return find_by_name(db, name, kinds=["person"])


def second_signal(db: Session, person: str, lab: str, since: datetime, as_of: datetime) -> str | None:
    """New affiliation elsewhere since the card, or the lab affiliation no longer current as of the date."""
    from services.kg.register import affiliations_as_of, members_as_of

    if not person.startswith("person:"):
        return None
    for a in affiliations_as_of(db, person, as_of):
        if a.org_id != lab and a.valid_from and a.valid_from >= since:
            return f"new affiliation: {a.org_id}"
    was = any(a.person_id == person for a in members_as_of(db, lab, since))
    still = any(a.person_id == person for a in members_as_of(db, lab, as_of))
    return "lab affiliation ended" if was and not still else None


def attrition(db: Session, lab: str, as_of: datetime) -> list[dict[str, Any]]:
    cards = ingest_cards(db, lab, as_of)
    pairs = []
    for a, b in zip(cards, cards[1:]):
        d = op.cohort_diff([p["key"] for p in a["people"]], [p["key"] for p in b["people"]])
        names = {p["key"]: p["name"] for p in a["people"]}
        absent = [{"key": k, "name": names[k], "second_signal": second_signal(db, k, lab, a["at"], as_of)}
                  for k in d["absent"]]
        pairs.append({"lab": lab, "from_card": a["card"], "to_card": b["card"], "from_title": a["title"],
                      "to_title": b["title"], "from_at": a["at"].isoformat(), "to_at": b["at"].isoformat(),
                      "cohort": d["cohort"], "absent": absent, "attrition": d["attrition"],
                      "confirmed": sum(1 for x in absent if x["second_signal"]), "_to_at": b["at"],
                      "_items": (a["item_id"], b["item_id"])})
    return pairs


def run(db: Session, lab: str, as_of: datetime, *, min_absent: int = 2, min_share: float = 0.1) -> list[str]:
    """Emit one ``talent_move`` (subtype silent_departure) draft per consecutive card pair over the bar."""
    created = []
    for p in attrition(db, lab, as_of):
        n = len(p["absent"])
        if n < min_absent or (p["attrition"] or 0) < min_share:
            continue
        from services.evidence import store as evidence

        ev_items = [evidence.put(db, kind="tool_result", producer="code:card_cohort", source_item_id=i,
                                 value={"card_item": i, "contributors": "parsed list"}).id for i in p["_items"]]
        ev = put_evidence(db, producer="code:card_cohort", available_at=p["_to_at"], inputs=ev_items,
                          value={k: v for k, v in p.items() if not k.startswith("_")})
        claim = (f"{n} of {p['cohort']} contributors to {p['from_title'] or p['from_card']} are absent from "
                 f"{p['to_title'] or p['to_card']}; {p['confirmed']} show a second signal.")
        people = [x["key"] for x in p["absent"] if x["key"].startswith("person:")]
        ins, new = emit_insight(
            db, key=(lab, p["from_card"], p["to_card"]), type="talent_move", claim=claim, entities=[lab, *people],
            available_at=max(p["_to_at"], as_of) if p["confirmed"] else p["_to_at"],
            evidence_ids=[ev, *ev_items], status="caveated" if p["confirmed"] else "draft",
            tier="medium" if p["confirmed"] >= 2 else "low",
            features={"subtype": "silent_departure", "cohort": p["cohort"], "absent": p["absent"],
                      "attrition": p["attrition"], "confirmed": p["confirmed"]},
            data_limitations=["contributor lists parsed from card text; names not in the register are unresolved"])
        if new:
            created.append(ins.id)
    return created
