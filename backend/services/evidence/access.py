"""Current access gates for retained private evidence, independent of replay time."""
from fastapi import HTTPException

from db.data_models import Evidence
from db.platform_models import SourceItem

INVESTMENT_TOOLS = {'get_portfolio_snapshot', 'list_investment_inputs', 'compare_expectation',
    'portfolio_read', 'portfolio_action', 'task', 'get_thesis_assumptions', 'run_valuation', 'run_portfolio_scenario', 'get_investment_run', 'draft_investment_decision'}


def require_workflow_sources(db, run_id):
    """Generic task/file readers inherit private investment step source rights."""
    if not run_id:
        return
    from sqlalchemy import or_, select
    query = select(Evidence).where(Evidence.run_id == run_id, Evidence.visibility == 'private',
        or_(*(Evidence.producer.like('step:' + kind + '.%') for kind in ('valuation', 'scenarios', 'reports'))))
    for row in db.scalars(query):
        require_current_sources(db, row)


def require_private_access(db, evidence):
    if evidence.visibility != 'private':
        return
    require_current_sources(db, evidence)


def require_current_sources(db, evidence):
    """Private artifacts also inherit current access to workspace source inputs.

    This is an access check, not a claim that source-free manual evidence is a
    qualified financial observation. Published selections use their own lifecycle.
    """
    pending, seen, scheduled = [(evidence, 0)], set(), {evidence.id}
    edges = 0
    while pending:
        row, depth = pending.pop()
        if row.id in seen:
            continue
        seen.add(row.id)
        if depth > 20 or len(seen) > 2000:
            raise HTTPException(404, 'Private evidence source access cannot be established')
        if row.source_item_id:
            source = db.get(SourceItem, row.source_item_id)
            if source is None or (source.meta or {}).get('deleted'):
                raise HTTPException(404, 'Private evidence is unavailable under current source access')
        require_investment_access(db, row)
        parents = row.inputs or []
        if not isinstance(parents, list) or len(parents) > 2000:
            raise HTTPException(404, 'Private evidence ancestry exceeds the read budget')
        for identifier in parents:
            edges += 1
            if edges > 10000 or not isinstance(identifier, str) or len(identifier) > 200:
                raise HTTPException(404, 'Private evidence ancestry exceeds the read budget')
            if identifier in scheduled:
                continue
            scheduled.add(identifier)
            if len(scheduled) > 2000:
                raise HTTPException(404, 'Private evidence ancestry exceeds the read budget')
            parent = db.get(Evidence, identifier)
            if parent is None:
                raise HTTPException(404, 'Private evidence ancestry is unavailable')
            pending.append((parent, depth + 1))


def require_investment_access(db, row):
    """Captured financial payloads keep the current rights of their source inputs."""
    if row.visibility != 'private' or not isinstance(row.value, dict):
        return
    if row.producer == 'tool:read_chat_attachment':
        from services.chat import attachments
        payload = row.value.get('output') or {}
        attachments.get(db, payload.get('attachment_id'))
    workflow = (row.value.get('schema') == 'investment_workflow/v1'
        and row.producer.startswith(('step:valuation.', 'step:scenarios.', 'step:reports.')))
    investment_tool = row.producer in {'tool:' + name for name in INVESTMENT_TOOLS}
    if not workflow and not investment_tool:
        return
    if row.producer in ('tool:portfolio_read', 'tool:portfolio_action'):
        from services.investments.chat_operations import retained_access
        retained_access(db, row.value)
    from services.investments import report_performance, report_retention
    if row.producer == 'tool:task':
        # Specialist citations may refer to accepted snapshots and other
        # authorized tool outputs. They remain citation parents, not newly
        # qualified reported financial observations. The outer ancestry walk
        # rechecks every parent and any source withdrawals.
        citations = report_retention.evidence_ids((row.value or {}).get('output') or {})
        if not citations <= set(row.inputs or []):
            raise HTTPException(404, 'Specialist result has unbound citation parents')
        from services.investments.chat_operations import retained_access
        structured = ((row.value or {}).get('output') or {}).get('structured') or {}
        retained_access(db, {'calculation_result_ids': structured.get('calculation_result_ids', [])})
        return
    report_retention.require_available(db, row.value, 'private', artifact='Private investment evidence')
    payload = row.value.get('payload' if workflow else 'output')
    if not isinstance(payload, dict):
        return
    inputs = payload.get('inputs')
    if isinstance(inputs, dict):
        report_retention.require_calculation(db, inputs, 'private')
        # Provider display rights and nested scenario dataset rights apply to
        # report workflow copies as well as the saved report reader.
        report_performance.authority(db, inputs)
