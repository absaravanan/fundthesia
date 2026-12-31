"""Private insight drafts, review and explicit publication."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.common import writer
from db.base import SessionLocal
from db.publication_models import InsightDraft
from services import publication as service
from services.auth import Principal, current_principal

router = APIRouter(prefix="/intel/drafts", tags=["publication"])
Identifier = Annotated[str, Field(min_length=1, max_length=160)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Content(Input):
    claim: str = Field(min_length=12, max_length=2000)
    summary: str = Field(default="", max_length=6000)
    insight_type: str = Field(default="research", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    entities: list[Identifier] = Field(default_factory=list, max_length=100)
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=20)
    supersedes_id: Identifier | None = None
    expected_insight_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def target_revision(self):
        if bool(self.supersedes_id) != (self.expected_insight_revision is not None):
            raise ValueError("select both the prior insight and its expected revision")
        return self


class CreateDraft(Content):
    conversation_id: Identifier | None = None
    message_id: Identifier | None = None


class UpdateDraft(Content):
    expected_version: int = Field(ge=1)


class Version(Input):
    expected_version: int = Field(ge=1)


class Submit(Version):
    confirm_review_sharing: bool
    share_selected_evidence: bool = False


class Publish(Version):
    request_id: str = Field(min_length=1, max_length=100)
    confirm_workspace_publication: bool
    share_selected_evidence: bool = False
    link_existing_insight_id: Identifier | None = None
    expected_shared_revision: int | None = Field(default=None, ge=1)


def project(row, p, db):
    owner = row.owner_id == p.user_id
    result = {"id": row.id, "version": row.version, "status": row.status, "claim": row.claim,
              "summary": row.summary, "insight_type": row.insight_type, "entities": row.entities,
              "verification": row.verification, "evidence": row.evidence_snapshot,
              "published_insight_id": row.published_insight_id, "supersedes_id": row.supersedes_id,
              "expected_insight_revision": row.expected_insight_revision,
              "private": True, "is_owner": owner, "owner_id": row.owner_id,
              "reviewed_by": row.reviewed_by, "updated_at": row.updated_at.isoformat(),
              "allow_evidence_sharing": row.allow_evidence_sharing}
    if owner:
        result.update({"evidence_ids": row.evidence_ids, "origin_conversation_id": row.origin_conversation_id,
                       "origin_message_id": row.origin_message_id})
    result["matching_insights"] = service.matching_insights(db, row) if row.status != "published" and (row.verification or {}).get("ok") else []
    return result


def failed(exc):
    raise HTTPException(exc.status, str(exc)) from exc


@router.get("")
def drafts(review: bool = False, p: Principal = Depends(current_principal)):
    if review and not p.at_least("operator"):
        raise HTTPException(403, "requires reviewer permission")
    with SessionLocal() as db:
        query = select(InsightDraft)
        query = query.where(InsightDraft.status == "submitted", InsightDraft.owner_id != p.user_id) if review else query.where(InsightDraft.owner_id == p.user_id)
        return [project(r, p, db) for r in db.scalars(query.order_by(InsightDraft.updated_at.desc()).limit(100))]


@router.post("", status_code=201)
def create(body: CreateDraft, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        try:
            row = service.create_draft(db, p, **body.model_dump())
            db.commit()
            return project(row, p, db)
        except service.PublicationError as exc:
            failed(exc)


@router.get("/{draft_id}")
def detail(draft_id: str, p: Principal = Depends(current_principal)):
    with SessionLocal() as db:
        try:
            return project(service.get_draft(db, draft_id, p), p, db)
        except service.PublicationError as exc:
            failed(exc)


@router.put("/{draft_id}")
def edit(draft_id: str, body: UpdateDraft, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        try:
            row = service.get_draft(db, draft_id, p, owner=True, version=body.expected_version)
            service.revise_draft(row, p, **body.model_dump(exclude={"expected_version"}))
            db.commit()
            return project(row, p, db)
        except service.PublicationError as exc:
            failed(exc)


@router.post("/{draft_id}/verify")
async def verify(draft_id: str, body: Version, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        try:
            row = service.get_draft(db, draft_id, p, owner=True, version=body.expected_version)
            await service.verify(db, row, p)
            db.commit()
            return project(row, p, db)
        except service.PublicationError as exc:
            failed(exc)


@router.post("/{draft_id}/submit")
def submit(draft_id: str, body: Submit, p: Principal = Depends(writer)):
    if not body.confirm_review_sharing:
        raise HTTPException(422, "confirm sharing this selected draft and evidence with authorized reviewers")
    with SessionLocal() as db:
        try:
            row = service.get_draft(db, draft_id, p, owner=True, version=body.expected_version)
            service.submit(db, row, p, share_selected_evidence=body.share_selected_evidence)
            db.commit()
            return project(row, p, db)
        except service.PublicationError as exc:
            failed(exc)


@router.post("/{draft_id}/withdraw")
def withdraw(draft_id: str, body: Version, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        try:
            row = service.get_draft(db, draft_id, p, owner=True, version=body.expected_version)
            service.withdraw(row, p)
            db.commit()
            return project(row, p, db)
        except service.PublicationError as exc:
            failed(exc)


@router.post("/{draft_id}/publish")
def publish(draft_id: str, body: Publish, p: Principal = Depends(writer)):
    if not body.confirm_workspace_publication:
        raise HTTPException(422, "confirm publishing the selected insight to the workspace")
    with SessionLocal() as db:
        try:
            # Published retries use the same key even when the draft version has advanced.
            row = service.get_draft(db, draft_id, p)
            if not row.published_insight_id and row.version != body.expected_version:
                raise service.PublicationError("draft changed; reload before publishing", 409)
            insight = service.publish(db, row, p, request_id=body.request_id,
                                      share_selected_evidence=body.share_selected_evidence,
                                      link_existing_insight_id=body.link_existing_insight_id, expected_shared_revision=body.expected_shared_revision)
            db.commit()
            return {"insight_id": insight.id, "status": insight.status, "workspace_id": p.workspace_id}
        except service.PublicationError as exc:
            failed(exc)
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, "publication conflicts with an existing request; reload before retrying") from exc


@router.get("/evidence/search")
def evidence_candidates(q: str = Query(default="", max_length=300), p: Principal = Depends(current_principal)):
    from sqlalchemy import func, literal_column

    from db.data_models import Evidence
    from db.platform_models import SourceItem
    from db.types import now
    from services.verify.quotes import normalise
    with SessionLocal() as db:
        quote_text = Evidence.value.op("#>>")(literal_column("'{}'"))
        query = select(Evidence, SourceItem).join(SourceItem, SourceItem.item_id == Evidence.source_item_id).where(
            Evidence.kind == "quote", Evidence.available_at <= now(),
            func.coalesce(SourceItem.available_at, SourceItem.first_seen_at, SourceItem.fetched_at) <= now(),
            SourceItem.fetched_at <= now(),
            func.coalesce(SourceItem.meta["deleted"].astext, "false") != "true")
        if q.strip():
            query = query.where(quote_text.ilike(f"%{q.strip()}%"))
        matches = [{"id": e.id, "quote": e.value, "source_title": source.title, "source_url": source.url,
                    "requires_sharing": e.visibility == "private"}
                   for e, source in db.execute(query.order_by(Evidence.created_at.desc()).limit(200))
                   if isinstance(e.value, str) and normalise(e.value) and normalise(e.value) in normalise(source.text or "")]
        return matches[:30]


@router.get("/configuration/options")
def publication_options(p: Principal = Depends(current_principal)):
    from services.config import store
    with SessionLocal() as db:
        types = store.list_objects(db, kind="insight_type")
        entities = service.workspace_entities(db)
        return {"insight_types": [{"id": r.key, "name": (r.body.get("front") or {}).get("name") or r.key.replace("_", " ").title()} for r in types] or [{"id": "research", "name": "Research"}],
                "entities": [{"id": key, "name": name} for key, name in sorted(entities.items(), key=lambda entry: entry[1])[:1000]]}


@router.delete("/{draft_id}")
def delete_private_draft(draft_id: str, expected_version: int, p: Principal = Depends(writer)):
    with SessionLocal() as db:
        try:
            row = service.get_draft(db, draft_id, p, owner=True, version=expected_version)
            if row.status != "draft" or row.published_insight_id:
                raise HTTPException(409, "Withdraw a submitted draft before deleting it. Published drafts retain their publication history.")
            from services import audit
            audit.record(db, actor=p.actor, action="draft.delete", target=row.id, detail={"version": row.version})
            db.delete(row)
            db.commit()
            return {"ok": True}
        except service.PublicationError as exc:
            failed(exc)
