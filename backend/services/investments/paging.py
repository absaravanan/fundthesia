"""Stable scoped pages. A cursor is a position, never an authorization grant."""
import base64
import json

from fastapi import HTTPException
from sqlalchemy import and_, or_

from db.types import canonical_json, now, sha256
from infra.workspace import current_scope
from services.workflow.clock import parse_dt


class Page:
    def __init__(self, *, resource, filters, cutoff, explicit_cutoff, paged, cursor=None, before=None):
        self.paged, self.cutoff, self.position, self.before = paged, cutoff, None, before
        scope = current_scope()
        self.context = sha256([scope.workspace_id, scope.user_id, resource, filters])
        if (cursor and not paged) or (paged and before):
            raise HTTPException(422, 'Cursor paging requires paged=true and cannot be combined with legacy before')
        if not paged:
            return
        if cursor:
            try:
                if len(cursor) > 1500:
                    raise ValueError('cursor too long')
                data = json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
                at, snapshot = parse_dt(data['at']), parse_dt(data['cutoff'])
                identifier = data['id']
                if (data['version'] != 1 or data['context'] != self.context or at is None or snapshot is None
                        or not isinstance(identifier, str) or not identifier or len(identifier) > 200
                        or (explicit_cutoff and snapshot != cutoff)):
                    raise ValueError('cursor context changed')
                self.position, self.cutoff = (at, identifier), snapshot
            except (ValueError, TypeError, KeyError, UnicodeError) as exc:
                raise HTTPException(422, 'Invalid cursor or changed filters, workspace, account or historical cutoff; return to the newest page') from exc
        if self.cutoff > now():
            raise HTTPException(422, 'A page cannot use a future knowledge cutoff')

    def finish(self, db, query, model, render, limit):
        query = query.where(model.recorded_at <= self.cutoff)
        if self.position:
            at, identifier = self.position
            query = query.where(or_(model.recorded_at < at, and_(model.recorded_at == at, model.id < identifier)))
        elif self.before:
            query = query.where(model.recorded_at < self.before)
        rows = list(db.scalars(query.order_by(model.recorded_at.desc(), model.id.desc()).limit(limit + (1 if self.paged else 0))))
        items = [render(row) for row in rows[:limit]]
        if not self.paged:
            return items
        cursor = None
        if len(rows) > limit:
            last = rows[limit - 1]
            data = {'version': 1, 'at': last.recorded_at.isoformat(), 'id': last.id,
                'cutoff': self.cutoff.isoformat(), 'context': self.context}
            cursor = base64.urlsafe_b64encode(canonical_json(data).encode()).decode().rstrip('=')
        return {'items': items, 'next_cursor': cursor, 'knowledge_cutoff': self.cutoff}
