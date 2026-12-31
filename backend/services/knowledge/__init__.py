"""Document chunking, retrieval and a deterministic knowledge mirror."""
from sqlalchemy import delete, select

from db.knowledge_models import DocumentChunk, KnowledgeItem
from db.workspace import WorkspaceScopeError
from infra.workspace import current_scope
from services.chat import ident
from services.features.embeddings import embed, model_name


def index_document(db, item):
    if item.workspace_id != current_scope().workspace_id:
        raise WorkspaceScopeError("document belongs to another workspace")
    db.execute(delete(DocumentChunk).where(DocumentChunk.item_id == item.id))
    chunks = [item.text[i:i + 1600] for i in range(0, len(item.text), 1400)]
    vectors = embed(chunks)
    for i, (text, vector) in enumerate(zip(chunks, vectors)):
        db.add(DocumentChunk(id=ident("chunk"), item_id=item.id, ordinal=i, text=text,
                             embedding=vector, model=model_name()))


def search(db, query, limit=20):
    vector = embed([query])[0]
    distance = DocumentChunk.embedding.cosine_distance(vector)
    found = db.execute(select(DocumentChunk, KnowledgeItem.title, distance.label("distance"))
                       .join(KnowledgeItem, KnowledgeItem.id == DocumentChunk.item_id)
                       .where(DocumentChunk.model == model_name()).order_by(distance).limit(limit))
    return [{"id": c.id, "item_id": c.item_id, "title": title, "text": c.text,
             "score": round(1 - float(d), 4), "embedding_model": c.model} for c, title, d in found]


def compile_wiki(db, title, document_ids, actor, *, visibility="workspace"):
    docs = list(db.scalars(select(KnowledgeItem).where(KnowledgeItem.kind == "document",
                                                     KnowledgeItem.id.in_(document_ids))))
    if len(docs) != len(set(document_ids)):
        raise ValueError("one or more documents were not found")
    if visibility == "workspace" and any(d.visibility == "private" for d in docs):
        raise ValueError("share private supporting documents explicitly before compiling a shared wiki")
    # Source text is mirrored without model-generated claims. No paid call is required.
    text = "\n\n".join(f"## {d.title}\n\n{d.text}\n\nSource: `{d.id}`" for d in docs)
    item = KnowledgeItem(id=ident("wiki"), kind="wiki", title=title, text=text, created_by=actor, visibility=visibility)
    db.add(item)
    return item


def put_blob(data: bytes) -> str:
    """New knowledge bytes use a workspace-qualified object key.

    Legacy keys remain readable only through an authorized KnowledgeItem record.
    """
    from db.types import sha256
    from services.files import blobs
    prefix = "knowledge/" + sha256(current_scope().workspace_id)[:24]
    return blobs.put_bytes(data, prefix=prefix)


def share_material(db, item, actor):
    from db.types import now
    from services import audit
    if item.visibility == "workspace":
        return item
    if item.owner_id != current_scope().user_id:
        raise WorkspaceScopeError("private material belongs to another user")
    db.info.setdefault("explicit_knowledge_shares", set()).add(item.id)
    item.visibility = "workspace"
    item.updated_at = now()
    audit.record(db, actor=actor, action="knowledge.share", target=item.id,
                 detail={"workspace_id": item.workspace_id})
    return item
