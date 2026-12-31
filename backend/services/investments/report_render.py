"""Deterministic meeting-brief renderer; numbers originate in frozen typed inputs."""
import re
from decimal import Decimal, localcontext

from db.types import sha256

VERSION = "investment-meeting-brief/v9"


def numeric_provenance_valid(inputs, body, verification):
    """Validate the frozen ledger independently of future renderer changes."""
    try:
        for claim in verification["numeric_claims"]:
            path = claim["input_path"]
            if not re.fullmatch(r"[a-zA-Z_]\w*(?:\[\d+\]|\.[a-zA-Z_]\w*)*", path):
                return False
            value = inputs
            for token in re.findall(r"[a-zA-Z_]\w*|\d+", path):
                value = value[int(token)] if isinstance(value, list) else value[token]
            if str(value) != claim["input_value"]:
                return False
            if claim["method"] in ("fraction_times_100", "fraction_times_100_points"):
                with localcontext() as context:
                    context.prec = 60
                    rendered = format(Decimal(str(value)) * 100, ".4f").rstrip("0").rstrip(".") + (" pp" if claim["method"] == "fraction_times_100_points" else "%")
            elif claim["method"] == "exact_frozen_value":
                rendered = str(value)
            else:
                return False
            if rendered != claim["rendered_value"] or rendered not in body:
                return False
        return True
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
        return False


def text(value):
    value = " ".join(str(value if value is not None else "Unavailable").split())
    return re.sub(r"([\\`*_{}\[\]<>#|])", r"\\\1", value)


def render(inputs):
    numbers = []

    def number(path, value, *, percentage=False, points=False):
        if value is None:
            return "Unavailable"
        if percentage or points:
            with localcontext() as context:
                context.prec = 60
                result = format(Decimal(str(value)) * 100, ".4f").rstrip("0").rstrip(".") + (" pp" if points else "%")
        else:
            result = str(value)
        numbers.append({"input_path": path, "input_value": str(value), "rendered_value": result,
            "method": "fraction_times_100_points" if points else "fraction_times_100" if percentage else "exact_frozen_value"})
        return result

    snapshot, coverage = inputs["snapshot"], inputs["snapshot"]["coverage"]
    lines = [f"# {text(inputs['title'])}", "", f"Fund: {text(inputs['fund']['name'])}",
        f"Visibility: {text(inputs['visibility'])}", f"Reporting window: {inputs['period_start']} to {inputs['knowledge_cutoff']}",
        f"Holdings effective: {snapshot['effective_at']} · Recorded: {snapshot['recorded_at']}",
        f"Holdings source: {text(snapshot['source_name'])} · Base currency: {text(snapshot['base_currency'])}",
        "", "**Sample inputs are present in this report.**" if inputs["sample_inputs"] else "Sample inputs were not identified in the selected records.",
        f"Coverage: {text(coverage['holdings_scope'])} · Freshness: {text(coverage['freshness_status'])}",
        "", "> This is selected investment research and human review material. It is not trade authorization, a prediction, or an official performance record.",
        "", "## Material developments"]
    actions = {row["finding_id"]: row for row in inputs["actions"]}
    if not inputs["findings"]:
        lines.append("No findings were selected. This does not establish that no material developments occurred.")
    for index, finding in enumerate(inputs["findings"]):
        relevance = finding["relevance"]
        lines.extend(["", f"### {text(finding['claim'])}", f"Finding revision: {finding['revision']} · Evidence status: {text(finding['status'])}",
            f"Fund review priority: {text(relevance['review_priority'])} · Qualitative direction: {text(relevance['direction'])}", text(relevance["reason"])])
        if finding["outside_period"]:
            lines.append("Background context: this finding predates the reporting window.")
        for exposure_index, exposure in enumerate(relevance["exposures"]):
            weight = number(f"findings[{index}].relevance.exposures[{exposure_index}].weight", exposure["weight"], percentage=True)
            lines.append(f"- {text(exposure['instrument_name'])}: {text(exposure['holding_status'])}; snapshot weight {weight}; economic direction {text(exposure['fund_direction'])}.")
        action = actions.get(finding["id"])
        if action:
            lines.extend([f"Accountable action: {text(action['kind'])} · {text(action['record_id'])}", f"Report author's linkage rationale: {text(action['rationale'])}"])
        else:
            lines.append("Off-portfolio candidate; no portfolio action was selected." if relevance["review_priority"] == "low" else "No accountable action selected; saving this report is blocked.")
        if finding["quotes"]:
            for quote in finding["quotes"]:
                lines.extend([f"> Frozen source quotation: {text(quote['value'])}", f"> Source: {text(quote['source_title'])}; available {quote['available_at']}."])
        else:
            lines.append("Coverage limitation: no eligible source quotation was selected for this finding.")
    lines.extend(["", "## Challenged assumptions and expectation checks"])
    if not inputs["assumptions"]:
        lines.append("No approved assumptions were selected; thesis coverage is not complete.")
    for assumption_index, assumption in enumerate(inputs["assumptions"]):
        payload = assumption["payload"]
        lines.extend(["", f"### {text(payload['title'])}", f"Importance: {text(payload.get('importance'))} · Human conviction: {text(payload.get('conviction'))}",
            text(payload.get("statement")), f"Would be invalidated by: {text(payload.get('invalidation'))}",
            f"Analyst rationale (judgment): {text(payload.get('rationale'))}",
            f"Authored by {text(assumption['authored_by'])}; approved by {text(assumption['approved_by'])}; review due {payload.get('review_due_at')}."])
        event = payload.get('event_expectation')
        if event:
            lines.append(f"Frozen event expectation: {text(event['entity_id'])} · {text(event['event_key'])} · expected status {text(event['expected_status'])} effective no later than {text(event['not_after'])}. Missing evidence remains unknown; this is an analyst assumption, not an established forecast.")
        expected_range = (payload.get('expectation') or {}).get('expected_range')
        if expected_range:
            lower = number(f'assumptions[{assumption_index}].payload.expectation.expected_range.lower', expected_range['lower'])
            upper = number(f'assumptions[{assumption_index}].payload.expectation.expected_range.upper', expected_range['upper'])
            expected_value = payload['expectation']['value']
            point = number(f'assumptions[{assumption_index}].payload.expectation.value.value', expected_value['value'])
            lines.append(f"Point expectation: {point}; inclusive expected range: {lower} to {upper} {text(expected_value.get('currency') or expected_value['unit'])}. Analyst-entered interval; no probability interpretation.")
        for finding in inputs["findings"]:
            for impact in finding["relevance"]["affected_assumptions"]:
                if impact["id"] == assumption["id"]:
                    lines.append(f"- Attributable evidence assessment: {text(impact['effect'])}; {text(impact['rationale'])}")
    for index, check in enumerate(inputs["observation_checks"]):
        result = check["result"]
        actual = number(f"observation_checks[{index}].result.actual", result["actual"])
        expected = number(f"observation_checks[{index}].result.expected.value", result["expected"]["value"])
        delta = number(f"observation_checks[{index}].result.absolute_delta", result["absolute_delta"])
        relative = number(f"observation_checks[{index}].result.relative_delta", result["relative_delta"], percentage=True)
        lines.extend(["", f"**{text(result['assumption_title'])}: recorded financial check**", text(result["explanation"]),
            f"Actual {actual}; frozen expected {expected} {text(result['expected'].get('currency') or result['expected']['unit'])}; absolute delta {delta}; relative delta {relative}.",
            f"Period: {result['metric']['period']['start']} to {result['metric']['period']['end']}; accounting basis {text(result['metric']['accounting_basis'])}; consolidation {text(result['metric']['consolidation_scope'])}.",
            f"Check cutoff: {check['knowledge_cutoff']}; source freshness limit {result['max_source_age_days']} days. Human conviction is unchanged."])
        if result.get('expected_range'):
            lower = number(f'observation_checks[{index}].result.expected_range.lower', result['expected_range']['lower'])
            upper = number(f'observation_checks[{index}].result.expected_range.upper', result['expected_range']['upper'])
            lines.append(f"Inclusive frozen expected range: {lower} to {upper}; observation position: {text(result.get('range_position') or 'unavailable')}. Deltas above use the explicit point expectation.")
        if check["newer_inputs_recorded"]:
            lines.append("A newer observation was already recorded at the report cutoff; this check is historical context.")
        if result["sample_inputs"]:
            lines.append("Sample financial inputs. This check does not establish investment performance.")
    known_weight = number("snapshot.coverage.known_weight_fraction", coverage.get("known_weight_fraction"), percentage=True)
    undisclosed_weight = number("snapshot.coverage.undisclosed_weight_fraction", coverage.get("undisclosed_weight_fraction"), percentage=True)
    lines.extend(["", "## Portfolio exposure", "", f"Method: accepted snapshot weights; {text(coverage['holdings_scope'])}.",
        f"Known weight: {known_weight} · Undisclosed weight: {undisclosed_weight}.",
        "Coverage describes the full accepted snapshot, before report selections. Undisclosed holdings remain unknown; imported weights are not normalized.",
        "Price and FX coverage has not been reconciled. These holdings weights are not realized contributions or total-fund returns.",
        "", "| Instrument | Currency | Snapshot weight |", "| --- | --- | --- |"])
    for index, position in enumerate(snapshot["positions"]):
        lines.append(f"| {text(position['name'])} | {text(position['currency'])} | {number(f'snapshot.positions[{index}].weight', position['weight'], percentage=True)} |")
    lines.extend(["", "## Decisions selected"])
    if not inputs["decisions"]:
        lines.append("No decision records were selected.")
    for index, decision in enumerate(inputs["decisions"]):
        payload = decision["payload"]
        rationale_label = "Agent-assisted draft rationale (judgment)" if payload.get('authored_by_agent') else "Analyst rationale (judgment)"
        lines.extend(["", f"### {text(payload['title'])}", f"Record type: {text(decision['source_kind'])} · Action: {text(payload.get('action'))}",
            f"{rationale_label}: {text(payload.get('rationale'))}", f"Expected outcome (judgment): {text(payload.get('expected_outcome'))}"])
        if payload.get('authored_by_agent'):
            lines.append(f"Draft origin: agent {text(payload['authored_by_agent'])}; owner {text(decision.get('authored_by') or payload.get('owner_id'))}. Agent-originated text does not establish human approval; the selected record type preserves its review status.")
        if payload.get("proposed_weight") is not None:
            lines.append(f"Hypothetical proposed weight: {number(f'decisions[{index}].payload.proposed_weight', payload['proposed_weight'], percentage=True)}. This is a research proposal, not an executed holding.")
        lines.extend([f"- Alternative considered: {text(value)}" for value in payload.get("alternatives", [])])
        lines.extend([f"- Risk recorded: {text(value)}" for value in payload.get("risks", [])])
        if payload.get("snapshot_id") and payload["snapshot_id"] != snapshot["id"]:
            lines.append("This decision used a different accepted snapshot. Its proposal has not been rebased onto the report portfolio.")
    lines.extend(["", "## Accountable reviews"])
    if not inputs["reviews"]:
        lines.append("No human review items were selected.")
    for review in inputs["reviews"]:
        lines.extend([f"- **{text(review['title'])}** — {text(review['status'])}; owner {text(review['assignee_name'])}; due {review['due_at']}; priority {text(review['priority'])}."])
        if review.get("resolution"):
            lines.append(f"  Recorded resolution: {text(review['resolution'])}; reason: {text(review['resolution_reason'])}.")
        if not review["assignee_active"]:
            lines.append("  Current assignee membership is unavailable or read-only; reassignment needs review.")
    lines.extend(["", "## Near-term catalysts and recorded conditions"])
    if not inputs["occurrences"]:
        lines.append("No monitor occurrences were selected. Unselected or unobserved catalysts are outside this report's scope.")
    for occurrence in inputs["occurrences"]:
        lines.extend([f"- **{text(occurrence['monitor_title'])}** — occurrence review {text(occurrence['state'])}; recorded {occurrence['recorded_at']}.",
            f"  Frozen evaluation: {text(occurrence['evaluation']['result']['explanation'])}"])
    from services.investments.report_model_render import render as render_models
    lines.extend(render_models(inputs, text, number))
    from services.investments.report_performance_render import render as render_performance
    lines.extend(render_performance(inputs, text, number))
    lines.extend(["", "## Coverage and limitations"])
    lines.extend(f"- {text(value)}" for value in dict.fromkeys([*coverage["limitations"], *inputs["limitations"]]))
    lines.extend(["", "## Frozen input register", f"Renderer: {VERSION}", f"Selected snapshot: {snapshot['id']}",
        "The report preserves selected source revisions, typed computed values, and attributable human statements. It does not independently verify numerical claims inside quoted source or analyst prose."])
    body = "\n".join(lines) + "\n"
    return body, {"ok": True, "method": VERSION, "numeric_claims": numbers,
        "body_hash": sha256(body), "inputs_hash": sha256(inputs),
        "scope": "Deterministic rendering and numeric provenance; not investment validation or source fact checking"}
