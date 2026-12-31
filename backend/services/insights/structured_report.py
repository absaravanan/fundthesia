"""Typed report statements with a reproducible rendering, never semantic code decisions."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FORMAT = 'research-report-statements/v1'


class SupportedPremise(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=900)
    evidence_ids: list[str] = Field(min_length=1, max_length=6)

    @field_validator('text')
    @classmethod
    def single_line(cls, value):
        if '\n' in value or '\r' in value or '[ev-' in value:
            raise ValueError('Premise must be plain single-line text; citations belong in evidence_ids')
        return value

    @field_validator('evidence_ids')
    @classmethod
    def evidence_keys(cls, values):
        from services.verify.citations import EV
        if any(EV.fullmatch(value) is None for value in values):
            raise ValueError('Invalid evidence identifier')
        return list(dict.fromkeys(values))


class ReportStatement(BaseModel):
    model_config = ConfigDict(extra='forbid')
    section: str = Field(min_length=1, max_length=200)
    premises: list[SupportedPremise] = Field(min_length=1, max_length=3)
    conditional_interpretation: str | None = Field(max_length=700)
    proposed_test: str | None = Field(max_length=700)
    falsifier: str | None = Field(max_length=500)

    @field_validator('section', 'conditional_interpretation', 'proposed_test', 'falsifier')
    @classmethod
    def single_line(cls, value):
        if value is not None and ('\n' in value or '\r' in value or '[ev-' in value):
            raise ValueError('Components must be single-line text without embedded citation syntax')
        return value

    @model_validator(mode='after')
    def complete_proposal(self):
        if (self.proposed_test or self.conditional_interpretation) and not self.falsifier:
            raise ValueError('A proposed test or conditional interpretation requires a falsifier')
        return self


class ReportDraft(BaseModel):
    model_config = ConfigDict(extra='forbid')
    statements: list[ReportStatement] = Field(min_length=1, max_length=6)


def line(statement: ReportStatement, language="en") -> str:
    premises = ' '.join(f"{p.text} {' '.join(f'[{eid}]' for eid in p.evidence_ids)}" for p in statement.premises)
    labels = ('Quellenbelege', 'Bedingte Interpretation', 'Vorgeschlagener Test', 'Hypothetischer Falsifikator') if language == 'de' else ('Source premises', 'Conditional interpretation', 'Analyst-proposed test', 'Hypothetical falsifier')
    parts = [f'- {labels[0]}: {premises}']
    if statement.conditional_interpretation:
        parts.append(f'{labels[1]}: {statement.conditional_interpretation}')
    if statement.proposed_test:
        parts.append(f'{labels[2]}: {statement.proposed_test}')
    if statement.falsifier:
        parts.append(f'{labels[3]}: {statement.falsifier}')
    return ' '.join(parts)


def render(draft: ReportDraft, sections: list[str], language="en") -> str:
    if not sections or len(sections) > 100 or len(set(sections)) != len(sections):
        raise ValueError('Invalid configured report sections')
    if any(statement.section not in sections for statement in draft.statements):
        raise ValueError('Statement uses an unconfigured report section')
    if language not in ('en', 'de') or len({line(s, language) for s in draft.statements}) != len(draft.statements):
        raise ValueError('Unsupported language or ambiguous duplicate report statements')
    return '\n\n'.join(f"# {section}\n" + '\n'.join(line(s, language) for s in draft.statements if s.section == section)
        for section in sections)


def result_from_gateway(result, *, sections, run_id, language="en"):
    draft = ReportDraft.model_validate(result.parsed)
    return {'answer': render(draft, list(sections), language), 'raw_answer': result.content,
        'answer_model': result.model, 'answer_call_id': result.call_id, 'run_id': run_id,
        'structured_report': {'format': FORMAT, 'document': draft.model_dump(mode='json'), 'sections': list(sections), 'language': language}}


def bound_document(result):
    metadata = result.get('structured_report')
    if not isinstance(metadata, dict) or metadata.get('format') != FORMAT:
        raise ValueError('Unknown report render contract')
    draft = ReportDraft.model_validate(metadata.get('document'))
    sections = metadata.get('sections')
    if not isinstance(sections, list) or any(not isinstance(s, str) or len(s) > 200 for s in sections):
        raise ValueError('Invalid report section inventory')
    if render(draft, sections, metadata.get("language", "en")) != result.get('answer'):
        raise ValueError('Report prose differs from its typed writer document')
    return draft


def components_by_line(result):
    draft = bound_document(result)
    return {line(statement, result["structured_report"].get("language", "en")): statement.model_dump(mode='json') for statement in draft.statements}


def numeric_repair_candidates(document, failures, pack, dossier):
    """Value/unit matches are retrieval hints, never entailment or automatic citation changes."""
    from services.verify import numbers
    draft = ReportDraft.model_validate(document['document'])
    ordered = [statement for section in document['sections'] for statement in draft.statements if statement.section == section]
    hints = []
    for failure in failures:
        index = failure.get('claim_index')
        if not isinstance(index, int) or not 0 <= index < len(ordered):
            continue
        cited = {eid for premise in ordered[index].premises for eid in premise.evidence_ids}
        same_findings = [finding for finding in pack['insights'] if cited.intersection(finding['evidence'])]
        eligible = {eid for finding in same_findings for eid in finding['evidence'] if eid in dossier}
        for detail in failure.get('numeric_details', []):
            expression = detail.get('expression', '')
            candidates = []
            for eid in sorted(eligible):
                matched = numbers.check_text(expression, [dossier[eid]], ok=0)
                if matched and all(result.verdict == 'pass' for result in matched):
                    candidates.append(eid)
            hints.append({'claim_index': index, 'expression': expression,
                'same_finding_quantity_matches': candidates,
                'meaning': 'Exact parsed value/unit/currency match only. The model must verify subject, period and context before choosing citations; code has not rebound them.'})
    return hints
