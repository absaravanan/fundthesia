"""Morning note / digests per audience (plane 6). The writer agent sees a prefetched evidence pack only (agents never
fetch numbers); code lints it (sections, falsifier per idea, ≥ 1 ev- per bullet, numbers in the pack), renders the
footnotes, and records the product. ``NOTHING_MATERIAL`` is a valid output with the suppressed counts.

PM skeleton: Top call · What changed at the labs (our take) · Coming up · Ideas (falsifier each) · Coverage gaps ·
What we got wrong. AI-team note: What shipped · Adopt / trial / ignore · Price–performance · Techniques · Gaps.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select

from db.base import SessionLocal
from db.data_models import CoverageGap
from db.insight_models import DecisionLog, Insight, Product, Story, SuppressionLog, WhyFlagged
from db.types import new_id
from services.verify.lint import NOTHING_MATERIAL


def historical_report_eligibility(db, rows, *, audience, clock):
    """Whole-finding eligibility for a frozen report, never partial citation salvage."""
    from db.platform_models import SourceItem
    from services.evidence.snapshots import as_of, for_evidence
    from services.evidence.store import get_many
    from services.workflow.clock import parse_dt

    evidence = get_many(db, {eid for row in rows for eid in row.evidence_ids})
    snapshots, accepted, excluded = {}, [], []
    for row in rows:
        reasons = []
        features = row.features or {}
        decisions = {"assessment": features.get("research_decision") or {},
                     "support_review": features.get("support_review") or {},
                     "audience_routing": (features.get("audience_selection") or {}).get(audience) or {}}
        for name, decision in decisions.items():
            call = decision.get("call") or {}
            at = parse_dt(call.get("as_of"))
            if not call.get("call_id") or at is None or at > clock.as_of:
                reasons.append(name + "_not_available_at_cutoff")
        quote_count = 0
        for eid in row.evidence_ids:
            ev = evidence.get(eid)
            if ev is None:
                reasons.append("evidence_inaccessible")
                continue
            if ev.kind != "quote":
                continue
            quote_count += 1
            if not ev.available_at or ev.available_at > clock.as_of or not ev.source_item_id:
                reasons.append("quote_not_available_at_cutoff")
                continue
            if clock.mode == "retrospective":
                if ev.source_item_id not in snapshots:
                    item = db.get(SourceItem, ev.source_item_id)
                    snapshots[ev.source_item_id] = as_of(db, item, clock) if item else None
                source = snapshots[ev.source_item_id]
            else:
                source = for_evidence(db, ev, as_of=clock.as_of)
            if (source is None or (ev.meta or {}).get("source_content_hash") != source.content_hash
                    or not isinstance(ev.value, str) or ev.value not in (source.text or "")):
                reasons.append("quote_snapshot_not_eligible")
        if not quote_count:
            reasons.append("no_primary_quote")
        if reasons:
            excluded.append({"finding_id": row.id, "reasons": sorted(set(reasons))})
        else:
            accepted.append(row)
    return accepted, excluded


def evidence_pack(db, *, audience: str, start: datetime, end: datetime, k: int = 12, namespace: str | None = None, model_owned: bool = False, clock=None, selected_decisions: tuple[str, ...] = ("alert", "digest")) -> dict[str, Any]:
    from services.workspaces.audiences import definition
    lens = definition(db, audience)
    financial = lens["presentation"] == "investment"
    tiers = ("critical", "high", "medium", "low")
    included_tiers = tiers[:tiers.index(lens.get("minimum_tier", "medium")) + 1]
    base = select(Insight).where(Insight.available_at > start, Insight.available_at <= end,
                                 Insight.status.in_(("verified", "caveated", "published")))
    if namespace:
        base = base.where(Insight.namespace == namespace)
    q = base.where(Insight.tier.in_(included_tiers))
    if lens["insight_types"]:
        q = q.where(Insight.type.in_(lens["insight_types"]))
    found = {i.id: i for i in db.execute(q).scalars().all()}
    # The routing step already decided, per audience, what belongs in a digest. Honour it below the lens tier floor:
    # the AI team's adopt/investigate items (papers, open models) are usually low *investment* tier by design.
    routed = select(WhyFlagged.insight_id).where(
        WhyFlagged.routing[audience]["decision"].astext.in_(("digest", "alert")))
    for i in db.execute(base.where(Insight.id.in_(routed))).scalars().all():
        found.setdefault(i.id, i)
    # ...and its explicit "suppress" (e.g. an open-model release is below the investment bar even at medium tier).
    # Insights without a routing record (deterministic code signals) keep the tier-based inclusion.
    suppressed_ids = set(db.execute(select(WhyFlagged.insight_id).where(
        WhyFlagged.insight_id.in_(list(found)),
        WhyFlagged.routing[audience]["decision"].astext == "suppress")).scalars()) if found else set()
    for iid in suppressed_ids:
        found.pop(iid, None)
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    rating_key = "investment_relevance" if financial else "ai_team_relevance"

    def relevance(i: Insight) -> int:
        ratings = ((i.features or {}).get("rating") or {}).get("ratings") or {}
        return int((ratings.get(rating_key) or {}).get("score") or 0)

    def sort_key(i: Insight):
        selected = ((i.features or {}).get("audience_selection") or {}).get(audience)
        if selected:
            return (0, -selected["score"], -(i.available_at.timestamp() if i.available_at else 0))
        # Technical lenses rank by the audience's own relevance first; the investment tier is secondary for them.
        if financial:
            return (order.get(i.tier, 9), -relevance(i), -(i.order_key or [0])[0])
        return (-relevance(i), order.get(i.tier, 9), -(i.order_key or [0])[0])

    # Routing is model-owned; configured report destinations are presentation policy.
    # Investigation candidates can be supplied as explicitly unresolved research, never promoted to alerts.
    if model_owned:
        if not selected_decisions or set(selected_decisions) - {"alert", "digest", "investigate"}:
            raise ValueError("Unsupported report selection decisions")
        found = {i.id: i for i in db.execute(base).scalars().all()}
    # Model-owned findings are not included by a legacy tier/type heuristic while routing is pending.
    found = {iid: ins for iid, ins in found.items() if (not model_owned and not (ins.features or {}).get("research_decision"))
             or (((ins.features or {}).get("audience_selection") or {}).get(audience) or {}).get("decision") in selected_decisions}
    ordered = sorted(found.values(), key=sort_key)
    temporal_exclusions = []
    if model_owned and clock is not None and clock.is_replay:
        ordered, temporal_exclusions = historical_report_eligibility(db, ordered, audience=audience, clock=clock)
    rows = ordered[:k]
    source_evidence = None
    if model_owned:
        from db.data_models import Evidence
        source_evidence = set(db.scalars(select(Evidence.id).where(
            Evidence.id.in_({eid for row in rows for eid in row.evidence_ids}),
            Evidence.kind == "quote", Evidence.source_item_id.is_not(None))))
    from services.insights.watch_history import watches_at
    fus, watch_history_unavailable = watches_at(db, end, status="open", due_before=end + timedelta(days=14), limit=10)
    # A gap describes one configured connection/stream/query attempt. It is not
    # an inventory count or evidence that an entire provider had no records.
    from db.platform_models import Connection
    observation_cutoff = clock.capture_cutoff if clock and clock.mode == "retrospective" else end
    gap_scope = and_(CoverageGap.created_at <= observation_cutoff,
        or_(CoverageGap.resolved_at.is_(None), CoverageGap.resolved_at > observation_cutoff),
        or_(and_(CoverageGap.window_start.is_not(None), CoverageGap.window_end.is_not(None),
                 CoverageGap.window_start < end, CoverageGap.window_end > start),
            and_(or_(CoverageGap.window_start.is_(None), CoverageGap.window_end.is_(None)),
                 CoverageGap.created_at > start)))
    gap_count = db.scalar(select(func.count()).select_from(CoverageGap).where(gap_scope)) or 0
    gaps = db.execute(select(CoverageGap, Connection.name, Connection.connector_type)
        .outerjoin(Connection, Connection.connection_id == CoverageGap.source).where(gap_scope)
        .order_by(CoverageGap.created_at.desc(), CoverageGap.id).limit(10)).all()
    coverage_context = {"format": "scoped-collection-attempts/v2", "report_start": start.isoformat(),
        "report_end": end.isoformat(), "observation_cutoff": observation_cutoff.isoformat(),
        "observations_after_report_end": observation_cutoff > end,
        "finding_eligibility": {"excluded": temporal_exclusions,
            "meaning": "These current finding revisions or decisions are not eligible for this frozen report. This is not a claim that their underlying sources were absent or that all historical versions are unavailable."},
        "matching_gap_count": gap_count, "included_gap_count": len(gaps), "truncated": gap_count > len(gaps),
        "meaning": "Each gap is a scoped configured connection/stream/subject collection attempt, not a provider-wide result or a count of stored source records.",
        "limitations": "Never infer zero retained items, no publications, absence across all sources of a provider, or complete window coverage from these gaps. No inventory count is supplied. A missing gap is not evidence of complete coverage. Unknown query windows remain unknown."}
    wrong = db.execute(select(DecisionLog).where(DecisionLog.settled_at > start, DecisionLog.settled_at <= end)
                       ).scalars().all()
    suppressed = db.execute(select(func.count()).select_from(SuppressionLog).where(
        SuppressionLog.created_at > start, SuppressionLog.created_at <= end)).scalar_one()
    pending_research = 0
    if namespace:
        from db.workflow_models import ItemStage
        pending_research = db.scalar(select(func.count()).select_from(ItemStage).where(
            ItemStage.namespace == namespace, ItemStage.status.in_(("failed", "pending", "running")))) or 0
        pending_research += sum(bool((story.triage or {}).get("pending_stages")) for story in db.scalars(
            select(Story).where(Story.namespace == namespace, Story.available_at > start, Story.available_at <= end)))
        from db.platform_models import SourceItem
        pending_research += db.scalar(select(func.count()).select_from(SourceItem).where(
            SourceItem.available_at > start, SourceItem.available_at <= end,
            SourceItem.meta["semantic_attribution"]["status"].astext == "pending")) or 0
    return {
        "namespace": namespace, "pending_research": pending_research,
        "insights": [{"id": i.id, "published_at": i.available_at.isoformat() if i.available_at else None, "type": i.type, "tier": i.tier, "claim": i.claim, "evidence": [eid for eid in i.evidence_ids if source_evidence is None or eid in source_evidence][:None if model_owned else 4],
                      "exposure": [f"{p['ticker']}{'(held)' if p.get('held') else ''}" for p in i.exposure_paths[:4]] if financial and not model_owned else [],
                      "theses": [f"{t['thesis']} {t['impact']}" for t in i.thesis_impacts[:3]] if financial and not model_owned else [],
                      "selection": ((i.features or {}).get("audience_selection") or {}).get(audience),
                      "falsifier": i.falsifier if financial and not model_owned else None, "take": (i.audience_takes or {}).get(audience, {}) if not model_owned else {}} for i in rows],
        "coming_up": [{"text": f.text, "due": f.due_at.date().isoformat() if f.due_at else None} for f in fus] if financial else [],
        "watch_history_unavailable": watch_history_unavailable,
        "coverage_context": coverage_context,
        "coverage_gaps": [{"id": g.id, "source": g.source, "source_name": name, "connector_type": kind,
            "stream": g.stream, "subject": g.subject, "kind": g.kind, "reason": g.reason,
            "window_start": g.window_start.isoformat() if g.window_start else None,
            "window_end": g.window_end.isoformat() if g.window_end else None,
            "window_scope": "explicit" if g.window_start and g.window_end else "unknown",
            "observed_at": g.created_at.isoformat()} for g, name, kind in gaps],
        "what_we_got_wrong": [{"insight": d.insight_id, "ticker": d.ticker, "direction": d.direction,
                               "hit": (d.outcome or {}).get("hit")} for d in wrong if (d.outcome or {}).get("hit") is False] if financial else [],
        "suppressed": suppressed,
        "evidence_ids": sorted({e for i in rows for e in i.evidence_ids if source_evidence is None or e in source_evidence}),
        "insight_ids": [i.id for i in rows],
    }


def quotes_for(db, ev_ids: list[str]) -> list[Any]:
    from services.evidence.store import get_many

    return [e.value for e in get_many(db, ev_ids).values()]


async def build(*, audience: str, as_of: datetime, days: int = 1, language: str = "en", run_id: str | None = None,
                digest_key: str | None = None, writer: str = "note_writer") -> dict[str, Any]:
    from services.agents_v2.runner import run_agent
    from services.workflow.clock import Clock
    from services.workflow.ledgers import claim_digest
    from services.workspaces.audiences import definition
    from services.workspaces.audiences import sections as audience_sections
    key = digest_key or f"{audience}_{'morning' if days == 1 else 'weekly'}"
    period = as_of.date().isoformat()
    with SessionLocal() as db:
        lens = definition(db, audience)
        sections = audience_sections(lens, language)
        if not claim_digest(db, date=period, digest_key=key):
            prev = db.execute(select(Product).where(Product.key == key, Product.period == period)).scalars().first()
            return {"skipped": "already built", "product_id": prev.id if prev else None}
        pack = evidence_pack(db, audience=audience, start=as_of - timedelta(days=days), end=as_of)
        db.commit()
    verification = {}
    if not pack["insights"]:
        writer = "code"
        body, status, lint_res = f"{NOTHING_MATERIAL}: nothing reached the {audience} bar ({pack['suppressed']} items " \
                                 "suppressed with reasons in the Filtered view).", "nothing_material", {"ok": True}
    else:
        brief = (f"Write the {lens['name']} note for {period} ({'German' if language == 'de' else 'English'}). "
                 f"Audience purpose: {lens['description']}. Sections: {', '.join(sections)}. Use only this pack:\n{pack}")
        res = await run_agent(writer, brief, clock=Clock.replay(as_of) if as_of < datetime.now(as_of.tzinfo)
                              else Clock.live(), evidence_pack=pack["evidence_ids"], parent_run=run_id)
        text = res["answer"]
        from services.insights.product_checks import check
        with SessionLocal() as db:
            checked = await check(db, text, pack_ids=pack["evidence_ids"], required_sections=sections,
                falsifier_sections=("ideas",) if lens["presentation"] == "investment" else (), judge=True,
                writer_result=res, ref={"run_id": run_id or res.get("run_id")}, lang=language)
            db.commit()
        lint_res, verification, body = checked["lint"], checked["verify"], checked["body"]
        status = "published" if checked["ok"] else "blocked"
        from services.insights.product_checks import evidence_ids
        pack["evidence_ids"] = evidence_ids(pack["evidence_ids"], checked)
    with SessionLocal() as db:
        prod = Product(id=new_id("prd"), kind="note" if days == 1 else "digest", key=key, audience=audience,
                       period=period, title=f"{lens['name']} note {period}", body=body,
                       sections={"pack": {k: v for k, v in pack.items() if k != "evidence_ids"}},
                       evidence_ids=pack["evidence_ids"], insight_ids=pack["insight_ids"], lint=lint_res,
                       verify=verification, language=language, status=status, run_id=run_id,
                       writer=writer, published_at=as_of if status != "blocked" else None)
        db.add(prod)
        db.commit()
        return {"product_id": prod.id, "status": status, "lint": lint_res}
