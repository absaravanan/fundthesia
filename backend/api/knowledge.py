"""Admin library CRUD, chunk retrieval, downloads and wiki compilation."""
import io
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from db.base import SessionLocal
from db.knowledge_models import KnowledgeItem
from db.types import now
from services.auth import Principal
from services.auth.permissions import permission
from services.chat import ident
from services.files import blobs
from services.knowledge import compile_wiki, index_document, search

router = APIRouter(prefix="/admin/knowledge", tags=["knowledge"])
Kind = Literal["document", "wiki", "file", "quick_prompt"]


def project(item, detail=False):
    data = {"id": item.id, "kind": item.kind, "title": item.title, "filename": item.filename,
            "size": item.size, "created_by": item.created_by, "visibility": item.visibility, "updated_at": item.updated_at}
    if detail:
        data["text"] = item.text
    return jsonable_encoder(data)


@router.get("")
def library(kind: Kind, q: str = Query(default="", max_length=200),
            p: Principal = Depends(permission("console:view_knowledge"))):
    with SessionLocal() as db:
        stmt = select(KnowledgeItem).where(KnowledgeItem.kind == kind)
        if q.strip():
            stmt = stmt.where(KnowledgeItem.title.ilike(f"%{q.strip()}%"))
        return [project(i) for i in db.scalars(stmt.order_by(KnowledgeItem.updated_at.desc()).limit(500))]


@router.get("/search")
def document_search(q: str = Query(min_length=2, max_length=1000),
                    p: Principal = Depends(permission("console:view_knowledge"))):
    with SessionLocal() as db:
        return search(db, q)


class TextItem(BaseModel):
    kind: Kind
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(default="", max_length=500000)
    visibility: Literal["workspace", "private"] = "workspace"


@router.post("", status_code=201)
def create(body: TextItem, p: Principal = Depends(permission("console:manage_knowledge"))):
    if body.kind == "file":
        raise HTTPException(422, "use the upload endpoint for files")
    with SessionLocal() as db:
        item = KnowledgeItem(id=ident("kb"), **body.model_dump(), created_by=p.actor)
        db.add(item)
        db.flush()
        if body.kind == "document":
            index_document(db, item)
        db.commit()
        return project(item, True)


@router.post("/upload", status_code=201)
async def upload(request: Request, filename: str = Query(min_length=1, max_length=200),
                 kind: Literal["document", "file"] = "file",
                 visibility: Literal["workspace", "private"] = "workspace",
                 p: Principal = Depends(permission("console:manage_knowledge"))):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(413, "maximum file size is 10 MB")
    if not data:
        raise HTTPException(422, "empty file")
    text = ""
    if kind == "document":
        try:
            if filename.lower().endswith(".pdf"):
                from pdfminer.high_level import extract_text
                text = extract_text(io.BytesIO(data))
            else:
                text = data.decode("utf-8")
        except Exception:
            raise HTTPException(422, "document must be a readable PDF or UTF-8 text")
        if not text.strip() or len(text) > 500000:
            raise HTTPException(422, "document must contain 1–500000 text characters")
    from services.knowledge import put_blob
    key = put_blob(bytes(data))
    with SessionLocal() as db:
        item = KnowledgeItem(id=ident("kb"), kind=kind, title=filename, filename=filename,
                             blob_key=key, content_type="application/octet-stream", size=len(data),
                             text=text, created_by=p.actor, visibility=visibility)
        db.add(item)
        db.flush()
        if kind == "document":
            index_document(db, item)
        db.commit()
        return project(item)


class WikiCompile(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    document_ids: list[str] = Field(min_length=1, max_length=20)
    visibility: Literal["workspace", "private"] = "workspace"


@router.post("/compile-wiki", status_code=201)
def compile(body: WikiCompile, p: Principal = Depends(permission("console:manage_knowledge"))):
    with SessionLocal() as db:
        try:
            item = compile_wiki(db, body.title, body.document_ids, p.actor, visibility=body.visibility)
            db.commit()
            return project(item, True)
        except ValueError as exc:
            raise HTTPException(422, str(exc))


@router.get("/{kid}")
def detail(kid: str, p: Principal = Depends(permission("console:view_knowledge"))):
    with SessionLocal() as db:
        item = db.get(KnowledgeItem, kid)
        if not item:
            raise HTTPException(404)
        return project(item, True)


@router.get("/{kid}/download")
def download(kid: str, p: Principal = Depends(permission("console:view_knowledge"))):
    with SessionLocal() as db:
        item = db.get(KnowledgeItem, kid)
        if not item or not item.blob_key:
            raise HTTPException(404)
        return Response(blobs.get_bytes(item.blob_key), media_type="application/octet-stream",
                        headers={"Content-Disposition": 'attachment; filename="download.bin"', "X-Content-Type-Options": "nosniff"})


@router.put("/{kid}")
def edit(kid: str, body: TextItem, p: Principal = Depends(permission("console:manage_knowledge"))):
    with SessionLocal() as db:
        item = db.get(KnowledgeItem, kid, with_for_update=True)
        if not item:
            raise HTTPException(404)
        if "visibility" in body.model_fields_set and body.visibility != item.visibility:
            raise HTTPException(422, "use the explicit share action to share private material")
        if item.kind != body.kind or item.kind == "file":
            raise HTTPException(422, "cannot change item kind or edit file bytes")
        item.title, item.text, item.updated_at = body.title, body.text, now()
        if item.kind == "document":
            index_document(db, item)
        db.commit()
        return project(item, True)


@router.delete("/{kid}")
def delete(kid: str, p: Principal = Depends(permission("console:manage_knowledge"))):
    with SessionLocal() as db:
        item = db.get(KnowledgeItem, kid)
        if not item:
            raise HTTPException(404)
        db.delete(item)
        db.commit()
    return {"ok": True}


class ShareMaterial(BaseModel):
    expected_updated_at: str
    confirm_workspace_sharing: Literal[True]


@router.post("/{kid}/share")
def share(kid: str, body: ShareMaterial, p: Principal = Depends(permission("console:manage_knowledge"))):
    from services.knowledge import share_material
    with SessionLocal() as db:
        item = db.get(KnowledgeItem, kid, with_for_update=True)
        if item is None:
            raise HTTPException(404, "material not found")
        if item.updated_at.isoformat() != body.expected_updated_at:
            raise HTTPException(409, "material changed; review before sharing")
        share_material(db, item, p.actor)
        db.commit()
        return project(item, True)


class RenameFile(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    expected_updated_at: str


@router.patch("/{kid}")
def rename_file(kid: str, body: RenameFile, p: Principal = Depends(permission("console:manage_knowledge"))):
    with SessionLocal() as db:
        item = db.get(KnowledgeItem, kid, with_for_update=True)
        if item is None:
            raise HTTPException(404, "File not found")
        if item.updated_at.isoformat() != body.expected_updated_at:
            raise HTTPException(409, "File details changed; reload before saving")
        item.title, item.updated_at = body.title, now()
        db.commit()
        return project(item, True)
