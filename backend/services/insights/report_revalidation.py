"""Recheck an immutable retained structured draft; never edit or retro-approve its old product."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

from sqlalchemy import select

from db.base import SessionLocal
from db.insight_models import Insight, Product
from db.llm_models import LLMCache, LLMCall
from db.types import new_id, sha256
from services.insights.digests import FOOTER
from services.insights.product_checks import check
from services.insights.structured_report import ReportDraft, result_from_gateway
from services.workspaces.audiences import definition, sections


def retained_draft(db, source, *, namespace):
    if source is None or source.status != 'blocked' or source.kind != 'digest':
        raise ValueError('An accessible blocked digest is required')
    from db.workflow_privacy import workflow_is_private
    if workflow_is_private(db, source.run_id):
        raise ValueError('Private workflow products cannot be republished by shared report revalidation')
    if source.namespace != namespace:
        raise ValueError('Revalidation cannot cross the original report namespace')
    if (source.verify or {}).get('format') != 'workspace-written-verification/v1':
        raise ValueError('Original structured draft verification unavailable')
    insights = list(db.scalars(select(Insight).where(Insight.id.in_(source.insight_ids or []))))
    if ({i.id for i in insights} != set(source.insight_ids or []) or any(
            i.status not in ('verified', 'caveated', 'published') or i.namespace != namespace for i in insights)):
        raise ValueError('An original finding is no longer eligible; regenerate from current evidence')
    heading_list = sections(definition(db, source.audience), source.language)
    draft_result = None
    # A revalidation run contains only a judge call. Follow its explicit bounded
    # lineage only while the exact writer digest and public scope remain identical.
    writer_runs, visited, ancestor = [source.run_id], {source.id}, source
    for _ in range(8):
        parent_id = (ancestor.sections or {}).get('revalidated_from')
        if not parent_id:
            break
        parent = db.get(Product, parent_id)
        if parent is not None and (parent.verify or {}).get('writer_text_digest') != source.verify.get('writer_text_digest'):
            break  # A prior repaired draft is not an ancestor of these exact writer bytes.
        if (parent is None or parent.id in visited or parent.namespace != namespace
                or parent.audience != source.audience or parent.language != source.language
                or workflow_is_private(db, parent.run_id)
                or (parent.verify or {}).get('writer_text_digest') != source.verify.get('writer_text_digest')):
            raise ValueError('Original writer lineage is missing, private, cyclic or changed')
        visited.add(parent.id)
        writer_runs.append(parent.run_id)
        ancestor = parent
    calls = db.scalars(select(LLMCall).where(LLMCall.run_id.in_(writer_runs),
        LLMCall.outcome.in_(('ok', 'repaired'))).order_by(LLMCall.ts.desc()))
    for call in calls:
        cached = db.get(LLMCache, call.cache_key) if call.cache_key else None
        if cached is None:
            continue
        try:
            document = ReportDraft.model_validate_json(cached.response['content'])
            candidate = result_from_gateway(SimpleNamespace(parsed=document,
                content=cached.response['content'], model=call.model, call_id=call.id),
                sections=heading_list, run_id=call.run_id, language=source.language)
        except (ValueError, TypeError, KeyError):
            continue
        if sha256(candidate['answer']) == source.verify.get('writer_text_digest'):
            draft_result = candidate
            break
    if draft_result is None:
        raise ValueError('Exact original structured writer bytes are unavailable')
    from services.verify.provenance import agent_model
    if agent_model(draft_result) is None:
        raise ValueError('Original gateway raw/parsed writer identity does not bind')
    pack_ids = list(source.verify.get('source_ids') or [])
    if not pack_ids or set(pack_ids) != set(source.evidence_ids or []):
        raise ValueError('Original source inventory differs from blocked product')
    return draft_result, heading_list, pack_ids


async def revalidate(ctx, source_product_id: str):
    with SessionLocal() as db:
        source = db.get(Product, source_product_id)
        draft_result, heading_list, pack_ids = retained_draft(db, source, namespace=ctx.namespace)
        original = {key: deepcopy(getattr(source, key)) for key in
            ('key', 'audience', 'period', 'title', 'language', 'sections', 'insight_ids')}
    return await _publish_rechecked(ctx, source_product_id, original, draft_result, heading_list, pack_ids)


async def _publish_rechecked(ctx, source_product_id, original, draft_result, heading_list, pack_ids, *, repaired=False):
    with SessionLocal() as db:
        result = await check(db, draft_result['answer'], pack_ids=pack_ids,
            required_sections=heading_list, falsifier_sections=('ideas',) if original['audience'] == 'investment' else (),
            lang=original['language'], judge=True, writer_result=draft_result, ref=ctx.ref(),
            view=ctx.view, footer=FOOTER[original['language']],
            judge_profile=ctx.params.get('report_review_profile', 'report_review'))
        status = 'published' if result['ok'] else 'blocked'
        body = result['body'] if result['ok'] else 'Report revalidation remains blocked; its retained draft did not pass all checks.'
        product = Product(id=new_id('prd'), namespace=ctx.namespace, kind='digest', key=original['key'] + ':review:' + ctx.run_id,
            audience=original['audience'], period=original['period'], title=original['title'],
            language=original['language'], body=body, status=status,
            sections={**{k: v for k, v in original['sections'].items() if k not in ('revalidated_from', 'repaired_from', 'revalidated_at', 'fallback')}, 'fallback': None if result['ok'] else 'validation', ('repaired_from' if repaired else 'revalidated_from'): source_product_id,
                'revalidated_at': ctx.clock.as_of.isoformat()},
            evidence_ids=[*pack_ids, *([result['verify']['authority_evidence_id']] if result['verify'].get('authority_evidence_id') else [])],
            insight_ids=original['insight_ids'], lint=result['lint'], verify=result['verify'],
            run_id=ctx.run_id, writer='llm_dossier_writer', published_at=ctx.clock.as_of if result['ok'] else None)
        db.add(product)
        db.commit()
        return {'product_id': product.id, 'status': status, 'source_product_id': source_product_id}


async def repair(ctx, source_product_id: str):
    """Model-only repair of failed statements; unchanged parts and complete provenance remain checked."""
    from services.evidence.store import get_many
    from services.insights.structured_report import numeric_repair_candidates
    from services.llm import gateway
    from services.llm.types import Abstain
    from services.verify import numbers
    with SessionLocal() as db:
        source = db.get(Product, source_product_id)
        prior, heading_list, original_ids = retained_draft(db, source, namespace=ctx.namespace)
        failures = (source.verify.get('code_checks') or {}).get('failures') or []
        semantic_issues = (source.verify.get('t3') or {}).get('issues') or []
        targets = sorted({f['claim_index'] for f in [*failures, *semantic_issues]})
        if not targets:
            raise ValueError('Statement repair requires explicit failed code or model claim indices')
        premise_scope = (ctx.params.get('research_decisions') or {}).get('report_repair_premise_scope')
        original_doc = prior['structured_report']['document']
        ordered = [s for heading in heading_list for s in original_doc['statements'] if s['section'] == heading]
        if ordered != original_doc['statements'] or any(not 0 <= index < len(ordered) for index in targets):
            raise ValueError('Original statement order cannot bind the failed claim inventory')
        if premise_scope is not None:
            if not isinstance(premise_scope, dict):
                raise ValueError('Premise repair scope must map failed statement indices to premise indices')
            premise_scope = {int(k): v for k, v in premise_scope.items()}
            if set(premise_scope) != set(targets) or any(not isinstance(indices, list) or not indices or
                    any(not isinstance(i, int) or not 0 <= i < len(ordered[k]['premises']) for i in indices)
                    for k, indices in premise_scope.items()):
                raise ValueError('Premise repair scope must match the failed statement inventory')
        cited_targets = {eid for index in targets for premise in ordered[index]['premises'] for eid in premise['evidence_ids']}
        findings = list(db.scalars(select(Insight).where(Insight.id.in_(source.insight_ids))))
        related = [i for i in findings if cited_targets.intersection(i.evidence_ids)]
        candidates = get_many(db, {eid for i in related for eid in i.evidence_ids})
        from db.platform_models import SourceItem
        from services.evidence.snapshots import as_of as snapshot_as_of
        from services.evidence.snapshots import for_evidence
        pool = {}
        for eid, evidence in candidates.items():
            if (evidence.kind != 'quote' or not evidence.source_item_id or evidence.available_at is None
                    or evidence.available_at > ctx.clock.as_of):
                continue
            snapshot = for_evidence(db, evidence, as_of=ctx.clock.as_of)
            if ctx.clock.mode == 'retrospective':
                item = db.get(SourceItem, evidence.source_item_id)
                snapshot = snapshot_as_of(db, item, ctx.clock) if item else None
                expected = (evidence.meta or {}).get('source_content_hash')
                if snapshot is None or not expected or snapshot.content_hash != expected:
                    continue
            if snapshot is not None:
                pool[eid] = evidence.value
        # Exclude a structurally malformed duplicate only when an exact parsed alternative exists.
        # All unchanged citations remain retained; the model chooses replacement citations.
        for failure in failures:
            for detail in failure.get('numeric_details', []):
                expression = detail.get('expression', '')
                exact = [eid for eid, value in pool.items() if (checks := numbers.check_text(expression, [value], ok=0))
                    and all(c.verdict == 'pass' for c in checks)]
                if exact:
                    pool = {eid: value for eid, value in pool.items() if not (isinstance(value, str)
                        and expression in value and any(c.verdict != 'pass' for c in numbers.check_text(expression, [value], ok=0)))}
        from services.insights.report_repair_context import retained_context
        context_evidence = retained_context(db, source, original_ids=original_ids,
            cited_targets=cited_targets, clock=ctx.clock)
        if context_evidence is not None:
            candidates[context_evidence.id] = context_evidence
            pool[context_evidence.id] = context_evidence.value
        pack = {'insights': [{'id': i.id, 'evidence': i.evidence_ids} for i in related]}
        hints = numeric_repair_candidates(prior['structured_report'], failures, pack, pool)
        allowed = sorted(pool)
        original = {key: deepcopy(getattr(source, key)) for key in
            ('key', 'audience', 'period', 'title', 'language', 'sections', 'insight_ids')}
        pack_ids = sorted(set(original_ids) | set(pool))
    required_ids = (ctx.params.get('research_decisions') or {}).get('report_repair_required_evidence_ids') or []
    if (not isinstance(required_ids, list) or len(required_ids) > 10 or
            any(not isinstance(eid, str) for eid in required_ids) or not set(required_ids).issubset(pool)):
        raise ValueError('Required repair citations must exist in the exact eligible replacement pool')
    if context_evidence is not None:
        required_ids = sorted(set(required_ids) | {context_evidence.id})
    output_limit = (ctx.params.get('research_decisions') or {}).get('report_repair_max_output_tokens')
    if output_limit is not None and (not isinstance(output_limit, int) or not 1 <= output_limit <= 8000):
        raise ValueError('Report repair output limit must be an integer within policy maximum 8000')
    from services.insights.report_repair_contract import repair_schema
    scoped_schema, repair_contract = repair_schema(original_doc, targets=targets, allowed_ids=allowed,
        required_ids=required_ids, premise_scope=premise_scope,
        citation_only=bool((ctx.params.get('research_decisions') or {}).get('report_repair_citation_only')))
    result = await gateway.call('report_writer', ctx.prompt('semantic_report_statement_repair'),
        {'repair': {'structural_contract': repair_contract, 'original_document': original_doc, 'report_as_of': ctx.clock.as_of.isoformat(), 'editable_statement_indices': targets,
            'allowed_replacement_evidence_ids': allowed, 'numeric_diagnostics': hints, 'semantic_issues': semantic_issues,
            'editable_premise_indices': premise_scope, 'preserve_all_other_components_and_citation_ids': premise_scope is not None,
            'citation_only_preserve_all_wording': bool((ctx.params.get('research_decisions') or {}).get('report_repair_citation_only')),
            'required_citation_ids_for_corrected_statements': required_ids,
            'operational_feedback': (ctx.params.get('research_decisions') or {}).get('report_repair_feedback')},
            'evidence': {eid: {'verbatim_evidence': value,
                'source_published_at': candidates[eid].published_at.isoformat() if candidates[eid].published_at else None,
                'url': candidates[eid].url} for eid, value in pool.items()}},
        schema=scoped_schema, ref=ctx.ref(unit=source_product_id), view=ctx.view,
        overrides={'max_output_tokens': output_limit} if output_limit is not None else None)
    if isinstance(result, Abstain):
        return {'status': 'pending', 'reason': result.reason, 'detail': result.detail, 'source_product_id': source_product_id}
    repaired_doc = result.parsed.model_dump(mode='json')
    if len(repaired_doc['statements']) != len(ordered) or any(
            statement != ordered[index] for index, statement in enumerate(repaired_doc['statements']) if index not in targets):
        return {'status': 'blocked', 'reason': 'Model changed an uneditable statement', 'source_product_id': source_product_id}
    target_citations = {eid for index in targets for premise in repaired_doc['statements'][index]['premises']
                        for eid in premise['evidence_ids']}
    if not set(required_ids).issubset(target_citations):
        return {'status':'blocked','reason':'Model omitted an explicitly required eligible repair citation','source_product_id':source_product_id}
    if (ctx.params.get('research_decisions') or {}).get('report_repair_citation_only'):
        def wording(document):
            value = deepcopy(document)
            for statement in value['statements']:
                for premise in statement['premises']:
                    premise.pop('evidence_ids', None)
            return value
        if wording(original_doc) != wording(repaired_doc):
            return {'status':'blocked','reason':'Model changed wording during citation-only repair','source_product_id':source_product_id}
    if premise_scope is not None:
        for index, allowed_indices in premise_scope.items():
            before, after = ordered[index], repaired_doc['statements'][index]
            if ({k:v for k,v in before.items() if k != 'premises'} != {k:v for k,v in after.items() if k != 'premises'}
                    or len(before['premises']) != len(after['premises'])
                    or any((a['evidence_ids'] != b['evidence_ids'] or (i not in allowed_indices and a != b))
                           for i,(a,b) in enumerate(zip(before['premises'],after['premises'])))):
                return {'status':'blocked','reason':'Model left the exact premise-only repair scope','source_product_id':source_product_id}
    for index in targets:
        statement = repaired_doc['statements'][index]
        if statement['section'] != ordered[index]['section'] or any(
                eid not in pool for premise in statement['premises'] for eid in premise['evidence_ids']):
            return {'status': 'blocked', 'reason': 'Model left the declared replacement citation/section scope', 'source_product_id': source_product_id}
    draft = result_from_gateway(result, sections=heading_list, run_id=ctx.run_id, language=original['language'])
    return await _publish_rechecked(ctx, source_product_id, original, draft, heading_list, pack_ids, repaired=True)
