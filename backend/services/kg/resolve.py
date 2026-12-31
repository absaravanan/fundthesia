"""Entity resolution for people (ARCHITECTURE §4.1): declared links → S2 authorId → Fellegi–Sunter proposals.

Order:
1. **Strong anchors**: a shared numeric platform id, ORCID, Semantic Scholar ``authorId`` or a declared
   link (GitHub ``blog``/``twitter_username``, personal site) → same, applied immediately.
2. **Fellegi–Sunter score** (name, org, co-authors, handles) with hand-set m/u priors; Splink with the same
   priors when the ``er`` extra is installed (``splink_model.py``). Every proposal carries its evidence.
3. **Decision**: high score and an unambiguous name → same; otherwise the pair queues for the register
   agent's ``judge`` tool (M5). Romanised Chinese and very common surnames never auto-merge without a
   strong anchor or a cross-family second opinion.

Judgements are applied transitively and a pair is never asked twice; ``not_same`` blocks a merge for good.
Merges are redirects (``register.merge``); splits are manual.
"""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz.distance import JaroWinkler
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.kg_models import Affiliation, Identity, Node, ResolutionJudgement
from db.types import new_id
from services.kg import register

AMBIGUOUS_SURNAMES = {
    # romanised Chinese (top ~40) and very common global surnames
    "wang", "li", "zhang", "liu", "chen", "yang", "huang", "zhao", "wu", "zhou", "xu", "sun", "ma", "zhu", "hu",
    "guo", "he", "lin", "gao", "luo", "zheng", "liang", "xie", "song", "tang", "han", "feng", "deng", "cao", "peng",
    "zeng", "xiao", "tian", "dong", "pan", "yuan", "cai", "jiang", "yu", "du", "ye", "cheng", "wei", "lu",
    "kim", "lee", "park", "choi", "nguyen", "tran", "smith", "johnson", "brown", "jones", "garcia", "singh", "kumar",
    "patel", "sharma", "gupta", "shah",
}
NICKNAMES = {"chris": "christopher", "mike": "michael", "dan": "daniel", "dave": "david", "alex": "alexander",
             "sam": "samuel", "tom": "thomas", "ben": "benjamin", "jim": "james", "bill": "william",
             "will": "william", "rob": "robert", "bob": "robert", "nick": "nicholas", "matt": "matthew",
             "jon": "jonathan", "andy": "andrew", "joe": "joseph", "greg": "gregory", "kate": "katherine",
             "liz": "elizabeth", "jen": "jennifer", "ilya": "ilya"}
STRONG_PLATFORMS = ("orcid", "s2", "openalex")
NUMERIC_PLATFORMS = ("github", "x", "bluesky", "hf")

# Fellegi–Sunter priors: (m, u) per comparison level
PRIORS = {
    "first_exact": (0.85, 0.02), "first_close": (0.10, 0.03), "first_initial": (0.04, 0.10), "first_diff": (0.01, 0.85),
    "last_exact": (0.95, 0.01), "last_diff": (0.05, 0.99),
    "org_overlap": (0.70, 0.05), "org_none": (0.30, 0.95),
    "coauthor_overlap": (0.50, 0.005), "coauthor_none": (0.50, 0.995),
    "handle_equal": (0.60, 0.0001), "handle_conflict": (0.02, 0.30), "handle_none": (0.38, 0.6999),
}
PRIOR_MATCH = 0.01
AUTO_SAME = 0.98
QUEUE = 0.50


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join("".join(ch if ch.isalnum() or ch == " " else " " for ch in s).split())


def split_name(name: str) -> tuple[str, str]:
    parts = norm(name).split()
    if not parts:
        return "", ""
    if len(parts) == 1:
        return "", parts[0]
    first = parts[0]
    return NICKNAMES.get(first, first), parts[-1]


@dataclass
class PersonRecord:
    id: str
    name: str
    orgs: set[str] = field(default_factory=set)
    coauthors: set[str] = field(default_factory=set)
    handles: dict[str, str] = field(default_factory=dict)  # platform → handle or numeric id
    strong: dict[str, str] = field(default_factory=dict)  # orcid / s2 / openalex / numeric ids
    declared: set[str] = field(default_factory=set)  # handles this person declares (site links etc.)

    @property
    def first(self) -> str:
        return split_name(self.name)[0]

    @property
    def last(self) -> str:
        return split_name(self.name)[1]

    @property
    def ambiguous(self) -> bool:
        return self.last in AMBIGUOUS_SURNAMES


@dataclass
class Proposal:
    a: str
    b: str
    weight: float
    probability: float
    evidence: list[dict[str, Any]]
    anchor: str | None = None
    decision: str = "queue"  # same | queue | drop


def _w(level: str) -> float:
    m, u = PRIORS[level]
    return math.log2(m / u)


def strong_anchor(a: PersonRecord, b: PersonRecord) -> str | None:
    for k, v in a.strong.items():
        if v and b.strong.get(k) == v:
            return f"shared {k} {v}"
    for plat, h in a.handles.items():
        if f"{plat}:{h}".lower() in {d.lower() for d in b.declared}:
            return f"{b.id} declares {plat}:{h}"
    for plat, h in b.handles.items():
        if f"{plat}:{h}".lower() in {d.lower() for d in a.declared}:
            return f"{a.id} declares {plat}:{h}"
    return None


def score(a: PersonRecord, b: PersonRecord) -> Proposal:
    ev: list[dict[str, Any]] = []
    w = math.log2(PRIOR_MATCH / (1 - PRIOR_MATCH))
    fa, fb = a.first, b.first
    if fa and fb and fa == fb:
        lvl = "first_exact"
    elif fa and fb and JaroWinkler.similarity(fa, fb) >= 0.88:
        lvl = "first_close"
    elif fa and fb and fa[0] == fb[0] and (len(fa) == 1 or len(fb) == 1):
        lvl = "first_initial"
    else:
        lvl = "first_diff"
    w += _w(lvl)
    ev.append({"comparison": "first_name", "level": lvl, "a": fa, "b": fb, "weight": round(_w(lvl), 2)})
    lvl = "last_exact" if a.last == b.last else "last_diff"
    w += _w(lvl)
    ev.append({"comparison": "last_name", "level": lvl, "weight": round(_w(lvl), 2)})
    lvl = "org_overlap" if a.orgs & b.orgs else "org_none"
    w += _w(lvl)
    ev.append({"comparison": "org", "level": lvl, "shared": sorted(a.orgs & b.orgs), "weight": round(_w(lvl), 2)})
    shared_co = a.coauthors & b.coauthors
    lvl = "coauthor_overlap" if shared_co else "coauthor_none"
    w += _w(lvl) * (min(len(shared_co), 3) if shared_co else 1)
    ev.append({"comparison": "coauthors", "level": lvl, "shared": sorted(shared_co)[:5]})
    common = set(a.handles) & set(b.handles)
    if any(a.handles[p].lower() == b.handles[p].lower() for p in common):
        lvl = "handle_equal"
    elif common:
        lvl = "handle_conflict"
    else:
        lvl = "handle_none"
    w += _w(lvl)
    ev.append({"comparison": "handles", "level": lvl, "platforms": sorted(common)})
    p = 2 ** w / (1 + 2 ** w)
    anchor = strong_anchor(a, b)
    if anchor:
        decision = "same"
    elif p >= AUTO_SAME and not (a.ambiguous or b.ambiguous):
        decision = "same"
    elif p >= QUEUE or (a.last == b.last and (a.ambiguous or b.ambiguous) and p >= 0.2):
        decision = "queue"
    else:
        decision = "drop"
    return Proposal(a=a.id, b=b.id, weight=round(w, 3), probability=round(p, 4), evidence=ev, anchor=anchor,
                    decision=decision)


def propose(records: Iterable[PersonRecord], *, use_splink: bool = False) -> list[Proposal]:
    """Block on normalised surname (and on shared strong ids), score each pair."""
    recs = list(records)
    blocks: dict[str, list[PersonRecord]] = {}
    for r in recs:
        blocks.setdefault("last:" + r.last, []).append(r)
        for k, v in r.strong.items():
            blocks.setdefault(f"{k}:{v}", []).append(r)
    seen: set[tuple[str, str]] = set()
    out = []
    for group in blocks.values():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = sorted((group[i], group[j]), key=lambda r: r.id)
                if a.id == b.id or (a.id, b.id) in seen:
                    continue
                seen.add((a.id, b.id))
                out.append(score(a, b))
    if use_splink:
        from services.kg.splink_model import splink_probabilities

        sp = splink_probabilities(recs)
        for p in out:
            if (p.a, p.b) in sp:
                p.evidence.append({"comparison": "splink", "probability": sp[(p.a, p.b)]})
    return sorted(out, key=lambda p: -p.probability)


# ---------------------------------------------------------------------------
# Judgements (transitive) and application
# ---------------------------------------------------------------------------


def _pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


class _UF:
    def __init__(self) -> None:
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> None:
        self.p[self.find(a)] = self.find(b)


def implied_verdict(db: Session, a: str, b: str) -> str | None:
    """same / not_same if the judgements already decide this pair (directly or transitively)."""
    uf = _UF()
    rows = db.execute(select(ResolutionJudgement)).scalars().all()
    for r in rows:
        if r.verdict == "same":
            uf.union(r.a, r.b)
    if uf.find(a) == uf.find(b):
        return "same"
    ca, cb = uf.find(a), uf.find(b)
    for r in rows:
        if r.verdict == "not_same" and {uf.find(r.a), uf.find(r.b)} == {ca, cb}:
            return "not_same"
    return None


def judge(db: Session, a: str, b: str, verdict: str, *, by: str, evidence: list | None = None,
          score_: float | None = None) -> ResolutionJudgement | None:
    if verdict not in ("same", "not_same", "unsure"):
        raise ValueError(verdict)
    x, y = _pair(a, b)
    implied = implied_verdict(db, x, y)
    if implied is not None and verdict != "unsure" and implied != verdict:
        raise register.RegisterError(f"{x}/{y}: contradicts existing transitive verdict {implied}")
    existing = db.execute(select(ResolutionJudgement).where(ResolutionJudgement.a == x,
                                                            ResolutionJudgement.b == y)).scalar_one_or_none()
    if existing is not None:
        if existing.verdict == "unsure" and verdict != "unsure":
            existing.verdict, existing.by, existing.evidence = verdict, by, evidence or existing.evidence
            db.flush()
        return existing
    row = ResolutionJudgement(id=new_id("jdg"), a=x, b=y, verdict=verdict, by=by, evidence=evidence or [],
                              score=score_)
    db.add(row)
    db.flush()
    register.log(db, action="judge", args={"a": x, "b": y, "verdict": verdict}, actor=by, evidence=evidence)
    return row


def needs_judgement(db: Session, p: Proposal) -> bool:
    return p.decision == "queue" and implied_verdict(db, p.a, p.b) is None


def apply(db: Session, proposals: Iterable[Proposal], *, actor: str = "code:resolve") -> dict[str, int]:
    """Apply auto decisions: strong anchors and confident unambiguous matches merge; the rest queue."""
    stats = {"merged": 0, "queued": 0, "dropped": 0, "skipped": 0}
    for p in proposals:
        implied = implied_verdict(db, p.a, p.b)
        if implied == "not_same":
            stats["skipped"] += 1
            continue
        if p.decision == "same" or implied == "same":
            if implied is None:
                judge(db, p.a, p.b, "same", by=actor, evidence=p.evidence + ([{"anchor": p.anchor}] if p.anchor else []),
                      score_=p.probability)
            winner, loser = sorted((p.a, p.b), key=lambda i: (db.get(Node, i).created_at, i))
            if register.resolve_id(db, loser) != register.resolve_id(db, winner):
                register.merge(db, loser, winner, actor=actor, evidence=p.evidence, rationale=p.anchor or
                               f"Fellegi–Sunter p={p.probability}")
                stats["merged"] += 1
        elif p.decision == "queue":
            stats["queued"] += 1
        else:
            stats["dropped"] += 1
    return stats


# ---------------------------------------------------------------------------
# Records from the register
# ---------------------------------------------------------------------------


def records_from_db(db: Session) -> list[PersonRecord]:
    people = db.execute(select(Node).where(Node.kind == "person", Node.redirect_to.is_(None))).scalars().all()
    out = []
    for n in people:
        r = PersonRecord(id=n.id, name=n.name, coauthors={norm(c) for c in n.attrs.get("coauthors", [])},
                         declared=set(n.attrs.get("declared_links", [])))
        for a in db.execute(select(Affiliation).where(Affiliation.person_id == n.id,
                                                      Affiliation.superseded_at.is_(None))).scalars():
            r.orgs.add(a.org_id)
        for i in db.execute(select(Identity).where(Identity.node_id == n.id,
                                                   Identity.superseded_at.is_(None))).scalars():
            if i.platform in STRONG_PLATFORMS:
                r.strong[i.platform] = i.handle
            else:
                r.handles[i.platform] = i.handle.lower()
                if i.numeric_id and i.platform in NUMERIC_PLATFORMS:
                    r.strong[f"{i.platform}_id"] = i.numeric_id
        out.append(r)
    return out


def pairwise_f1(predicted_same: Iterable[tuple[str, str]], gold_same: Iterable[tuple[str, str]]) -> dict[str, float]:
    pred = {_pair(*p) for p in predicted_same}
    gold = {_pair(*p) for p in gold_same}
    tp = len(pred & gold)
    precision = tp / len(pred) if pred else 1.0
    recall = tp / len(gold) if gold else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3), "tp": tp,
            "fp": len(pred - gold), "fn": len(gold - pred)}


# ---------------------------------------------------------------------------
# Production: periodic resolution, review queue, external-ID recheck, manual split
# ---------------------------------------------------------------------------


def queue_pair(db: Session, p: Proposal, *, reason: str = "low_confidence") -> bool:
    """Queue a pair for the register agent's ``judge`` tool (once per pair). Returns True if newly queued."""
    from sqlalchemy.dialects.postgresql import insert

    from db.kg_models import ResolutionQueueItem

    x, y = _pair(p.a, p.b)
    res = db.execute(insert(ResolutionQueueItem).values(
        id=new_id("rq"), a=x, b=y, probability=p.probability, weight=p.weight, evidence=p.evidence, reason=reason,
        status="open").on_conflict_do_nothing(constraint="uq_resolution_queue_pair").returning(ResolutionQueueItem.id))
    return res.scalar() is not None


def run_resolution(db: Session, *, actor: str = "code:resolve", use_splink: bool = False) -> dict[str, int]:
    """records_from_db → propose → apply; pairs that need a judgement go to ``resolution_queue``."""
    from services.kg.semantic import enabled
    if enabled(db):
        # Async worker performs model decisions. A legacy synchronous caller must not silently auto-merge.
        return {"merged": 0, "records": 0, "proposals": 0, "newly_queued": 0, "pending_model": 1}
    recs = records_from_db(db)
    proposals = propose(recs, use_splink=use_splink)
    stats = apply(db, proposals, actor=actor)
    queued = 0
    for p in proposals:
        if needs_judgement(db, p):
            ambiguous = any(r.ambiguous for r in recs if r.id in (p.a, p.b))
            queued += queue_pair(db, p, reason="ambiguous_surname" if ambiguous else "low_confidence")
    db.flush()
    return {**stats, "records": len(recs), "proposals": len(proposals), "newly_queued": queued}


def review_queue(db: Session, *, limit: int = 30) -> list[Any]:
    from db.kg_models import ResolutionQueueItem

    return list(db.execute(select(ResolutionQueueItem).where(ResolutionQueueItem.status == "open")
                           .order_by(ResolutionQueueItem.probability.desc()).limit(limit)).scalars())


def decide_queued(db: Session, queue_id: str, verdict: str, *, by: str, evidence: list | None = None) -> dict[str, Any]:
    """The register agent's (or a human's) verdict on a queued pair; ``same`` merges via :func:`apply`."""
    from db.kg_models import ResolutionQueueItem
    from db.types import now

    q = db.get(ResolutionQueueItem, queue_id)
    if q is None:
        raise KeyError(queue_id)
    judge(db, q.a, q.b, verdict, by=by, evidence=evidence or q.evidence, score_=q.probability)
    merged = 0
    if verdict == "same":
        merged = apply(db, [Proposal(a=q.a, b=q.b, weight=q.weight or 0, probability=q.probability,
                                     evidence=q.evidence, decision="same")], actor=by)["merged"]
    q.status, q.verdict, q.decided_at = ("judged" if verdict != "unsure" else "open"), verdict, now()
    db.flush()
    return {"pair": [q.a, q.b], "verdict": verdict, "merged": merged}


def split(db: Session, node_id: str, *, actor: str, reason: str) -> dict[str, Any]:
    """Manual split (unmerge): undo the redirect, restore the pre-merge status, record ``not_same`` so the
    pair is never auto-merged again, and log ``split``."""
    from db.types import now

    n = db.get(Node, node_id)
    if n is None or not n.redirect_to:
        raise register.RegisterError(f"{node_id} is not merged into anything")
    out = register.unmerge(db, node_id, actor=actor, reason=reason)
    x, y = _pair(node_id, out["winner"])
    j = db.execute(select(ResolutionJudgement).where(ResolutionJudgement.a == x, ResolutionJudgement.b == y)
                   ).scalar_one_or_none()
    ev = {"split": reason, "at": now().isoformat()}
    if j is None:
        db.add(ResolutionJudgement(id=new_id("jdg"), a=x, b=y, verdict="not_same", by=actor, evidence=[ev]))
    else:
        j.verdict, j.by, j.evidence = "not_same", actor, [*(j.evidence or []), ev]
    db.flush()
    register.log(db, action="split", args={"loser": node_id, "winner": out["winner"]}, actor=actor, rationale=reason)
    return out


S2_AUTHOR = "https://api.semanticscholar.org/graph/v1/author/{id}"
OPENALEX_AUTHOR = "https://api.openalex.org/authors/{id}"


def _default_fetch(platform: str, ext_id: str, transport: Any = None) -> dict[str, Any] | None:
    """Current canonical record of an external author id (S2 / OpenAlex). OpenAlex answers a merged id
    with the surviving record (its ``id`` differs); S2 likewise returns the canonical ``authorId``."""
    import httpx

    url = (S2_AUTHOR if platform == "s2" else OPENALEX_AUTHOR).format(id=ext_id)
    params = {"fields": "authorId,name"} if platform == "s2" else None
    with httpx.Client(timeout=20, transport=transport, follow_redirects=True) as c:
        r = c.get(url, params=params)
        if r.status_code == 404:
            return {"gone": True}
        r.raise_for_status()
        d = r.json()
    cur = d.get("authorId") if platform == "s2" else str(d.get("id", "")).rsplit("/", 1)[-1]
    return {"id": cur, "name": d.get("name") or d.get("display_name")}


def recheck_external_ids(db: Session, *, fetch: Any = None, actor: str = "code:id_recheck",
                         platforms: tuple[str, ...] = ("s2", "openalex")) -> dict[str, int]:
    """Weekly: S2 / OpenAlex merge and remap author ids. A remapped id is re-linked (old row closed); when
    the new id already belongs to another register entity the pair is queued (``id_remap``) for a judgement."""
    fetch = fetch or _default_fetch
    stats = {"checked": 0, "remapped": 0, "gone": 0, "queued": 0, "errors": 0}
    rows = db.execute(select(Identity).where(Identity.platform.in_(platforms), Identity.superseded_at.is_(None))
                      ).scalars().all()
    for idn in rows:
        stats["checked"] += 1
        try:
            cur = fetch(idn.platform, idn.handle)
        except Exception:  # noqa: BLE001 - one failed lookup must not stop the sweep
            stats["errors"] += 1
            continue
        if not cur:
            continue
        if cur.get("gone"):
            stats["gone"] += 1
            idn.evidence = [*(idn.evidence or []), {"recheck": "gone"}]
            continue
        new = str(cur.get("id") or "")
        if not new or new == idn.handle:
            continue
        holder = register.find_by_identity(db, idn.platform, handle=new)
        if holder is not None and holder.id != register.resolve_id(db, idn.node_id):
            stats["queued"] += queue_pair(db, Proposal(a=idn.node_id, b=holder.id, weight=0.0, probability=0.9,
                                                       evidence=[{"id_remap": {"platform": idn.platform,
                                                                               "old": idn.handle, "new": new}}]),
                                          reason="id_remap")
            continue
        node = idn.node_id
        idn.superseded_at = register.now()
        db.flush()
        register.link_identity(db, node=node, platform=idn.platform, handle=new, anchor="s2" if idn.platform == "s2"
                               else "declared", confidence=idn.confidence, actor=actor,
                               evidence=[{"remapped_from": idn.handle}])
        stats["remapped"] += 1
    db.flush()
    return stats
