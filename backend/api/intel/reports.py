"""Reports: notes, digests, reviews, memos (filter by kind/audience/date), latest note, reader, corrections log,
Markdown export. PDF export is the browser's print of the reader (UI_DESIGN §4.8)."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import or_, select

from api.common import parse_as_of
from db.base import SessionLocal
from db.insight_models import Correction, Debate, DecisionLog, Insight, Product
from db.workflow_privacy import workflow_is_private
from services.auth import Principal, current_principal

router = APIRouter(prefix="/intel", tags=["intel"])


def _brief(r: Product, db) -> dict:
    lint = r.lint or {}
    return {"id": r.id, "kind": r.kind, "key": r.key, "title": r.title, "status": r.status, "audience": r.audience,
            "period": r.period, "language": r.language, "visibility": "private" if workflow_is_private(db, r.run_id) else "workspace",
            "lint_ok": bool(lint.get("ok", not (lint.get("problems") or lint.get("errors")))) if lint else None,
            "at": r.created_at.isoformat()}


def _body(r: Product, at: datetime | None = None) -> str:
    body = r.body or ""
    management = (r.sections or {}).get("management") or {}
    archived_at = datetime.fromisoformat(management["archived_at"]) if management.get("archived_at") else None
    if r.status == "archived" and management.get("archive_reason") and (at is None or archived_at is None or archived_at <= at):
        # Preserve the original body and verification record. The current reader
        # must not mistake a withdrawn retained report for an accepted output.
        reason = " ".join(str(management["archive_reason"]).splitlines())
        return f"> **Archived report — retained for audit.** {reason}\n\n{body}"
    if body.startswith("[abstained: cache_miss]"):
        return "This preview could not generate the report because no cached model response is available."
    return body


def _sections(r: Product, db, p: Principal, at: datetime) -> dict:
    sections = dict(r.sections or {})
    debate = sections.get("debate")
    if isinstance(debate, dict):
        stored = db.get(Debate, debate["debate_id"]) if debate.get("debate_id") else None
        if debate.get("debate_id") and stored is None:
            sections.pop("debate", None)
            return sections
        if stored is not None and stored.created_at > at:
            sections.pop("debate", None)
            return sections
        if stored is not None:
            debate = {c.name: getattr(stored, c.name) for c in Debate.__table__.columns}
        if debate.get("shadow") and debate.get("visibility") != "private" and not p.at_least("operator"):
            sections.pop("debate", None)
        else:
            sections["debate"] = debate
    return sections


@router.get("/reports")
def reports(kind: str | None = None, audience: str | None = None, since: str | None = None,
            as_of: str | None = None, fund: str | None = None, status: str | None = None,
            p: Principal = Depends(current_principal)) -> list[dict]:
    at = parse_as_of(as_of)
    statuses = set(status.split(",")) if status else set()
    with SessionLocal() as db:
        q = select(Product).where(Product.created_at <= at).order_by(Product.created_at.desc()).limit(200)
        if statuses:
            q = q.where(or_(Product.status.in_(statuses), Product.status == "archived") if as_of else Product.status.in_(statuses))
        if kind:
            q = q.where(Product.kind.in_(kind.split(",")))
        if audience:
            q = q.where(Product.audience == audience)
        if fund:
            q = q.where(Product.sections["fund_id"].astext == fund)
        since_at = None
        if since:
            try:
                since_at = datetime.fromisoformat(since)
            except ValueError as exc:
                raise HTTPException(422, "since must be an ISO date or timestamp") from exc
            q = q.where(Product.created_at >= since_at)
        result = []
        for row in db.execute(q).scalars():
            brief = _brief(row, db)
            if row.status == "archived":
                management = (row.sections or {}).get("management") or {}
                archived_at = parse_as_of(management["archived_at"]) if management.get("archived_at") else None
                if not as_of or archived_at is None or archived_at <= at:
                    continue
                brief["status"] = management.get("previous_status", "archived")
            result.append(brief)
        if not kind or "investment_brief" in kind.split(","):
            from services.investments.reports import list_briefs
            result.extend(list_briefs(db, p, at, fund_id=fund, audience=audience, since=since_at))
        if statuses:
            result = [row for row in result if row.get("status") in statuses]
        return sorted(result, key=lambda row: row["at"], reverse=True)[:200]


@router.get("/notes/latest")
def latest_note(audience: str | None = None, as_of: str | None = None, p: Principal = Depends(current_principal)
                ) -> dict | None:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        from api.common import resolve_audience
        audience = resolve_audience(db, p, audience)
        r = db.execute(select(Product).where(Product.kind.in_(("note", "digest")), Product.status != "archived", Product.audience == audience,
                                             Product.created_at <= at)
                       .order_by(Product.created_at.desc()).limit(1)).scalar_one_or_none()
        return {**_brief(r, db), "sections": _sections(r, db, p, at), "body": _body(r, at)} if r else None


@router.get("/reports/corrections")
def corrections(as_of: str | None = None, p: Principal = Depends(current_principal)) -> list[dict]:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        out = []
        for c in db.execute(select(Correction).where(Correction.created_at <= at).order_by(Correction.created_at.desc())).scalars():
            cur = db.get(Insight, c.insight_id)
            old = db.get(Insight, c.superseded_id)
            out.append({"insight": c.insight_id, "supersedes": c.superseded_id, "kind": c.kind, "note": c.note,
                        "claim": cur.claim if cur else None, "old_claim": old.claim if old else None,
                        "at": c.created_at.isoformat()})
        return out


@router.get("/reports/{product_id}")
def report(product_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        if product_id.startswith("ibr_"):
            from services.investments.reports import get, view
            return view(db, get(db, product_id, p, at), p, at)
        r = db.get(Product, product_id)
        if r is None or r.created_at > at:
            raise HTTPException(404)
        out = {c.name: getattr(r, c.name) for c in Product.__table__.columns}
        out["visibility"] = "private" if workflow_is_private(db, r.run_id) else "workspace"
        out["body"] = _body(r, at)
        out["sections"] = _sections(r, db, p, at)
        # "what we got wrong": settled misses among the cited insights
        if r.insight_ids:
            misses = db.execute(select(DecisionLog).where(DecisionLog.insight_id.in_(r.insight_ids),
                                                          DecisionLog.settled_at.is_not(None), DecisionLog.settled_at <= at)).scalars().all()
            out["settled"] = [{"insight_id": d.insight_id, "ticker": d.ticker, "direction": d.direction,
                               "hit": (d.outcome or {}).get("hit")} for d in misses]
        return out


@router.get("/reports/{product_id}/markdown", response_class=PlainTextResponse)
def report_md(product_id: str, as_of: str | None = None, p: Principal = Depends(current_principal)) -> str:
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        if product_id.startswith("ibr_"):
            from services.investments.reports import get, markdown
            return markdown(db, get(db, product_id, p, at), p, at)
        r = db.get(Product, product_id)
        if r is None or r.created_at > at:
            raise HTTPException(404)
        lines = [f"# {r.title}", "", f"Status: {r.status}", f"Created: {r.created_at.isoformat()}"]
        lines.append("Visibility: Private" if workflow_is_private(db, r.run_id) else "Visibility: Workspace")
        if r.audience:
            lines.append(f"Audience: {r.audience}")
        problems = (r.lint or {}).get("problems") or (r.lint or {}).get("errors") or []
        if problems:
            lines.extend(["", "> Research checks did not pass.", *[f"> - {problem}" for problem in problems]])
        lines.extend(["", _body(r, at), ""])
        return "\n".join(lines)
