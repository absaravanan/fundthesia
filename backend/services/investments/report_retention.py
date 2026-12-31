"""Current source access is required to release owner-private frozen research bundles."""
from fastapi import HTTPException

from db.types import now
from services.investments import conditions


def evidence_ids(inputs):
    """Read typed reference fields, never infer references from captured prose."""
    identifiers, pending, visited = set(), [inputs], 0
    while pending:
        value = pending.pop()
        visited += 1
        if visited > 100000:
            raise HTTPException(404, 'Private report source access cannot be established')
        if isinstance(value, dict):
            if value.get('source_kind') in ('approved_workspace_record', 'approved_participant_selection'):
                continue
            if value.get('kind') in ('source', 'evidence') and isinstance(value.get('id'), str):
                identifiers.add(value['id'])
            for key, child in value.items():
                if key == 'evidence_id' and isinstance(child, str):
                    identifiers.add(child)
                elif key in ('evidence_bundle', 'sources') and isinstance(child, list):
                    identifiers.update(item['id'] for item in child if isinstance(item, dict) and isinstance(item.get('id'), str))
                    pending.append(child)
                elif key == 'evidence_ids' and isinstance(child, list):
                    identifiers.update(item for item in child if isinstance(item, str))
                elif isinstance(child, (dict, list)):
                    pending.append(child)
        elif isinstance(value, list):
            pending.extend(child for child in value if isinstance(child, (dict, list)))
        if len(identifiers) > 2000:
            raise HTTPException(404, 'Private report source access cannot be established')
    return identifiers


def require_available(db, inputs, visibility, *, artifact="Private report"):
    # Approved workspace selections retain their explicit publication lifecycle.
    # A past knowledge cutoff never grants access to withdrawn private research.
    if visibility != 'private':
        return
    at = now()
    for identifier in sorted(evidence_ids(inputs)):
        if conditions.source(db, identifier, at, 36500) is None:
            raise HTTPException(404, f'{artifact} is unavailable because supporting source access changed')


def visible(items, render):
    """Omit unavailable records without suppressing integrity or operational errors."""
    result = []
    for item in items:
        try:
            result.append(render(item))
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
    return result


def visible_page(page, render):
    # The cursor still advances over the selected raw page, including hidden rows.
    # Never substitute another retained input or claim these are complete results.
    if isinstance(page, list):
        return visible(page, render)
    items = visible(page['items'], render)
    return {**page, 'items': items, 'unavailable_count': len(page['items']) - len(items)}


def require_calculation(db, inputs, visibility):
    require_available(db, inputs, visibility, artifact='Private calculation')
    if inputs.get('risk_dataset'):
        from services.investments import risk
        dataset = risk.get(db, inputs['risk_dataset']['id'], now())
        try:
            risk.source_check(db, dataset, now(), shared=visibility == 'workspace')
        except HTTPException as exc:
            if exc.status_code not in (403, 422):
                raise
            raise HTTPException(404, 'Saved calculation is unavailable under current return dataset rights') from exc
