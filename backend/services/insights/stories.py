"""Dedupe and cluster items into stories: URL canonicalisation → hash → embedding similarity within a time
window and a shared entity. Independent sources (distinct hosts) give corroboration."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from db.data_models import ItemEmbedding
from db.insight_models import Story, StoryItem, StoryTimeline
from db.platform_models import SourceItem
from db.types import new_id, now, sha256
from services.features import embeddings

SIM_THRESHOLD = 0.86
WINDOW = timedelta(days=4)


def url_hash(url: str | None) -> str | None:
    return sha256(url)[:16] if url else None


def host(url: str | None) -> str:
    return urlsplit(url or "").netloc.removeprefix("www.")


def _source_hash(row):
    return sha256({"item_id": row.item_id, "title": row.title, "text": row.text,
                   "url": row.url, "content_hash": row.content_hash})


class ItemVectors(dict):
    def __init__(self, vectors, *, model, backend=None, fallback_reason=None):
        super().__init__(vectors)
        self.model, self.backend, self.fallback_reason = model, backend, fallback_reason


def embed_items(db: Session, items: list[SourceItem]) -> ItemVectors:
    # A partial cache hit must not mix a requested model with fallback vectors.
    texts = {item.item_id: f"{item.title or ''}\n{(item.text or '')[:2000]}" for item in items}
    if not texts:
        return ItemVectors({}, model=None)
    desired, cached = embeddings.model_name(), {}
    for item_id, content in texts.items():
        key = f"embedding:v2:{desired}:{sha256(content)}"
        row = db.get(ItemEmbedding, (item_id, key))
        if row is None or not isinstance(row.identity, dict):
            continue
        try:
            vector = embeddings.checked_vector(row.vector)
            expected = {"format": "embedding-cache/v2", "model": desired, "input_sha256": sha256(content),
                        "dimension": embeddings.DIM, "vector_sha256": embeddings.vector_digest(vector)}
            if row.identity == expected:
                cached[item_id] = vector
        except (TypeError, ValueError):
            continue
    if len(cached) == len(texts):
        return ItemVectors(cached, model=desired, backend="hash" if desired == "hash-384" else "fastembed")
    result = embeddings.embed_batch(texts.values())
    vectors = {}
    from infra.workspace import workspace_id
    db.execute(text("select pg_advisory_xact_lock(:key)"),
               {"key": int(sha256("embedding-cache:" + workspace_id())[:15], 16)})
    for (item_id, content), vector in zip(texts.items(), result.vectors):
        key = f"embedding:v2:{result.model}:{sha256(content)}"
        identity = {"format": "embedding-cache/v2", "model": result.model, "input_sha256": sha256(content),
                    "dimension": embeddings.DIM, "vector_sha256": embeddings.vector_digest(vector)}
        row = db.get(ItemEmbedding, (item_id, key))
        if row is None:
            row = ItemEmbedding(workspace_id=workspace_id(), item_id=item_id, model=key)
            db.add(row)
        row.vector, row.identity = vector.tolist(), identity
        vectors[item_id] = vector
    db.flush()
    return ItemVectors(vectors, model=result.model, backend=result.backend, fallback_reason=result.fallback_reason)


def _centroid_context(rows, vectors, centroid):
    return {"format": "story-centroid/v1", "model": vectors.model, "backend": vectors.backend,
        "fallback_reason": vectors.fallback_reason, "dimension": embeddings.DIM,
        "vector_sha256": embeddings.vector_digest(centroid),
        "source_inputs_sha256": sha256(sorted((row.item_id, _source_hash(row)) for row in rows))}


def cluster(db: Session, items: list[SourceItem], *, run_id: str | None = None, namespace: str = "live:frontier") -> dict[str, Any]:
    """Assign each item to a story. Returns {story_ids, new, joined}."""
    from infra.workspace import workspace_id
    db.execute(text("select pg_advisory_xact_lock(:key)"), {"key": int(sha256("story:" + workspace_id() + ":" + namespace)[:15], 16)})
    vecs = embed_items(db, items)
    touched: dict[str, Story] = {}
    new = joined = 0
    for it in sorted(items, key=lambda i: (i.available_at or i.first_seen_at or now(), i.item_id)):
        existing = _story_of(db, it.item_id, namespace)
        if existing is not None:
            story = db.get(Story, existing, with_for_update=True)
            _refresh(db, story)
            touched[story.id] = story
            continue
        at = it.available_at or it.first_seen_at or now()
        story = None
        uh = url_hash(it.canonical_url or it.url)
        if uh:
            story = db.execute(select(Story).where(Story.url_hash == uh, Story.namespace == namespace)).scalars().first()
            how = "url"
        if story is None:
            story, sim = _nearest(db, vecs[it.item_id], set(it.entities or []), at, namespace, model=vecs.model,
                                  fresh=set(touched))
            how = "embedding"
        if story is None:
            story = Story(namespace=namespace, id=new_id("sto"), title=it.title or (it.text or "")[:120] or it.item_id, canonical_url=it.canonical_url,
                          url_hash=uh, entities=list(it.entities or []), first_seen_at=at, last_seen_at=at,
                          available_at=it.available_at, centroid=vecs[it.item_id].tolist())
            db.add(story)
            db.flush()
            new += 1
            how, sim = "seed", 1.0
        else:
            joined += 1
            from services.workflow.unit_ledger import invalidate

            invalidate(db, unit_kind="story", unit_id=story.id, namespace=namespace)
            if story.status == "suppressed":
                story.status = "open"
            story.last_seen_at = max(story.last_seen_at, at)
            story.entities = list(dict.fromkeys([*story.entities, *(it.entities or [])]))
            if it.available_at and (story.available_at is None or it.available_at < story.available_at):
                story.available_at = it.available_at
        db.add(StoryItem(story_id=story.id, item_id=it.item_id, similarity=float(sim if how != "url" else 1.0),
                         joined_by=how))
        db.flush()
        _refresh(db, story)
        touched[story.id] = story
    if run_id:
        for rank, s in enumerate(sorted(touched.values(), key=lambda s: -s.source_count)):
            prev = db.execute(select(StoryTimeline).where(StoryTimeline.story_id == s.id)
                              .order_by(StoryTimeline.at.desc()).limit(1)).scalar_one_or_none()
            marker = "new" if prev is None else ("rising" if s.source_count > prev.source_count else "steady")
            db.merge(StoryTimeline(story_id=s.id, run_id=run_id, rank=rank, source_count=s.source_count, marker=marker))
    db.flush()
    return {"story_ids": list(touched), "new": new, "joined": joined}


def _refresh(db, story):
    rows = members(db, story.id)
    if not rows:
        return
    vectors = embed_items(db, rows)
    centroid = embeddings.checked_vector(np.mean(list(vectors.values()), axis=0))
    story.centroid = centroid.tolist()
    story.embedding_context = _centroid_context(rows, vectors, centroid)
    story.source_count = len(rows)
    story.independent_sources = independent_origins(rows)


def _story_of(db: Session, item_id: str, namespace: str = "live:frontier") -> str | None:
    ids = list(db.scalars(select(StoryItem.story_id).join(Story, Story.id == StoryItem.story_id).where(
        StoryItem.item_id == item_id, Story.namespace == namespace).limit(2)))
    if len(ids) > 1:
        raise ValueError("ambiguous story membership requires reconciliation")
    return ids[0] if ids else None


def _nearest(db: Session, vec: np.ndarray, ents: set[str], at, namespace: str = "live:frontier", *, model=None,
             fresh: set[str] | None = None) -> tuple[Story | None, float]:
    """Best story by centroid cosine. ``fresh`` holds stories this cluster call has just refreshed: their context is
    current, so the per-candidate member reload (the costly integrity check) is skipped for them."""
    fresh = fresh or set()
    cands = db.execute(select(Story).where(Story.last_seen_at >= at - WINDOW, Story.first_seen_at <= at, Story.namespace == namespace)
                       ).scalars().all()
    best, best_sim = None, 0.0
    for s in sorted(cands, key=lambda row: (row.first_seen_at, row.id)):
        if s.centroid is None or (ents and s.entities and not (ents & set(s.entities))):
            continue
        context = s.embedding_context
        try:
            if (not isinstance(context, dict) or context.get("model") != model
                    or context.get("dimension") != embeddings.DIM
                    or context.get("vector_sha256") != embeddings.vector_digest(s.centroid)):
                continue
            if s.id not in fresh and context.get("source_inputs_sha256") != sha256(
                    sorted((row.item_id, _source_hash(row)) for row in members(db, s.id))):
                continue
        except (TypeError, ValueError):
            continue
        sim = embeddings.cosine(vec, np.asarray(s.centroid, dtype=np.float32))
        if sim > best_sim:
            best, best_sim = s, sim
    return (best, best_sim) if best_sim >= SIM_THRESHOLD else (None, best_sim)


def members(db: Session, story_id: str) -> list[SourceItem]:
    from services.evidence.snapshots import as_of
    from services.workflow.clock import CURRENT_CLOCK

    items = list(db.execute(select(SourceItem).join(StoryItem, StoryItem.item_id == SourceItem.item_id)
                           .where(StoryItem.story_id == story_id)).scalars())
    return [snapshot for item in items if (snapshot := as_of(db, item, CURRENT_CLOCK.get())) is not None]


def independent_origins(items: list[SourceItem]) -> int:
    """Copied bytes merge origins; unidentified sources cannot add independent corroboration."""
    groups = []
    for index, item in enumerate(items):
        meta = item.meta or {}
        tokens = {"text:" + sha256(" ".join(item.text.casefold().split()))} if item.text else set()
        origin = meta.get("primary_origin") or meta.get("syndicated_from") or meta.get("repost_of") or meta.get("origin_id")
        if origin:
            tokens.add("origin:" + str(origin))
        if not tokens:
            tokens.add("unknown:" + str(index))
        overlaps = [group for group in groups if group & tokens]
        for group in overlaps:
            tokens |= group
            groups.remove(group)
        groups.append(tokens)
    identified = sum(any(token.startswith("origin:") for token in group) for group in groups)
    return max(identified, 1 if items else 0)
