"""Bounded, run-owned stage snapshots. Never infer a filtering decision from a count."""
from __future__ import annotations

import re
from typing import Any

MAX_RECORDS = 10000
MAX_STRING = 8000
MAX_NODES = 100000
_SECRET = re.compile(r"password|secret|authorization|api[_-]?key|access[_-]?token|bearer|cookie", re.I)


def snapshot(value: Any, contract: str | None = None) -> dict:
    """Preserve record values at the stage boundary, with explicit truncation/redaction."""
    from services.workflow.preset import encode
    value = encode(value)
    truncated = False
    redacted = False
    remaining = MAX_NODES

    def safe(v, depth=0):
        nonlocal truncated, redacted, remaining
        remaining -= 1
        if remaining < 0 or depth > 12:
            truncated = True
            return '[trace limit reached]'
        if isinstance(v, str):
            if len(v) > MAX_STRING:
                truncated = True
                return v[:MAX_STRING] + '…'
            return v
        if isinstance(v, dict):
            result = {}
            for k, item in list(v.items())[:500]:
                if _SECRET.search(str(k)):
                    result[str(k)] = '[redacted]'
                    redacted = True
                else:
                    result[str(k)] = safe(item, depth + 1)
            truncated |= len(v) > 500
            return result
        if isinstance(v, (list, tuple)):
            truncated |= len(v) > MAX_RECORDS
            return [safe(item, depth + 1) for item in v[:MAX_RECORDS]]
        if v is None or isinstance(v, (bool, int, float)):
            return v
        return safe(str(v), depth + 1)

    values = value if isinstance(value, list) else ([] if value is None else [value])
    records = [safe(v) for v in values[:MAX_RECORDS]]
    truncated |= len(values) > MAX_RECORDS
    return {'recorded': True, 'contract': contract, 'shape': 'list' if isinstance(value, list) else 'none' if value is None else 'value',
            'total': len(values), 'records': records, 'truncated': truncated, 'redacted': redacted}


def decisions(db, run_id: str, step: str) -> list[dict]:
    from sqlalchemy import select
    from db.workflow_models import ItemStage
    rows = {(r.unit_kind, r.unit_id): {'unit_kind': r.unit_kind, 'unit_id': r.unit_id, 'status': r.status,
             'drop_reason': r.drop_reason, 'output_ref': r.output_ref, 'cost_usd': r.cost_usd}
            for r in db.scalars(select(ItemStage).where(ItemStage.run_id == run_id, ItemStage.step == step)
                                .order_by(ItemStage.unit_kind, ItemStage.unit_id).limit(MAX_RECORDS + 1))}
    from db.insight_models import SuppressionLog
    for r in db.scalars(select(SuppressionLog).where(SuppressionLog.run_id == run_id, SuppressionLog.step == step)
                        .order_by(SuppressionLog.created_at, SuppressionLog.id).limit(MAX_RECORDS + 1)):
        key = (r.unit_kind, r.unit_id)
        if key not in rows:
            rows[key] = {'unit_kind': r.unit_kind, 'unit_id': r.unit_id, 'status': 'dropped', 'drop_reason': r.reason}
        rows[key].setdefault('exclusions', []).append({'rule': r.rule, 'reason': r.reason})
    return list(rows.values())



def freeze_decisions(db, row) -> None:
    trace = dict((row.detail or {}).get('trace') or {})
    if trace.get('version') != 1:
        return
    rows = decisions(db, row.run_id, row.step)
    trace['decisions'] = rows[:MAX_RECORDS]
    trace['decisions_truncated'] = len(rows) > MAX_RECORDS
    row.detail = {**row.detail, 'trace': trace}


def definition(db, run) -> tuple[dict, str]:
    body = (run.params or {}).get('__preset_body__')
    if body:
        return body, 'run_snapshot'
    from services.config.store import get_version
    try:
        pack, rest = run.preset.split('/', 1)
        key, version = rest.rsplit('@', 1)
        return get_version(db, pack, 'preset', key, int(version)).body, 'pinned_preset'
    except (KeyError, ValueError, LookupError):
        return {}, 'unavailable'


def flow_definition(db, run) -> dict:
    body, source = definition(db, run)
    def as_list(v):
        return [v] if isinstance(v, str) else list(v or [])
    return {'source': source, 'name': body.get('name', run.preset), 'description': body.get('description', ''),
            'steps': [{'id': s['id'], 'block': s.get('block', s['id']),
                       'depends_on': list(dict.fromkeys(as_list(s.get('depends_on')) + as_list(s.get('input_from')))),
                       'input_from': as_list(s.get('input_from')), 'fan_out': bool(s.get('fan_out'))}
                      for s in body.get('steps', [])]}
