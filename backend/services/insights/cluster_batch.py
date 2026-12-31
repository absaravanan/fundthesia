"""Optional batched model event assignment; retrieval and reference integrity stay code-owned."""
from __future__ import annotations

from datetime import timedelta

from pydantic import Field, create_model, model_validator
from sqlalchemy import select, text

from db.insight_models import Story, StoryItem
from db.kg_models import Node
from db.platform_models import SourceItem
from db.types import new_id, sha256
from db.workflow_models import StepRun
from services.evidence.snapshots import as_of
from services.insights import semantic, stories
from services.llm.types import Abstain

JOIN = {'duplicate', 'additional_evidence', 'update', 'correction'}


class Assignment(semantic.EventAssignment):
    id: str
    anchor_item_id: str | None = None


class Batch(semantic.Strict):
    items: list[Assignment] = Field(min_length=1, max_length=12)


def contract(publications):
    """Expose exact IDs to existing gateway repair; validate references without deciding meaning."""
    ids = [p['id'] for p in publications]
    by_id = {p['id']: p for p in publications}
    positions = {iid: index for index, iid in enumerate(ids)}

    @model_validator(mode='after')
    def references(self):
        answers = {answer.id: answer for answer in self.items}
        for answer in self.items:
            publication = by_id.get(answer.id)
            if publication is None:
                raise ValueError('Unknown publication ID')
            if set(answer.entity_ids) - {e['id'] for e in publication['candidate_entities']}:
                raise ValueError('Entity IDs must come from this publication candidate inventory')
            if answer.relation in JOIN:
                if (answer.story_id is None) == (answer.anchor_item_id is None):
                    raise ValueError(f'Publication {answer.id}: join needs exactly one target, not story_id={answer.story_id!r} and anchor_item_id={answer.anchor_item_id!r}; set the unused target null')
                if answer.story_id is not None and answer.story_id not in publication['candidate_story_ids']:
                    raise ValueError(f'Publication {answer.id}: story_id {answer.story_id!r} is outside its candidate_story_ids {publication["candidate_story_ids"]}')
                if answer.anchor_item_id is not None:
                    prior = positions.get(answer.anchor_item_id)
                    anchor = answers.get(answer.anchor_item_id)
                    if prior is None or prior >= positions[answer.id] or anchor is None or anchor.relation == 'uncertain':
                        raise ValueError(f'Publication {answer.id}: anchor {answer.anchor_item_id!r} is not earlier/non-uncertain; earlier IDs are {ids[:positions[answer.id]]}, and uncertain decisions cannot anchor')
            elif answer.story_id is not None or answer.anchor_item_id is not None:
                raise ValueError('New, related-distinct and uncertain decisions must have null targets')
        return self

    checked = create_model('ReferenceCheckedEventBatch', __base__=Batch, __validators__={'references': references})
    return semantic.exact_id_schema(checked, Assignment, field='items', id_field='id', identifiers=ids)


def source_signature(item):
    return sha256({key: str(getattr(item, key, None)) for key in
        ('item_id', 'raw_id', 'content_hash', 'title', 'text', 'url', 'canonical_url', 'available_at', 'published_at')})


def story_signature(ctx, db, story, *, members=None):
    if members is None:
        members = semantic.visible_members(ctx, db, story.id)
    return sha256({'id': story.id, 'title': story.title, 'entities': story.entities,
        'first_seen_at': str(story.first_seen_at), 'last_seen_at': str(story.last_seen_at),
        'sources': sorted((m.item_id, source_signature(m)) for m in members)})


def prepare(ctx, item_ids, cfg, attribution):
    """One embedding cohort for the chunk; every returned candidate is only a model lead."""
    from services.features import embeddings
    prepared, story_rows, story_packs, target_signatures = [], {}, {}, {}
    candidate_queries, entity_queries = {}, {}
    context_bound = max(4000, min(int(cfg.get('cluster_batch_context_chars', 48000)), 120000))
    publication_chars = min(int(cfg['context_chars']), max(500, context_bound // 2 // max(1, len(item_ids))))
    with ctx.session() as db:
        for iid in item_ids:
            current = db.get(SourceItem, iid)
            item = as_of(db, current, ctx.clock) if current is not None else None
            if item is None or not ctx.clock.visible(item):
                semantic.pending(ctx, iid, 'source not visible at cutoff', kind='item', claimed=True)
                continue
            proof = attribution.get(iid) or {}
            if proof and (proof.get('content_hash') != item.content_hash or proof.get('text_digest') != sha256(item.text or '')):
                semantic.pending(ctx, iid, 'attribution snapshot differs', kind='item', claimed=True)
                continue
            at = item.available_at or item.first_seen_at
            if at not in candidate_queries:
                candidate_queries[at] = list(db.scalars(select(Story).where(Story.namespace == ctx.namespace,
                    Story.last_seen_at >= at - timedelta(days=int(cfg['cluster_window_days'])), Story.first_seen_at <= at,
                    Story.last_seen_at <= ctx.clock.as_of)
                    .order_by(Story.last_seen_at.desc(), Story.id).limit(int(cfg['cluster_scan_limit']) + 1)))
            candidates = candidate_queries[at]
            ctx.notes['candidate_scan_truncated'] = ctx.notes.get('candidate_scan_truncated', False) or len(candidates) > int(cfg['cluster_scan_limit'])
            candidates = candidates[:int(cfg['cluster_scan_limit'])]
            story_rows.update({s.id: s for s in candidates})
            prepared.append({'id': iid, 'title': item.title, 'url': item.url,
                'text': (item.text or '')[:publication_chars],
                'truncated': len(item.text or '') > publication_chars,
                'published_at': str(item.published_at), 'available_at': str(at),
                'retrospective': (item.meta or {}).get('retrospective'),
                '_candidate_ids': [s.id for s in candidates], '_attributed': proof.get('entities', item.entities or []),
                '_source_signature': source_signature(item), '_at': at, '_url': item.canonical_url or item.url})
        if not prepared:
            return [], {}, {}, {}
        story_ids = list(story_rows)
        cohort = embeddings.embed_batch([p['title'] + '\n' + p['text'] if p['title'] else p['text'] for p in prepared]
            + [story_rows[sid].title for sid in story_ids])
        vectors = dict(zip(story_ids, cohort.vectors[len(prepared):]))
        for index, publication in enumerate(prepared):
            chosen = sorted(publication['_candidate_ids'], key=lambda sid:
                -embeddings.cosine(cohort.vectors[index], vectors[sid]))[:int(cfg['cluster_candidate_limit'])]
            entity_ids = set(publication['_attributed'])
            for sid in chosen:
                story = story_rows[sid]
                entity_ids.update(story.entities or [])
                if sid not in story_packs:
                    members = semantic.visible_members(ctx, db, sid)
                    story_packs[sid] = {'id': sid, 'title': story.title, 'entities': story.entities,
                        'sources': [{'id': m.item_id, 'url': m.url, 'text': (m.text or '')[:2000],
                            'truncated': len(m.text or '') > 2000} for m in members[:3]]}
                    target_signatures[sid] = story_signature(ctx, db, story, members=members)
            publication['candidate_story_ids'] = chosen
            entity_key = frozenset(entity_ids)
            if entity_key not in entity_queries:
                entity_queries[entity_key] = [{'id': n.id, 'name': n.name, 'kind': n.kind}
                    for n in db.scalars(select(Node).where(Node.id.in_(entity_ids),
                        Node.created_at <= (ctx.clock.capture_cutoff if ctx.clock.mode == 'retrospective' else ctx.clock.as_of)))]
            publication['candidate_entities'] = entity_queries[entity_key]
    source_slots = sum(len(candidate['sources']) for candidate in story_packs.values())
    candidate_chars = min(2000, max(1, context_bound // 2 // max(1, source_slots)))
    for candidate in story_packs.values():
        for source in candidate['sources']:
            source['truncated'] = source['truncated'] or len(source['text']) > candidate_chars
            source['text'] = source['text'][:candidate_chars]
    signatures = {p['id']: {'source': p['_source_signature'], 'at': p['_at'], 'url': p['_url']} for p in prepared}
    return [{k: v for k, v in p.items() if not k.startswith('_')} for p in prepared], story_packs, signatures, target_signatures


async def cluster(ctx, item_ids):
    cfg = semantic.settings(ctx)
    size = max(2, min(int(cfg.get('cluster_batch_size', 1)), 12))
    limit = max(1, min(int(cfg['cluster_max_items']), 1000))
    prompt = cfg.get('cluster_batch_prompt', 'semantic_cluster_batch')
    ctx.notes['candidate_temporal_boundary'] = 'Event metadata newer than cutoff excluded; candidate coverage can be incomplete.'
    existing, blocked_memberships = semantic.existing_memberships(ctx, item_ids)
    with ctx.session() as db:
        attribution = {}
        for row in db.scalars(select(StepRun).where(StepRun.run_id == ctx.run_id, StepRun.status == 'succeeded')):
            attribution.update((row.detail or {}).get('semantic_attribution') or {})
        remaining = set(item_ids or []) - existing.keys() - blocked_memberships
        ordered = list(db.scalars(select(SourceItem.item_id).where(SourceItem.item_id.in_(remaining))
            .order_by(SourceItem.available_at.asc(), SourceItem.first_seen_at.asc(), SourceItem.item_id)))
    for missing in sorted(remaining - set(ordered)):
        semantic.pending(ctx, missing, 'requested source unavailable', kind='item')
    output = list(dict.fromkeys(existing.values()))
    ctx.notes.update(cluster_mode='llm_batch', cluster_batch_size=size,
        deferred_by_capacity=max(0, len(ordered) - limit))
    for start in range(0, min(len(ordered), limit), size):
        chunk = ordered[start:min(start + size, limit)]
        claimed = set(ctx.claim(chunk, unit_kind='item'))
        chunk = [iid for iid in chunk if iid in claimed]
        if not chunk:
            continue
        publications, candidates, signatures, target_signatures = prepare(ctx, chunk, cfg, attribution)
        if not publications:
            continue
        inputs = {'publications': publications, 'candidates': list(candidates.values()),
            'as_of': ctx.clock.as_of.isoformat(), 'clock_mode': ctx.clock.mode}
        try:
            result = await ctx.llm(inputs, schema=contract(publications), prompt=prompt,
                profile=cfg.get('cluster_batch_profile', cfg.get('cluster_profile', 'triage')), unit=sha256([p['id'] for p in publications])[:24])
        except Exception as exc:
            result = Abstain(reason=f'model unavailable:{type(exc).__name__}')
        if isinstance(result, Abstain):
            for publication in publications:
                semantic.pending(ctx, publication['id'], result.reason, kind='item', claimed=True)
            continue
        decisions = {row.id: row for row in result.parsed.items}
        written = {}
        for publication in publications:
            iid = publication['id']
            decision = decisions[iid]
            if decision.relation == 'uncertain':
                semantic.pending(ctx, iid, 'model event identity uncertain', kind='item', claimed=True)
                continue
            target = decision.story_id or written.get(decision.anchor_item_id)
            if decision.anchor_item_id and target is None:
                semantic.pending(ctx, iid, 'earlier anchor was not committed', kind='item', claimed=True)
                continue
            with ctx.session() as db:
                db.execute(text('select pg_advisory_xact_lock(:key)'),
                    {'key': int(sha256(ctx.namespace + ':semantic-cluster')[:15], 16)})
                source = db.get(SourceItem, iid)
                visible = as_of(db, source, ctx.clock) if source is not None else None
                reason = None
                if visible is None or not ctx.clock.visible(visible) or source_signature(visible) != signatures[iid]['source']:
                    reason = 'source changed since model input'
                elif stories._story_of(db, iid, ctx.namespace):
                    reason = 'concurrent membership decision; retry with current model context'
                story = db.get(Story, target) if target else None
                if target and (story is None or story.namespace != ctx.namespace or
                        story_signature(ctx, db, story) != target_signatures.get(target)):
                    reason = 'target changed since model input'
                if reason:
                    ctx.notes.setdefault('pending', []).append({'unit': iid, 'reason': reason})
                    ctx.finish(iid, 'failed', unit_kind='item', drop_reason='pending:' + reason, db=db)
                    continue
                trace = {**decision.model_dump(), 'resolved_story_id': target,
                    'call': semantic.receipt(ctx, result, prompt, inputs)}
                at = signatures[iid]['at']
                if story is None:
                    story = Story(id=new_id('sto'), namespace=ctx.namespace, pack=ctx.view.pack, run_id=ctx.run_id,
                        title=decision.title, canonical_url=signatures[iid]['url'], entities=decision.entity_ids,
                        first_seen_at=at, last_seen_at=at, available_at=at, status='open', triage={'event_assignment': trace})
                    db.add(story)
                    db.flush()
                else:
                    from services.workflow.unit_ledger import invalidate
                    invalidate(db, unit_kind='story', unit_id=story.id, namespace=ctx.namespace)
                    story.first_seen_at = min(story.first_seen_at, at)
                    story.last_seen_at = max(story.last_seen_at, at)
                    story.available_at = min(story.available_at, at) if story.available_at else at
                    story.entities = list(dict.fromkeys([*story.entities, *decision.entity_ids]))
                    story.status = 'open'
                    story.triage = {**(story.triage or {}), 'event_assignment': trace}
                db.add(StoryItem(story_id=story.id, item_id=iid, joined_by='llm', similarity=None))
                db.flush()
                members = semantic.visible_members(ctx, db, story.id)
                story.source_count = len(members)
                story.centroid = None
                story.embedding_context = {'mode': 'model_decided_event', 'member_ids': [m.item_id for m in members],
                    'source_independence': 'not_assessed'}
                source.meta = {**(source.meta or {}), 'semantic_event': {**trace, 'story_id': story.id, 'namespace': ctx.namespace}}
                ctx.finish(iid, 'done', unit_kind='item', cost_usd=result.cost_usd / len(publications), output_ref=story.id, db=db)
                written[iid] = story.id
                output.append(story.id)
                target_signatures[story.id] = story_signature(ctx, db, story, members=members)
        ctx.notes['model_batches'] = ctx.notes.get('model_batches', 0) + 1
    ctx.notes['semantic_stories'] = len(set(output))
    return list(dict.fromkeys(output))
