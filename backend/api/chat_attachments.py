"""Ather-compatible upload envelope with owner-scoped file delivery."""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from api.common import writer
from db.base import SessionLocal
from services.auth import Principal, current_principal
from services.chat import attachments
from services.files import blobs
from services.workspaces.capabilities import require_tool

router = APIRouter(prefix='/chat-attachments', tags=['chat attachments'])


@router.post('/upload', status_code=201)
async def upload(request: Request, filename: str = Query(min_length=1, max_length=200), p: Principal = Depends(writer)):
    require_tool('chat')
    if '/' in filename or '\\' in filename or any(ord(c) < 32 for c in filename):
        raise HTTPException(422, 'Use a plain attachment filename')
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(413, 'Maximum attachment size is 10 MB')
    if not data:
        raise HTTPException(422, 'Attachment is empty')
    def save():
        with SessionLocal() as db:
            row = attachments.store(db, bytes(data), filename, request.headers.get('content-type'), p.actor)
            result = {'status': 'SUCCESS', 'data': {'download_url': f'/api/workspaces/{p.workspace_id}/chat-attachments/{row.id}',
                'meta': {'attachment_id': row.id, 'filename': row.filename, 'size': row.size,
                    'text_extracted': bool(row.text), 'visibility': 'private'}}}
            db.commit()
            return result
    return await run_in_threadpool(save)


@router.get('/{identifier}')
def download(identifier: str, p: Principal = Depends(current_principal)):
    require_tool('chat')
    with SessionLocal() as db:
        row = attachments.get(db, identifier)
        return Response(blobs.get_bytes(row.blob_key), media_type=row.content_type,
            headers={'Content-Disposition': "attachment; filename*=UTF-8''"+quote(row.filename or 'attachment'), 'Cache-Control': 'private, no-store'})
