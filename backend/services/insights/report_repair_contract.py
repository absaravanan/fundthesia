"""Bind full-document model repair to its immutable structural editing scope."""
from copy import deepcopy

from pydantic import ConfigDict, model_validator

from db.types import sha256
from services.insights.structured_report import ReportDraft

CONTRACT = 'scoped-full-report-repair/v1'


def repair_schema(original, *, targets, allowed_ids, required_ids=(), premise_scope=None, citation_only=False):
    """Return the same full ReportDraft shape with additional, never semantic, checks."""
    original = deepcopy(original)
    targets = frozenset(targets)
    allowed_ids, required_ids = frozenset(allowed_ids), frozenset(required_ids)
    premise_scope = deepcopy(premise_scope)
    binding = {'contract': CONTRACT, 'original': original, 'targets': sorted(targets),
        'allowed_ids': sorted(allowed_ids), 'required_ids': sorted(required_ids),
        'premise_scope': premise_scope, 'citation_only': bool(citation_only)}
    contract_digest = sha256(binding)

    class ScopedReportRepairDraft(ReportDraft):
        # Gateway interface/cache digests include this schema metadata. Two original
        # drafts or editing scopes can never share a structural-validation identity.
        model_config = ConfigDict(extra='forbid', json_schema_extra={
            'x-repair-contract': CONTRACT, 'x-repair-contract-digest': contract_digest})

        @model_validator(mode='after')
        def exact_scope(self):
            statements = self.model_dump(mode='json')['statements']
            before = original['statements']
            if len(statements) != len(before):
                raise ValueError(f'Keep exactly {len(before)} statements in original order')
            violations = []
            for index, (old, new) in enumerate(zip(before, statements)):
                if index not in targets:
                    if old != new:
                        violations.append(f'statement {index}: uneditable; copy original exactly')
                    continue
                if old['section'] != new['section']:
                    violations.append(f'statement {index}: section must remain unchanged')
                if any(eid not in allowed_ids for p in new['premises'] for eid in p['evidence_ids']):
                    violations.append(f'statement {index}: citation outside eligible replacement pool')
                if citation_only:
                    a, b = deepcopy(old), deepcopy(new)
                    for statement in (a, b):
                        for premise in statement['premises']:
                            premise.pop('evidence_ids', None)
                    if a != b:
                        violations.append(f'statement {index}: only citation IDs may change; preserve all wording')
                if premise_scope is not None:
                    allowed_premises = premise_scope[index]
                    if ({k: v for k, v in old.items() if k != 'premises'} !=
                            {k: v for k, v in new.items() if k != 'premises'}):
                        violations.append(f'statement {index}: preserve every non-premise component')
                    if len(old['premises']) != len(new['premises']):
                        violations.append(f'statement {index}: preserve premise count and order')
                    else:
                        for pindex, (a, b) in enumerate(zip(old['premises'], new['premises'])):
                            if a['evidence_ids'] != b['evidence_ids'] or (pindex not in allowed_premises and a != b):
                                violations.append(f'statement {index} premise {pindex}: preserve citations and uneditable text')
            cited = {eid for index in targets for p in statements[index]['premises'] for eid in p['evidence_ids']}
            missing = sorted(required_ids - cited)
            if missing:
                violations.append(f'editable statements {sorted(targets)}: missing required citations {missing}')
            if violations:
                raise ValueError('; '.join(violations))
            return self

    return ScopedReportRepairDraft, {'name': CONTRACT, 'digest': contract_digest}
