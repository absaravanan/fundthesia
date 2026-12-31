"""Complete source-bound checks for model prose, retaining workspace/owner access controls."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from db.types import canonical_json, sha256
from services.llm.types import Abstain
from services.verify import citations as t1
from services.verify.judge_receipts import require_call as _judge_call
from services.verify.lint import HEADING, lint

FORMAT = "workspace-written-verification/v1"


def evidence_values(db, ev_ids: Iterable[str]) -> list[Any]:
    from services.evidence.store import get_many
    return [e.value for e in get_many(db, list(ev_ids)).values()]


def _text(value):
    return value if isinstance(value, str) else canonical_json(value)


def _claim_inputs(text, values, required_sections, *, report_context=None, source_chronology=None, structured_components=None):
    if (not isinstance(text, str) or len(text) > 100000 or not isinstance(required_sections, (list, tuple))
            or len(required_sections) > 100 or any(not isinstance(name, str) or len(name) > 200 for name in required_sections)):
        raise ValueError("product claim inventory exceeds its typed bounds")
    fixed = {name.strip().casefold() for name in required_sections}
    claims, quotes, groups = [], [], []
    headings = []
    for line in text.splitlines():
        if not line.strip() or not any(character.isalnum() for character in line):
            continue
        heading = HEADING.match(line)
        if heading:
            level = len(line.lstrip().split(" ", 1)[0])
            headings = [(depth, title) for depth, title in headings if depth < level]
            headings.append((level, t1.EV.sub("", heading.group(1)).strip()))
            if heading.group(1).strip().casefold() in fixed:
                continue
        ids = list(dict.fromkeys(t1.EV.findall(line)))
        if not ids or any(eid not in values for eid in ids):
            raise ValueError("claim-specific source authority unavailable")
        claim = t1.EV.sub("", line).strip()
        components = (structured_components or {}).get(line)
        if structured_components is not None and components is None:
            raise ValueError("Rendered report line has no bound structured components")
        claim_payload = {"report_context": report_context, "section_path": [title for _, title in headings]}
        if components is not None:
            # The exact render is already bound to the gateway document. Send every
            # component once instead of duplicating its prose and citation IDs.
            claim_payload.update(writer_declared_components=components,
                render_contract="research-report-statements/v1")
        else:
            claim_payload["claim"] = claim
        claims.append(canonical_json(claim_payload) if report_context else claim)
        quotes.append([canonical_json({"evidence_id": eid, "verbatim_evidence": values[eid],
            "source_chronology": (source_chronology or {}).get(eid, {"status": "unknown"})})
            if report_context else _text(values[eid]) for eid in ids])
        groups.append(ids)
    if not claims or len(claims) > 50:
        raise ValueError("complete product claim inventory is empty or exceeds its bound")
    return claims, quotes, groups, sorted(fixed)


def _claim_checks(text, values, required_sections, *, as_of, structured_components=None):
    from services.verify.prose_checks import check_claims
    if structured_components is None:
        claims, _, groups, _ = _claim_inputs(text, values, required_sections)
        return {**check_claims(claims, groups, values, as_of=as_of), "format": "written-claim-checks/v1"}
    failures, reviews, statement_count, premise_count = [], [], 0, 0
    for line in text.splitlines():
        if not line.strip() or HEADING.match(line):
            continue
        component = structured_components.get(line)
        if component is None:
            raise ValueError("Unbound rendered statement in typed source checks")
        for index, premise in enumerate(component["premises"]):
            checked = check_claims([premise["text"]], [premise["evidence_ids"]], values, as_of=as_of)
            failures.extend({**failure, "claim_index": statement_count, "premise_index": index}
                for failure in checked["failures"])
            if checked["numeric_review_indices"]:
                reviews.append(statement_count)
            premise_count += 1
        statement_count += 1
    if not 1 <= statement_count <= 50:
        raise ValueError("Typed statement inventory is empty or exceeds its bounds")
    return {"format": "written-typed-premise-checks/v1", "as_of": as_of.isoformat(),
        "checked_claims": statement_count, "checked_premises": premise_count,
        "status": "failed" if failures else "passed", "failures": failures,
        "numeric_review_indices": sorted(set(reviews)),
        "scope": "Code checks cited factual premises individually. Complete model review still checks every component for embedded factual assertions and correct classification."}


async def judge_prose(text, values, *, required_sections, writer_result, ref, view=None,
                      report_context=None, source_chronology=None, judge_profile="judge_a"):
    from db.base import SessionLocal
    from services.verify import judge as t3
    from services.verify.provenance import agent_model
    status = {"required": True, "ran": False, "complete": False, "checked_lines": 0}
    if not isinstance(writer_result, dict) or not isinstance(writer_result.get("answer"), str):
        return {**status, "abstain": "writer_identity_unavailable"}
    model = agent_model(writer_result)
    if model is None:
        return {**status, "abstain": "writer_identity_unavailable"}
    structured_components = None
    if writer_result.get("structured_report") is not None:
        from services.insights.structured_report import components_by_line
        structured_components = components_by_line(writer_result)
    try:
        claims, quotes, groups, fixed = _claim_inputs(text, values, list(required_sections),
            report_context=report_context, source_chronology=source_chronology, structured_components=structured_components)
    except ValueError as exc:
        return {**status, "abstain": "claim_evidence_unavailable", "detail": str(exc)}
    review_mode = "research_report" if report_context else "source_claims"
    verdict = await t3.judge(claims, [], ref=ref, view=view, writer_models=[model], claim_evidence=quotes,
        review_mode=review_mode, judge_profile=judge_profile)
    if isinstance(verdict, Abstain):
        return {**status, "abstain": verdict.reason, "detail": verdict.detail}
    result = {"required": True, "ran": True, "complete": True, "checked_lines": len(claims),
        "writer_model": model, "judge_model": verdict._judge_model, "judge_profile": judge_profile, "judge_call_id": verdict._judge_call_id,
        "judge_run_id": ref["run_id"], "claim_binding_sha256": sha256({"claims": claims, "quotes": quotes}),
        "input_sha256": sha256(t3.inputs_for(claims, [], writer_models=[model], claim_evidence=quotes)),
        "claim_evidence_ids": groups, "required_sections": fixed,
        "report_context": report_context, "source_chronology": source_chronology,
        "issues": [issue.model_dump() for issue in verdict.issues]}
    if review_mode == "research_report":
        result.update(review_mode=review_mode, judge_prompt_ref=t3.REPORT_JUDGE_PROMPT.ref,
            claim_reviews=[row.model_dump() for row in verdict.claim_reviews])
    if not verdict.issues:
        try:
            with SessionLocal() as db:
                _judge_call(db, result, model=model, claims=claims, quotes=quotes)
        except (ValueError, PermissionError):
            return {**status, "abstain": "judge_result_binding_unavailable"}
    return result


def _passed(verdict):
    return (isinstance(verdict, dict) and verdict.get("required") is True and verdict.get("ran") is True
        and verdict.get("complete") is True and type(verdict.get("checked_lines")) is int
        and 1 <= verdict["checked_lines"] <= 50 and verdict.get("issues") == [] and not verdict.get("abstain"))



async def check(db, text: str, *, pack_ids: list[str], required_sections: Iterable[str],
                falsifier_sections: Iterable[str] = (), extra_values: Iterable[Any] = (), judge: bool = False,
                ref: dict[str, Any] | None = None, view: Any = None, lang: str = "en", writer_result=None,
                footer: str | None = None, judge_profile: str = "judge_a") -> dict[str, Any]:
    from db.base import SessionLocal
    from db.types import now
    from services.evidence.render import render_footnotes
    from services.evidence.store import get_many
    from services.workflow.clock import CURRENT_CLOCK
    required_sections, falsifier_sections = tuple(required_sections), tuple(falsifier_sections)
    if not isinstance(text, str) or len(text) > 100000:
        raise ValueError("product text exceeds its verification bound")
    if footer not in (None, "_Research, not investment advice._", "_Recherche, keine Anlageberatung._"):
        raise ValueError("undeclared product footer")
    clock = CURRENT_CLOCK.get()
    cutoff = clock.as_of if clock else now()
    # A separate scoped read does not retain the caller's source locks over the model await.
    with SessionLocal() as read_db:
        sources = get_many(read_db, pack_ids)
        values = {eid: e.value for eid, e in sources.items() if e.available_at and e.available_at <= cutoff}
        chronology = {}
        from services.evidence.snapshots import for_evidence
        for eid, evidence in sources.items():
            entry = {"evidence_id": eid, "url": evidence.url,
                "source_published_at": evidence.published_at.isoformat() if evidence.published_at else None,
                "evidence_available_at": evidence.available_at.isoformat() if evidence.available_at else None}
            # Rehydrate the version known at extraction; never consult later mutable metadata.
            source = for_evidence(read_db, evidence, as_of=cutoff)
            if clock and clock.mode == "retrospective" and evidence.source_item_id:
                from db.platform_models import SourceItem
                from services.evidence.snapshots import as_of as snapshot_as_of
                item = read_db.get(SourceItem, evidence.source_item_id)
                source = snapshot_as_of(read_db, item, clock) if item else None
                expected_hash = (evidence.meta or {}).get("source_content_hash")
                if source is not None and (not expected_hash or source.content_hash != expected_hash):
                    source = None
            if evidence.kind == "quote" and (source is None or not isinstance(evidence.value, str)
                    or evidence.value not in (source.text or "")):
                values.pop(eid, None)
            if source is not None:
                for name in ("first_seen_at", "fetched_at"):
                    value = getattr(source, name, None)
                    entry[name] = value.isoformat() if value else None
                entry["stored_age_context"] = {key: str(source.meta[key])[:1200] for key in (
                    "older_source_year", "coverage_limitation", "publication_date_status") if key in (source.meta or {})}
            entry["retrospective"] = (evidence.meta or {}).get("retrospective")
            chronology[eid] = entry
    report_context = {"as_of": cutoff.isoformat(), "clock_mode": clock.mode if clock else "live",
        "interpretation": "Chronology is review context, not additional factual evidence authority. Evaluate each claim in its report section and at this cutoff. Relative future language in Coming up must be supported as future at the report cutoff, not merely at an older source date. Publication and capture dates differ; unknown dates do not prove freshness. Section headings and conditional premises are part of the claim framing."}
    missing = set(pack_ids) - values.keys()
    cleaned, stripped = t1.strip_unknown(text, pack_ids)
    lr = lint(cleaned, required_sections=required_sections, pack_ids=pack_ids,
              pack_values=[] if judge else [*values.values(), *extra_values],
              falsifier_sections=falsifier_sections, strict_prose=judge)
    if missing:
        lr.problems.append("source evidence is unavailable at the verification cutoff")
        lr.ok = False
    code_checks = None
    if judge:
        try:
            components = None
            if isinstance(writer_result, dict) and writer_result.get("structured_report") is not None:
                from services.insights.structured_report import components_by_line
                components = components_by_line(writer_result)
            code_checks = _claim_checks(cleaned, values, required_sections, as_of=cutoff, structured_components=components)
            if code_checks["status"] != "passed":
                lr.problems.append("claim-specific deterministic checks failed")
                lr.ok = False
        except ValueError:
            lr.problems.append("complete claim/source inventory unavailable")
            lr.ok = False
    verdict = {"required": bool(judge), "ran": False, "complete": False}
    if judge and lr.ok:
        if not isinstance(writer_result, dict) or writer_result.get("answer") != text:
            verdict["abstain"] = "writer_text_identity_unavailable"
        else:
            verdict = await judge_prose(cleaned, values, required_sections=required_sections,
                writer_result=writer_result, ref={"run_id": writer_result.get("run_id"), **(ref or {})}, view=view,
                report_context=report_context, source_chronology=chronology, judge_profile=judge_profile)
    # Revalidate source access after the await; private sources stay private under WorkspaceSession.
    current = get_many(db, pack_ids)
    retained = len(current) == len(set(pack_ids)) and all(current[eid].value == values.get(eid) for eid in current)
    rendered = render_footnotes(db, cleaned, lang=lang)
    body = rendered["text"] + ("\n\n" + footer if footer else "")
    if len(body) > 100000:
        lr.problems.append("rendered product exceeds its verification bound")
        lr.ok = False
    ok = lr.ok and retained and not stripped and not rendered["stripped"] and (not judge or _passed(verdict))
    verification = {"format": FORMAT, "stripped": stripped + rendered["stripped"], "t3": verdict,
        "writer_text_digest": sha256(text), "checked_text_digest": sha256(cleaned), "body_digest": sha256(body),
        "source_ids": sorted(set(pack_ids)), "code_checks": code_checks}
    if judge and ok:
        from services.evidence.store import put
        writer = {key: writer_result.get(key) for key in ("run_id", "answer_model", "answer_call_id")}
        if writer_result.get("structured_report") is not None:
            writer["structured_report"] = writer_result["structured_report"]
            writer["raw_answer_digest"] = sha256(writer_result["raw_answer"])
        proof_value = {"format": FORMAT, "body_digest": sha256(body), "writer": writer,
            "writer_text_digest": sha256(text), "judge_digest": sha256(verdict),
            "code_checks_digest": sha256(code_checks), "source_ids": sorted(set(pack_ids))}
        proof = put(db, kind="feature", value=proof_value, producer="code:written-verification/v1",
            available_at=cutoff, inputs=sorted(set(pack_ids)), run_id=(ref or {}).get("run_id"))
        verification.update(writer=writer, authority_evidence_id=proof.id)
    return {"ok": ok, "lint": {"ok": lr.ok, "problems": lr.problems, "bullets": lr.bullets},
        "verify": verification, "body": body, "cited": rendered["cited"]}


def require_written_verification(db, product):
    """Legacy or modified model drafts must be regenerated, never retrospectively approved."""
    if product.writer == "code":
        return
    verify = product.verify or {}
    if (verify.get("format") != FORMAT or verify.get("body_digest") != sha256(product.body)
            or not _passed(verify.get("t3")) or (verify.get("code_checks") or {}).get("status") != "passed"):
        raise ValueError("model product lacks its original complete verification")
    from db.data_models import Evidence
    identity = verify.get("authority_evidence_id")
    proof = db.get(Evidence, identity) if identity in (product.evidence_ids or []) else None
    expected = {"format": FORMAT, "body_digest": sha256(product.body), "writer": verify.get("writer"),
        "writer_text_digest": verify.get("writer_text_digest"), "judge_digest": sha256(verify.get("t3")),
        "code_checks_digest": sha256(verify.get("code_checks")), "source_ids": verify.get("source_ids")}
    if proof is None or proof.producer != "code:written-verification/v1" or proof.value != expected:
        raise ValueError("original written-product attestation unavailable")


def evidence_ids(sources, checked):
    proof = checked["verify"].get("authority_evidence_id")
    return list(dict.fromkeys([*sources, *([proof] if proof else [])]))
