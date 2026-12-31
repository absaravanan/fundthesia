"""Owned chat files using the existing knowledge/blob stores and Ather conversion path."""
import io
from pathlib import Path

from fastapi import HTTPException

from db.knowledge_models import KnowledgeItem
from services.knowledge import put_blob


def extract(data, filename):
    # Same local converter as Ather, without its optional paid metadata step.
    from markitdown import MarkItDown
    try:
        result = MarkItDown(enable_plugins=False).convert_stream(io.BytesIO(data), file_extension=Path(filename).suffix)
        return (result.text_content or '')[:500000]
    except Exception:
        return ''


def get(db, identifier):
    from infra.workspace import current_scope
    row = db.get(KnowledgeItem, identifier)
    if row is None or row.kind != 'file' or row.visibility != 'private' or row.owner_id != current_scope().user_id:
        raise HTTPException(404, 'Private chat attachment not found')
    return row


def store(db, data, filename, content_type, actor):
    from db.types import new_id
    row = KnowledgeItem(id=new_id('attachment'), kind='file', title=filename, filename=filename,
        blob_key=put_blob(data), content_type=content_type or 'application/octet-stream', size=len(data),
        text=extract(data, filename), created_by=actor, visibility='private')
    db.add(row)
    db.flush()
    return row
