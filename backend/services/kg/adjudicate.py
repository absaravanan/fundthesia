"""LLM adjudicator for the unclear middle band of the entity-resolution review queue.

``resolve.run_resolution`` settles the easy pairs in code (strong anchors, confident Fellegi–Sunter matches) and
queues the rest in ``resolution_queue``. This module clears that queue with a cheap classifier (``triage``-class
profile, prompt ``er_adjudicate``), not an agent: gather evidence for both records from the register, ask for
``same | different | unsure`` with a confidence, and apply only confident verdicts through
``resolve.decide_queued``. Everything else stays queued for the register agent or a human, with the model's view
appended to the queue row's ``evidence`` (no schema change).

Guardrails (code, before and after the model):
- a pair whose records hold *different* ORCID / OpenAlex ids is never sent to the model and never merged;
- ambiguous surnames (``resolve.AMBIGUOUS_SURNAMES``) merge only when a second model from another family agrees,
  matching the rule in ``resolve``'s docstring;
- each run caps the number of pairs, and the whole run is a no-op unless ``LLM_MODE=live``;
- a pair is adjudicated once (rows carrying an ``adjudication`` note are skipped unless ``revisit=True``).

Wiring: ``run_adjudication_job()`` is meant to run right after ``run_resolution`` in the nightly ``kg.resolve``
job (``infra/jobs/dataplane.py``). ``evaluate_fixture()`` reports pairwise F1 before/after on the ER fixture.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.kg import resolve

log = logging.getLogger(__name__)

ACTOR = "llm:er_adjudicate"
PROMPT_KEY = "er_adjudicate"
PROMPT_PATH = Path(__file__).resolve().parents[2] / "packs" / "frontier" / "prompts" / "er_adjudicate.md"
PROFILE = "triage"
SECOND_OPINION_PROFILES = ("judge_a", "judge_b")
CONFLICT_PLATFORMS = ("orcid", "openalex")
SAME_THRESHOLD = 0.85
DIFFERENT_THRESHOLD = 0.85
DEFAULT_LIMIT = 20
NOTE_KEY = "adjudication"
BIO_PROPS = ("bio", "description", "headline", "company", "location", "blog")


class ERAdjudication(BaseModel):
    model_config = ConfigDict(extra="ignore")
    verdict: Literal["same", "different", "unsure"]
    confidence: float = Field(ge=0.0, le=1.0)
    reasons: list[str] = Field(default_factory=list, max_length=8)
    decisive_evidence: list[str] = Field(default_factory=list, max_length=8)


@dataclasses.dataclass
class Decision:
    verdict: str  # same | different | unsure | skipped
    confidence: float = 0.0
    reasons: list[str] = dataclasses.field(default_factory=list)
    decisive_evidence: list[str] = dataclasses.field(default_factory=list)
    model: str | None = None
    second_opinion: dict[str, Any] | None = None
    note: str | None = None  # why it was not applied (threshold, conflict, abstain, ...)
    applied: str | None = None  # same | not_same when the verdict was applied

    def as_note(self) -> dict[str, Any]:
        out = {k: v for k, v in dataclasses.asdict(self).items() if v not in (None, [], "")}
        return {"by": ACTOR, "prompt": PROMPT_KEY, **out}


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------


def load_prompt(db: Session | None = None):
    """Active ``prompt/er_adjudicate`` config object if the pack is imported (so it can be drafted and approved
    like other prompts), else the pack file."""
    from services.llm.prompts import parse

    if db is not None:
        try:
            from services.config import store

            return parse(store.get_active(db, "frontier", "prompt", PROMPT_KEY).body)
        except Exception:  # noqa: BLE001 - fall back to the file
            pass
    import yaml

    _, front, text = PROMPT_PATH.read_text().split("---", 2)
    return parse({"front": yaml.safe_load(front), "text": text.strip()})


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------


def _iso(v: Any) -> str | None:
    return v.date().isoformat() if hasattr(v, "date") and v is not None else (str(v) if v else None)


def x_bios(db: Session) -> dict[str, str]:
    """username (lower) → X profile description, from X connector cursors (refreshed weekly by the connector)."""
    from db.platform_models import Connection, SourceCursor

    out: dict[str, str] = {}
    try:
        rows = db.execute(select(SourceCursor.cursor).join(Connection, Connection.connection_id ==
                                                           SourceCursor.connection_id)
                          .where(Connection.connector_type == "x")).scalars().all()
    except Exception:  # noqa: BLE001 - bios are optional evidence
        return out
    for cur in rows:
        for name, u in ((cur or {}).get("user_ids") or {}).items():
            if isinstance(u, dict) and u.get("description"):
                out[str(name).lower()] = str(u["description"])[:400]
    return out


def record_evidence(db: Session, node_id: str, *, bios: dict[str, str] | None = None,
                    max_items: int = 6, scan_items: int = 30) -> dict[str, Any] | None:
    """Evidence about one person record, compact enough for a cheap model."""
    from db.kg_models import Affiliation, Identity, Node
    from db.platform_models import SourceItem
    from services.kg import claims

    n = db.get(Node, node_id)
    if n is None:
        return None
    attrs = n.attrs or {}
    idents = db.execute(select(Identity).where(Identity.node_id == node_id, Identity.superseded_at.is_(None))
                        ).scalars().all()
    affs = db.execute(select(Affiliation).where(Affiliation.person_id == node_id)
                      .order_by(Affiliation.valid_from.desc().nullslast())).scalars().all()
    org_names = {o.id: o.name for o in db.execute(select(Node).where(Node.id.in_({a.org_id for a in affs})))
                 .scalars()} if affs else {}
    ev: dict[str, Any] = {
        "id": n.id, "name": n.name, "aliases": list(attrs.get("aliases") or [])[:6],
        "identities": [{"platform": i.platform, "handle": i.handle, **({"numeric_id": i.numeric_id}
                                                                      if i.numeric_id else {})} for i in idents],
        "affiliations": [{"org": org_names.get(a.org_id, a.org_id), "org_id": a.org_id, "role": a.role,
                          "from": _iso(a.valid_from), "to": _iso(a.valid_to),
                          **({"superseded": True} if a.superseded_at else {})} for a in affs[:8]],
        "coauthors": sorted(attrs.get("coauthors") or [])[:15],
        "declared_links": sorted(attrs.get("declared_links") or [])[:8],
    }
    bio: dict[str, Any] = {}
    try:
        for prop, c in claims.current(db, node_id).items():
            if prop in BIO_PROPS and c.get("value"):
                bio[prop] = str(c["value"])[:400]
    except Exception:  # noqa: BLE001 - claims are optional evidence
        pass
    for i in idents:
        if i.platform == "x" and bios and bios.get(i.handle.lower()):
            bio["x_bio"] = bios[i.handle.lower()]
    if bio:
        ev["bio"] = bio
    try:
        items = db.execute(select(SourceItem.title, SourceItem.kind, SourceItem.connector_type,
                                  SourceItem.available_at, SourceItem.entities)
                           .where(SourceItem.entities.contains([node_id]))
                           .order_by(SourceItem.available_at.desc().nullslast()).limit(scan_items)).all()
    except Exception:  # noqa: BLE001 - items live on the platform plane; optional evidence
        items = []
    ev["recent_items"] = [{"title": (t or "")[:160], "kind": k, "source": s, "date": _iso(d)}
                          for t, k, s, d, _ in items[:max_items] if t]
    co = sorted({e for *_, ents in items for e in (ents or []) if e != node_id})
    ev["co_mentioned"] = co[:20]
    return ev


def _strong_ids(ev: dict[str, Any], platform: str) -> set[str]:
    return {str(i["handle"]).lower() for i in ev.get("identities") or [] if i.get("platform") == platform}


def strong_conflict(a: dict[str, Any], b: dict[str, Any]) -> str | None:
    """Both records hold an ORCID (or OpenAlex) id and the ids differ → never merge, never ask."""
    for p in CONFLICT_PLATFORMS:
        sa, sb = _strong_ids(a, p), _strong_ids(b, p)
        if sa and sb and not (sa & sb):
            return f"different {p} ids: {sorted(sa)} vs {sorted(sb)}"
    return None


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Code-computed overlaps and conflicts shown to the model next to the raw records."""
    def handles(ev):
        return {(i["platform"], str(i["handle"]).lower()) for i in ev.get("identities") or []}

    ha, hb = handles(a), handles(b)
    plat_a, plat_b = {p for p, _ in ha}, {p for p, _ in hb}
    orgs_a = {x["org_id"] for x in a.get("affiliations") or []}
    orgs_b = {x["org_id"] for x in b.get("affiliations") or []}
    co_a = {resolve.norm(c) for c in a.get("coauthors") or []}
    co_b = {resolve.norm(c) for c in b.get("coauthors") or []}
    return {
        "shared_handles": sorted(f"{p}:{h}" for p, h in ha & hb),
        "conflicting_handles": sorted(p for p in plat_a & plat_b
                                      if {h for q, h in ha if q == p}.isdisjoint({h for q, h in hb if q == p})),
        "shared_orgs": sorted(orgs_a & orgs_b),
        "shared_coauthors": sorted(co_a & co_b)[:10],
        "shared_co_mentions": sorted(set(a.get("co_mentioned") or []) & set(b.get("co_mentioned") or []))[:10],
        "same_last_name": resolve.split_name(a.get("name", ""))[1] == resolve.split_name(b.get("name", ""))[1],
    }


def _ambiguous(*evs: dict[str, Any]) -> bool:
    return any(resolve.split_name(e.get("name", ""))[1] in resolve.AMBIGUOUS_SURNAMES for e in evs)


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

Classifier = Callable[[dict[str, Any], str], Awaitable[tuple[ERAdjudication | None, str | None, str | None]]]


def gateway_classifier(prompt: Any) -> Classifier:
    """Classify through the LLM gateway (budget, cache, logging). Returns (parsed, model, abstain_reason)."""
    from services.llm import gateway

    async def run(pair: dict[str, Any], profile: str) -> tuple[ERAdjudication | None, str | None, str | None]:
        p = prompt if profile == PROFILE else dataclasses.replace(prompt, role=None)
        res = await gateway.call(profile, p, {"pair": pair}, schema=ERAdjudication,
                                 ref={"workflow": "kg.er_adjudicate", "step": PROMPT_KEY,
                                      "unit": f"{pair['a']['id']}|{pair['b']['id']}"})
        if not res:
            return None, None, getattr(res, "reason", "abstain")
        return res.parsed, res.model, None

    return run


def _second_profiles(first_model: str | None) -> list[str]:
    from services.llm import gateway
    from services.llm.roles import model_family

    out = []
    for prof in SECOND_OPINION_PROFILES:
        try:
            model = gateway.resolve_for(prof, tier="reader").model
        except Exception:  # noqa: BLE001 - missing or disallowed profile
            continue
        if first_model is None or model_family(model) != model_family(first_model):
            out.append(prof)
    return out


async def adjudicate_pair(a: dict[str, Any], b: dict[str, Any], *, classify: Classifier,
                          resolver: dict[str, Any] | None = None, same_threshold: float = SAME_THRESHOLD,
                          different_threshold: float = DIFFERENT_THRESHOLD, second_opinion: bool = True,
                          second_profiles: Callable[[str | None], list[str]] = _second_profiles) -> Decision:
    """Decide one pair. ``applied`` is set only for verdicts the caller should write."""
    conflict = strong_conflict(a, b)
    if conflict:
        return Decision(verdict="skipped", note=f"strong_anchor_conflict: {conflict}")
    pair = {"a": a, "b": b, "comparison": compare(a, b), "resolver": resolver or {}}
    parsed, model, abstain = await classify(pair, PROFILE)
    if parsed is None:
        return Decision(verdict="unsure", note=f"abstain: {abstain}")
    d = Decision(verdict=parsed.verdict, confidence=round(parsed.confidence, 3), reasons=parsed.reasons[:5],
                 decisive_evidence=parsed.decisive_evidence[:5], model=model)
    if d.verdict == "different":
        if d.confidence >= different_threshold:
            d.applied = "not_same"
        else:
            d.note = f"below threshold {different_threshold}"
        return d
    if d.verdict != "same":
        return d
    if d.confidence < same_threshold:
        d.note = f"below threshold {same_threshold}"
        return d
    if _ambiguous(a, b):
        if not second_opinion:
            d.note = "ambiguous surname: needs a cross-family second opinion"
            return d
        profiles = second_profiles(model)
        if not profiles:
            d.note = "ambiguous surname: no cross-family second-opinion model configured"
            return d
        p2, m2, ab2 = await classify(pair, profiles[0])
        from services.llm.roles import model_family

        d.second_opinion = {"profile": profiles[0], "model": m2, "abstain": ab2,
                            **({"verdict": p2.verdict, "confidence": p2.confidence} if p2 else {})}
        if (p2 is None or p2.verdict != "same" or p2.confidence < same_threshold
                or (m2 and model and model_family(m2) == model_family(model))):
            d.note = "ambiguous surname: second opinion did not confirm"
            return d
    d.applied = "same"
    return d


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------


def pending(db: Session, *, limit: int, revisit: bool = False, reasons: Iterable[str] | None = None) -> list[Any]:
    """Open queue rows not yet adjudicated, highest probability first."""
    from db.kg_models import ResolutionQueueItem as Q

    q = select(Q).where(Q.status == "open")
    if not revisit:
        q = q.where(~Q.evidence.contains([{NOTE_KEY: {}}]))
    if reasons:
        q = q.where(Q.reason.in_(list(reasons)))
    return list(db.execute(q.order_by(Q.probability.desc(), Q.id).limit(limit)).scalars())


def _note(db: Session, q: Any, d: Decision) -> None:
    q.evidence = [*(q.evidence or []), {NOTE_KEY: d.as_note()}]
    db.flush()


async def _adjudicate(db: Session, *, limit: int, same_threshold: float, different_threshold: float,
                      second_opinion: bool, revisit: bool, classify: Classifier | None,
                      reasons: Iterable[str] | None) -> dict[str, Any]:
    from services.kg import register

    stats = {"considered": 0, "same": 0, "not_same": 0, "left_open": 0, "conflict": 0, "abstained": 0,
             "merged": 0, "errors": 0}
    rows = pending(db, limit=limit, revisit=revisit, reasons=reasons)
    if not rows:
        return stats
    classify = classify or gateway_classifier(load_prompt(db))
    bios = x_bios(db)
    for q in rows:
        stats["considered"] += 1
        if register.resolve_id(db, q.a) == register.resolve_id(db, q.b):
            d = Decision(verdict="same", note="already merged", applied="same")
        else:
            a, b = record_evidence(db, q.a, bios=bios), record_evidence(db, q.b, bios=bios)
            if a is None or b is None:
                _note(db, q, Decision(verdict="skipped", note="record missing"))
                stats["left_open"] += 1
                continue
            resolver = {"probability": q.probability, "reason": q.reason,
                        "comparisons": [e for e in q.evidence or [] if isinstance(e, dict) and NOTE_KEY not in e]}
            d = await adjudicate_pair(a, b, classify=classify, resolver=resolver, same_threshold=same_threshold,
                                      different_threshold=different_threshold, second_opinion=second_opinion)
        if d.applied:
            try:
                out = resolve.decide_queued(db, q.id, d.applied, by=ACTOR,
                                            evidence=[*(q.evidence or []), {NOTE_KEY: d.as_note()}])
                q.evidence = [*(q.evidence or []), {NOTE_KEY: d.as_note()}]
                stats[d.applied] += 1
                stats["merged"] += out.get("merged", 0)
            except register.RegisterError as exc:  # contradicts a transitive verdict: leave for a human
                d.applied, d.note = None, f"not applied: {exc}"[:300]
                _note(db, q, d)
                stats["errors"] += 1
            continue
        _note(db, q, d)
        stats["left_open"] += 1
        stats["conflict"] += int((d.note or "").startswith("strong_anchor_conflict"))
        stats["abstained"] += int((d.note or "").startswith("abstain"))
    db.flush()
    return stats


async def adjudicate_queue(db: Session | Callable[[], Session] | None = None, *, limit: int = DEFAULT_LIMIT,
                           same_threshold: float = SAME_THRESHOLD, different_threshold: float = DIFFERENT_THRESHOLD,
                           second_opinion: bool = True, revisit: bool = False, classify: Classifier | None = None,
                           reasons: Iterable[str] | None = None) -> dict[str, Any]:
    """Adjudicate up to ``limit`` open review-queue pairs.

    ``db`` is an open session (the caller commits) or a session factory (default ``SessionLocal``; committed
    here). No-op unless ``LLM_MODE=live`` when no ``classify`` override is given.
    """
    if classify is None:
        from services.llm import gateway

        mode = gateway.mode()
        if mode != "live":
            return {"skipped": f"llm_mode={mode}"}
    kw = dict(limit=limit, same_threshold=same_threshold, different_threshold=different_threshold,
              second_opinion=second_opinion, revisit=revisit, classify=classify, reasons=reasons)
    if isinstance(db, Session):
        return await _adjudicate(db, **kw)
    factory = db
    if factory is None:
        from db.base import SessionLocal as factory
    with factory() as s:
        out = await _adjudicate(s, **kw)
        s.commit()
        return out


async def run_adjudication_job(*, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """Entry for the nightly ``kg.resolve`` job, right after ``run_resolution`` (own session, own commit).
    Never raises: a failed adjudication must not fail resolution."""
    try:
        return await adjudicate_queue(limit=limit)
    except Exception as exc:  # noqa: BLE001
        log.exception("er adjudication failed")
        return {"error": str(exc)[:300]}


# ---------------------------------------------------------------------------
# Measurement on the ER fixture
# ---------------------------------------------------------------------------


def fixture_records() -> list[resolve.PersonRecord]:
    from services.kg.er_fixture import FIXTURE

    return [resolve.PersonRecord(id=i, name=n, orgs=set(o), coauthors=set(c), handles=dict(h), strong=dict(s),
                                 declared=set(d)) for i, n, o, c, h, s, d in FIXTURE]


def evidence_from_record(r: resolve.PersonRecord) -> dict[str, Any]:
    """Same evidence shape as :func:`record_evidence`, built from an in-memory record (fixture, tests)."""
    idents = [{"platform": p, "handle": h} for p, h in sorted(r.handles.items())]
    idents += [{"platform": p, "handle": h} for p, h in sorted(r.strong.items())]
    return {"id": r.id, "name": r.name, "aliases": [], "identities": idents,
            "affiliations": [{"org": o, "org_id": o} for o in sorted(r.orgs)], "coauthors": sorted(r.coauthors),
            "declared_links": sorted(r.declared), "recent_items": [], "co_mentioned": []}


async def evaluate_fixture(*, classify: Classifier | None = None, records: list[resolve.PersonRecord] | None = None,
                           gold: Iterable[tuple[str, str]] | None = None, same_threshold: float = SAME_THRESHOLD,
                           second_opinion: bool = True,
                           second_profiles: Callable[[str | None], list[str]] = _second_profiles) -> dict[str, Any]:
    """Pairwise F1 of code-only resolution vs code + adjudicator on the ER fixture.

    ``before``: pairs ``resolve.propose`` auto-merges. ``after``: those plus queued pairs the adjudicator
    applies as ``same`` (``not_same`` removes nothing: the fixture baseline never merged them). Pass a scripted
    ``classify`` in tests; the default uses the gateway (live mode, real cost) for the design-doc number.
    """
    from services.kg.er_fixture import GOLD_SAME

    recs = records or fixture_records()
    gold = set(gold or GOLD_SAME)
    by_id = {r.id: r for r in recs}
    props = resolve.propose(recs)
    before = {(p.a, p.b) for p in props if p.decision == "same"}
    if classify is None:
        classify = gateway_classifier(load_prompt())
    after = set(before)
    decisions = []
    for p in props:
        if p.decision != "queue":
            continue
        d = await adjudicate_pair(evidence_from_record(by_id[p.a]), evidence_from_record(by_id[p.b]),
                                  classify=classify, resolver={"probability": p.probability},
                                  same_threshold=same_threshold, second_opinion=second_opinion,
                                  second_profiles=second_profiles)
        decisions.append({"pair": [p.a, p.b], "verdict": d.verdict, "confidence": d.confidence,
                          "applied": d.applied, "note": d.note, "gold": resolve._pair(p.a, p.b) in
                          {resolve._pair(*g) for g in gold}})
        if d.applied == "same":
            after.add((p.a, p.b))
    return {"before": resolve.pairwise_f1(before, gold), "after": resolve.pairwise_f1(after, gold),
            "queued": len(decisions), "decisions": decisions}
