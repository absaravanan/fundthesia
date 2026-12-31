"""Insight detail: why-flagged, evidence drawer (+ lineage), revisions, timeline, follow-ups, related, analogues,
debate, feedback, watch, deep dive (UI_DESIGN §4.2–4.3, §6)."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.common import VISIBLE, parse_as_of, writer
from db.base import SessionLocal
from db.insight_models import (
    Debate,
    Feedback,
    Insight,
    StoryItem,
    StoryTimeline,
    Watchlist,
    WhyFlagged,
)
from db.platform_models import SourceItem
from db.publication_models import InsightPublisher
from db.types import new_id
from services.auth import Principal, current_principal
from services.evidence import store as evidence
from services.evidence.lineage import lineage
from services.evidence.snapshots import for_evidence
from services.insights.products.signals import analogues, experiment_card

router = APIRouter(prefix="/intel", tags=["intel"])


def _row(obj) -> dict:
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns if c.name != "history"}


def _reliability() -> dict:
    """Settlement counts cannot establish calibration or predictive skill.

    Legacy aggregates mix horizons and related stories and have no frozen
    eligible universe. Do not expose them as an applicable accuracy estimate.
    """
    return {"calibrated": False, "status": "not_established",
            "reason": "Applicable predictive skill has not been independently established. Forecast evaluation must be reviewed with its horizon, base-rate, sample and uncertainty limits."}


@router.get("/insights/{insight_id}")
def detail(insight_id: str, as_of: str | None = None, audience: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        i = db.get(Insight, insight_id)
        if i is None or (i.available_at and i.available_at > at) or (as_of and i.available_at is None):
            raise HTTPException(404)
        from api.common import resolve_audience
        from services.insights.audience_projection import project, selection
        selected = resolve_audience(db, p, audience)
        _, financial = selection(db, p, selected)
        wf = db.get(WhyFlagged, i.id)
        evs = evidence.get_many(db, i.evidence_ids)
        revs = db.execute(select(Insight).where(Insight.story_id == i.story_id, Insight.available_at <= at).order_by(Insight.revision)).scalars().all()
        deb = db.execute(select(Debate).where(Debate.insight_id == i.id, Debate.created_at <= at, Debate.visibility == "workspace")
                         .order_by(Debate.created_at.desc(), Debate.id.desc()).limit(1)).scalar_one_or_none()
        if deb is not None and deb.shadow and not p.at_least("operator"):
            deb = None  # shadow debates are visible to the harness owner only (UI_DESIGN §4.3)
        from services.insights.watch_history import watches_at
        fus, watch_history_unavailable = watches_at(db, at if as_of else None, related_insight=i.id)
        tl = db.execute(select(StoryTimeline).where(StoryTimeline.story_id == i.story_id, StoryTimeline.at <= at)
                        .order_by(StoryTimeline.at)).scalars().all()
        members = db.execute(select(SourceItem).join(StoryItem, StoryItem.item_id == SourceItem.item_id)
                             .where(StoryItem.story_id == i.story_id, StoryItem.added_at <= at, SourceItem.available_at <= at, SourceItem.fetched_at <= at).order_by(SourceItem.available_at)).scalars().all()
        related = []
        if i.thesis_impacts or i.entities:
            theses = {t.get("thesis") for t in i.thesis_impacts}
            for r in db.execute(select(Insight).where(Insight.id != i.id, Insight.story_id != i.story_id,
                                                      Insight.available_at <= at, Insight.status.in_(VISIBLE))
                                .order_by(Insight.available_at.desc()).limit(300)).scalars():
                shared = theses & {t.get("thesis") for t in r.thesis_impacts}
                if shared or set(r.entities[:2]) & set(i.entities[:2]):
                    related.append({"id": r.id, "claim": r.claim, "tier": r.tier, "why": "thesis" if shared else
                                    "entity", "at": r.available_at.isoformat() if r.available_at else None})
                if len(related) >= 6:
                    break
        ins = _row(i)
        visible_evidence = {eid: ev for eid, ev in evs.items()
                            if (ev.available_at is not None and ev.available_at <= at) or (not as_of and ev.available_at is None)}
        if not financial:
            visible_evidence = {eid: ev for eid, ev in visible_evidence.items() if ev.producer != "code:exposure-score/v1"}
        withheld = len(set(i.evidence_ids or []) - visible_evidence.keys()) if as_of else 0
        if as_of:
            ins["evidence_ids"] = [eid for eid in i.evidence_ids if eid in visible_evidence]
            ins["citations"] = [{**citation, "ev": [eid for eid in (
                citation.get("ev", []) if isinstance(citation.get("ev"), list) else [citation.get("ev")])
                if eid in visible_evidence]} for citation in i.citations or []]
        ins["debate_ref"] = deb.id if deb else None
        publisher = db.get(InsightPublisher, i.id)
        if publisher:
            ins["published_by"] = {"user_id": publisher.user_id, "reviewed_by": publisher.reviewed_by,
                                   "origin_type": publisher.origin_type, "config_revision": publisher.config_revision}
        if ins.get("forecast"):
            ins["forecast"] = {**ins["forecast"], "reliability": _reliability()}
            if (i.field_status or {}).get("forecast") == "blocked":
                ins["forecast"] = {"withheld": "failed verification"}
        first = members[0].available_at if members else None
        return {
            "insight": project(db, ins, principal=p, audience=selected),
            "why_flagged": _row(wf) if financial and wf else None,
            "evidence": [evidence.serialise(e) for e in visible_evidence.values()],
            "replay_evidence_withheld": withheld,
            "revisions": [{"id": r.id, "revision": r.revision, "change_kind": r.change_kind, "claim": r.claim,
                           "at": r.available_at.isoformat()} for r in revs],
            "timeline": {"first_seen": first.isoformat() if first else None, "sources": len(members),
                         "items": [{"item_id": m.item_id, "title": m.title, "url": m.url, "kind": m.kind,
                                    "at": m.available_at.isoformat() if m.available_at else None} for m in members],
                         "markers": [{"run": t.run_id, "marker": t.marker, "rank": t.rank, "at": t.at.isoformat()}
                                     for t in tl]},
            "watch_history_unavailable": watch_history_unavailable,
            "followups": [{"id": f.id, "kind": f.kind, "text": f.text, "status": f.status,
                           "due_at": f.due_at.isoformat() if f.due_at else None} for f in fus] if financial else [],
            "related": related if financial else [row for row in related if row["why"] == "entity"],
            "analogues": analogues(db, i) if financial else [],
            "experiment_card": experiment_card(i),
            "debate": _row(deb) if financial and deb else None,
        }


@router.get("/evidence/{ev_id}")
def evidence_detail(ev_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    """Evidence drawer: source, dates, the verbatim quote with offsets and surrounding context, lineage."""
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        ev = evidence.get(db, ev_id)
        if ev is None or (ev.available_at and ev.available_at > at) or (as_of and ev.available_at is None):
            raise HTTPException(404)
        out = evidence.serialise(ev)
        original = db.get(SourceItem, ev.source_item_id) if ev.source_item_id else None
        item = for_evidence(db, ev, at)
        out["source_missing"] = bool(ev.source_item_id and original is None)
        out["source_unavailable"] = bool(ev.source_item_id and item is None)
        if out["source_missing"]:
            out["coverage_gaps"] = [{"reason": "Original source item is unavailable; retained evidence may still include its saved source context."}]
        ctx = None
        from services.verify.quotes import normalise, pinned_valid

        snapshot = (ev.meta or {}).get("quote_snapshot")
        if ev.kind == "quote" and snapshot and ev.created_at <= at and pinned_valid(ev):
            text, start, end = snapshot["text"], snapshot["start"], snapshot["end"]
            ctx = {"before": text[max(0, start - 400):start], "match": text[start:end], "after": text[end:end + 400]}
        elif item is not None and ev.kind == "quote" and isinstance(ev.value, str) and ev.value.strip():
            text = item.text or ""
            start, end = ev.span_start, ev.span_end
            valid = (isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(text)
                     and normalise(text[start:end]) == normalise(ev.value))
            if not valid:
                start = text.find(ev.value)
                end = start + len(ev.value)
                if start < 0:
                    text = normalise(text)
                    quote = normalise(ev.value)
                    start = text.find(quote) if quote else -1
                    end = start + len(quote)
            if start >= 0:
                ctx = {"before": text[max(0, start - 400):start], "match": text[start:end], "after": text[end:end + 400]}
        if item is not None:
            out["source"] = {"item_id": item.item_id, "title": item.title, "url": item.url, "kind": item.kind,
                             "connector": item.connector_type,
                             "published_at": item.published_at.isoformat() if item.published_at else None,
                             "available_at": item.available_at.isoformat() if item.available_at else None}
        out["context"] = ctx
        out["lineage"] = lineage(db, ev_id, as_of=at, strict_replay=bool(as_of))
        return out


@router.post("/insights/{insight_id}/feedback")
def feedback(insight_id: str, body: dict, p: Principal = Depends(writer)) -> dict:
    """👍 / 👎 with reason code; ``action: mute`` with ``mute: 'type:x' | 'lab:y'`` adds to the user's watchlist."""
    with SessionLocal() as db:
        if db.get(Insight, insight_id) is None:
            raise HTTPException(404)
        db.add(Feedback(id=new_id("fb"), insight_id=insight_id, user_id=p.user_id, vote=int(body.get("vote", 1)),
                        reason=body.get("reason"), action=body.get("action"), audience=body.get("audience")))
        if body.get("action") in ("mute", "muted") and body.get("mute"):
            if not isinstance(body["mute"], str) or len(body["mute"]) > 200 or not body["mute"].startswith(("type:", "entity:", "lab:", "person:")):
                raise HTTPException(422, "Select a finding type or record to mute")
            wl = db.execute(select(Watchlist).where(Watchlist.user_id == p.user_id).with_for_update()).scalars().first()
            if wl is None:
                wl = Watchlist(id=new_id("wl"), user_id=p.user_id, name="default", entities=[], tickers=[],
                               muted_types=[])
                db.add(wl)
            wl.muted_types = sorted(set(wl.muted_types or []) | {body["mute"]})
        db.commit()
    return {"ok": True}


@router.post("/deep-dive")
async def deep_dive(body: dict, p: Principal = Depends(writer)) -> dict:
    """Start a deep-dive memo through the operation registry (same policy, budget, HITL and audit as the tool)."""
    from services.agents_v2.operations import call_as
    from services.agents_v2.policy import Denied, NeedsApproval
    from services.agents_v2.tools.base import ToolError

    try:
        out = await call_as("route", "action_request_deep_dive",
                            {"insight_id": body.get("insight_id"), "question": body.get("question")}, p,
                            approval_token=body.get("approval_token"))
    except NeedsApproval as exc:
        raise HTTPException(409, {"needs_approval": True, **exc.payload})
    except Denied as exc:
        raise HTTPException(403, str(exc))
    except ToolError as exc:
        raise HTTPException(422, str(exc))
    return {"task_id": (out.get("data") or out).get("task_id"), "started_at": datetime.now(timezone.utc).isoformat()}


class RetractionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(ge=1)
    reason: str = Field(min_length=10, max_length=2000)


@router.post("/insights/{insight_id}/retract")
def retract_shared(insight_id: str, body: RetractionRequest, p: Principal = Depends(writer)):
    from services import publication
    with SessionLocal() as db:
        try:
            result = publication.retract(db, insight_id, p, expected_revision=body.expected_revision, reason=body.reason)
            db.commit()
            return {"insight_id": result.id, "status": result.status, "revision": result.revision}
        except publication.PublicationError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
