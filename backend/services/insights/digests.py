"""Evidence-bound audience reports. Model-owned packs use a configurable dossier writer and complete review.

Unavailable or rejected model output remains blocked and retryable. Legacy packs retain their configured code fallback.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from db.base import SessionLocal
from db.insight_models import Product
from db.types import new_id
from db.workflow_models import DigestRun
from services.insights import agent_call
from services.insights.product_checks import check
from services.verify.lint import NOTHING_MATERIAL

IDEAS = {"en": "ideas", "de": "ideen"}
FOOTER = {"en": "_Research, not investment advice._", "de": "_Recherche, keine Anlageberatung._"}
TEXT = {
    "en": {"none": "Nothing this period.", "falsifier": "falsifier", "title": "{aud} weekly digest {period}",
           "verdict": "verdict"},
    "de": {"none": "In diesem Zeitraum nichts.", "falsifier": "Falsifikator", "title": "{aud} Wochenbericht {period}",
           "verdict": "Urteil"},
}


def code_digest(pack: dict[str, Any], *, audience: str, language: str, definition: dict | None = None) -> str:
    """Deterministic digest from the pack: every bullet carries the insight's evidence ids."""
    from services.workspaces.audiences import sections
    lens = definition or {"presentation": "generic"}
    secs, t = sections(lens, language), TEXT[language]
    defaults = sections({"presentation": lens.get("presentation", "generic")}, language)
    ins = pack["insights"]

    def cite(i: dict) -> str:
        return " ".join(f"[{e}]" for e in i["evidence"][:2])

    def bullets(rows: list[str]) -> str:
        return "\n".join(rows) if rows else t["none"]

    if lens.get("presentation") == "investment":
        top = ins[:1]
        body = {
            defaults[0]: bullets([f"- {i['claim']} {cite(i)}" for i in top]),
            defaults[1]: bullets([f"- {i['claim']} ({i['type']}, {i['tier']}) {cite(i)}" for i in ins[1:8]]),
            defaults[2]: "\n".join(f"{c['due'] or '—'}: {c['text']}" for c in pack["coming_up"]) or t["none"],
            defaults[3]: bullets([f"- {', '.join(i['exposure']) or i['type']}: {i['claim']}; {t['falsifier']}: "
                              f"{i['falsifier']} {cite(i)}" for i in ins if i.get("falsifier") and i["exposure"]][:4]),
            defaults[4]: "\n".join(f"{g['source']}: {g['reason']}" for g in pack["coverage_gaps"]) or t["none"],
            defaults[5]: "\n".join(f"{w['ticker']} {w['direction']}" for w in pack["what_we_got_wrong"]) or t["none"],
        }
    elif lens.get("presentation") == "technical":
        body = {
            defaults[0]: bullets([f"- {i['claim']} {cite(i)}" for i in ins[:8]]),
            defaults[1]: bullets([f"- {t['verdict']}: {(i.get('take') or {}).get('adopt', 'n/a')} — {i['claim']} {cite(i)}"
                              for i in ins if (i.get("take") or {}).get("adopt") not in (None, "n/a")][:6]),
            defaults[2]: bullets([f"- {i['claim']} {cite(i)}" for i in ins if i["type"] == "pricing"][:4]),
            defaults[3]: bullets([f"- {i['claim']} {cite(i)}" for i in ins if i["type"] == "research"][:4]),
            defaults[4]: "\n".join(f"{g['source']}: {g['reason']}" for g in pack["coverage_gaps"]) or t["none"],
        }
    else:
        body = {defaults[0]: bullets([f"- {i['claim']} {cite(i)}" for i in ins[:8]])}
    # Custom headings retain evidence-backed findings without positional assumptions.
    findings = bullets([f"- {i['claim']} {cite(i)}" for i in ins[:8]])
    return "\n\n".join(f"# {heading}\n{body.get(heading, findings)}" for heading in secs)


async def build_digest(*, audience: str, as_of: datetime, days: int = 7, language: str = "en",
                       run_id: str | None = None, digest_key: str | None = None, writer: str = "note_writer",
                       use_writer: bool = True, budget_usd: float | None = None, view: Any = None,
                       context: Any = None) -> dict[str, Any]:
    from services.insights import semantic
    from services.insights.products.note import evidence_pack
    from services.workflow.clock import Clock
    from services.workflow.ledgers import claim_digest
    from services.workspaces.audiences import definition, sections
    model_owned = context is not None and semantic.enabled(context)
    cfg = semantic.settings(context) if model_owned else {}
    structured = model_owned and bool(cfg.get("report_structured", False)) and not cfg.get("report_source_only", False)
    namespace = context.namespace if context is not None else None
    language = language if language in ("en", "de") else "en"
    key = digest_key or f"{audience}_weekly{'_de' if language == 'de' else ''}"
    if namespace and namespace.startswith("replay:"):
        key = f"{key}:{namespace}"
    period = as_of.date().isoformat()
    partial_week = bool(context is not None and context.clock.mode == "retrospective" and days < 7)
    period_label = period + (f" (partial week: {days} days)" if partial_week else "")
    with SessionLocal() as db:
        lens = definition(db, audience)
        secs = sections(lens, language)
        if not claim_digest(db, date=period, digest_key=key):
            prev = db.query(Product).filter(Product.key == key, Product.period == period).first()
            return {"skipped": "already built", "product_id": prev.id if prev else None}
        pack = evidence_pack(db, audience=audience, start=as_of - timedelta(days=days), end=as_of, namespace=namespace, model_owned=model_owned,
            clock=context.clock if context is not None else None,
            selected_decisions=tuple(cfg.get("report_selection_decisions", ("alert", "digest"))))
        if model_owned:
            from services.evidence.store import put
            context_value = {"period_start": (as_of - timedelta(days=days)).isoformat(), "period_end": as_of.isoformat(),
                "days": days, "partial_week": partial_week, "clock_mode": context.clock.mode, "limitations": "Partial retained-source coverage; not complete market coverage or a historical live-detection claim.",
                "coverage_gaps": pack["coverage_gaps"], "pending_research": pack["pending_research"],
                "coverage_context": pack["coverage_context"],
                "watch_history_unavailable": pack["watch_history_unavailable"],
                "recorded_corrections": pack["what_we_got_wrong"], "scheduled_items": pack["coming_up"],
                "finding_dates": {i["id"]: i["published_at"] for i in pack["insights"]}}
            context_ev = put(db, kind="feature", value=context_value, producer="code:report-context/v2", available_at=as_of, run_id=run_id)
            pack["report_context"] = {**context_value, "evidence_id": context_ev.id}
            pack["evidence_ids"] = [*pack["evidence_ids"], context_ev.id]
        db.commit()
    fals = (IDEAS[language],) if lens["presentation"] == "investment" else ()
    used, fallback, res = "code", None, {}
    if not pack["insights"]:
        incomplete = bool(pack.get("pending_research")) or bool(pack.get("coverage_gaps"))
        empty_status = "pending" if incomplete else "nothing_material"
        body = ("Research is incomplete: source coverage or model processing remains pending. No conclusion that nothing material happened is available."
                if incomplete else f"{NOTHING_MATERIAL}: no findings were selected for this audience in the retained coverage window.")
        with SessionLocal() as db:
            prod = Product(id=new_id("prd"), **({"namespace": namespace} if namespace else {}), kind="digest", key=key, audience=audience, period=period,
                           title=TEXT[language]["title"].format(aud=lens["name"], period=period_label),
                           body=body, sections={}, evidence_ids=[], insight_ids=[], lint={"ok": True},
                           language=language, status=empty_status, run_id=run_id, writer="code",
                           published_at=None if incomplete else as_of)
            db.add(prod)
            if incomplete:
                db.query(DigestRun).filter(DigestRun.date == period, DigestRun.digest_key == key).delete()
            db.commit()
            return {"product_id": prod.id, "status": prod.status, "writer": "code"}
    if use_writer:
        lang_name = "German (Deutsch); keep the section headings exactly as given" if language == "de" else "English"
        # The model receives the full report-context evidence once in its dossier.
        # Repeating it inside the brief (and again nested inside pack) inflated
        # reservation bounds and obscured the single authoritative scoped record.
        brief_pack = {"namespace": pack["namespace"], "insights": [{"id": i["id"], "claim": i["claim"], "evidence": i["evidence"],
                "audience_decision": (i.get("selection") or {}).get("decision")} for i in pack["insights"]],
            "report_context": {"evidence_id": pack["report_context"]["evidence_id"]}} if model_owned else pack
        brief = (f"Write the {lens['name']} research digest for the {days}-day window ending {period} in {lang_name}. "
                 f"Audience purpose: {lens['description']}. "
                 f"Sections (markdown # headings, in this order): {', '.join(secs)}. Every bullet cites [ev-…]; "
                 f"every idea names a {TEXT[language]['falsifier']}. Use only this pack and the supplied evidence dossier:\n{brief_pack}")
        if partial_week:
            brief += "\nThis is a partial week, not a full seven-day report. State the exact retained day count in Coverage gaps using the supplied report-context citation."
        if model_owned and semantic.settings(context).get("report_source_only"):
            brief += ("\nFinal source-only output contract: at most FOUR bullets across the entire report; "
                "at most ONE Coverage gaps bullet. Use the report context's exact stated limitation of partial retained-source coverage; "
                "do not infer that scoped no-data attempts are incomplete or that a provider returned no records. "
                "Prior audience takes and finding falsifiers are model suggestions, not source evidence. "
                "For this bounded correction leave Ideas and Adopt/trial/ignore empty. "
                "Leave Coming up empty unless a cited specific event date is after this report's end. "
                "Omit relative old promises. All required headings stay present.")
        clock = context.clock if context is not None else Clock.replay(as_of) if as_of < datetime.now(as_of.tzinfo) else Clock.live()
        if model_owned:
            from services.evidence.store import get_many
            from services.llm.types import Abstain
            with SessionLocal() as db:
                dossier = {eid: ev.value for eid, ev in get_many(db, pack["evidence_ids"]).items()}
            from services.insights.structured_report import ReportDraft, numeric_repair_candidates, result_from_gateway
            repair_source = cfg.get("report_repair_product_id")
            if repair_source:
                if not structured:
                    raise ValueError("Retained report repair requires the structured path")
                from services.insights.report_revalidation import retained_draft
                with SessionLocal() as db:
                    previous = db.get(Product, str(repair_source))
                    if previous is None or previous.audience != audience or previous.language != language:
                        raise ValueError("Repair product must match this report audience and language")
                    prior_writer, _, _ = retained_draft(db, previous, namespace=namespace)
                    prior_failures = (previous.verify.get("code_checks") or {}).get("failures") or []
                    hints = numeric_repair_candidates(prior_writer["structured_report"], prior_failures, pack, dossier)
                brief += ("\nRepair the retained draft below using the CURRENT complete evidence inventory. "
                    "Keep valid useful analysis; fix or omit unsupported premises. The structural quantity matches "
                    "are retrieval hints only, not proof of subject/period support. Select exact source citations "
                    "yourself; an amount-only span also needs its scope/context citation. Do not preserve an old "
                    "citation merely because it was in the prior draft. All output must pass the full checks again. "
                    f"\nRetained draft: {prior_writer['structured_report']['document']}\nNumeric diagnostics: {hints}")
            report_schema = ReportDraft if structured else None
            report_prompt = cfg.get("report_structured_prompt", "semantic_report_structured") if structured else cfg.get("report_prompt", "semantic_report")
            try:
                result = await context.llm({"brief": brief, "evidence": dossier},
                    prompt=report_prompt, profile=cfg.get("report_profile", "writer"), unit=key, schema=report_schema)
            except Exception as exc:
                result = Abstain(reason=f"writer unavailable:{type(exc).__name__}")
            out = None if isinstance(result, Abstain) else {"answer": result.content,
                "answer_model": result.model, "answer_call_id": result.call_id, "run_id": context.run_id}
            why = result.reason if isinstance(result, Abstain) else "ok"
            if out is not None and structured:
                try:
                    out = result_from_gateway(result, sections=secs, run_id=context.run_id, language=language)
                except (ValueError, TypeError):
                    out, why = None, "structured report render contract rejected"
            writer = "llm_dossier_writer"
        else:
            out, why = await agent_call.call(writer, brief, evidence_pack=pack["evidence_ids"], clock=clock,
                                             parent_run=run_id, budget_usd=budget_usd, view=view)
        if out is not None:
            with SessionLocal() as db:
                res = await check(db, out["answer"], pack_ids=pack["evidence_ids"], required_sections=secs,
                                  falsifier_sections=fals, lang=language, judge=model_owned, writer_result=out,
                                  ref=({"run_id": run_id, "workflow": context.workflow, "step": context.step_id}
                                       if context is not None else {"run_id": run_id}), view=view, footer=FOOTER[language] if model_owned else None,
                                  judge_profile=cfg.get("report_review_profile", "judge_a"))
                db.commit()
            if model_owned and not res["ok"]:
                for attempt in range(max(0, min(2, int(cfg.get("report_repair_attempts", 1))))):
                    failures = {"lint": res["lint"], "code_checks": res["verify"].get("code_checks"),
                        "review": {key: res["verify"].get("t3", {}).get(key) for key in
                            ("issues", "abstain", "detail", "claim_reviews")}}
                    repair_brief = (brief + "\nRevise the prior draft to address EVERY validation issue below. "
                        "Delete unsupported claims or cite the exact evidence supporting them. Distinguish publication date "
                        "from event date. Empty sections are allowed. Keep conditional implications explicitly conditional. "
                        f"\nPrior draft:\n{out['answer']}\nValidation:\n{failures}")
                    try:
                        repair = await context.llm({"brief": repair_brief, "evidence": dossier},
                            prompt=report_prompt, profile=cfg.get("report_profile", "writer"),
                            unit=f"{key}:repair:{attempt}", schema=report_schema)
                    except Exception:
                        break
                    if isinstance(repair, Abstain):
                        break
                    out = {"answer": repair.content, "answer_model": repair.model,
                        "answer_call_id": repair.call_id, "run_id": context.run_id}
                    if structured:
                        try:
                            out = result_from_gateway(repair, sections=secs, run_id=context.run_id, language=language)
                        except (ValueError, TypeError):
                            break
                    with SessionLocal() as db:
                        res = await check(db, out["answer"], pack_ids=pack["evidence_ids"], required_sections=secs,
                            falsifier_sections=fals, lang=language, judge=True, writer_result=out,
                            ref=({"run_id": run_id, "workflow": context.workflow, "step": context.step_id}
                                       if context is not None else {"run_id": run_id}), view=view, footer=FOOTER[language],
                            judge_profile=cfg.get("report_review_profile", "judge_a"))
                        db.commit()
                    if res["ok"]:
                        break
            used = writer if res["ok"] else "code"
            fallback = None if res["ok"] else "lint"
        else:
            fallback = why
    if used == "code" and model_owned:
        res = {"ok": False, "body": "Report generation is pending: the model response was unavailable or did not pass evidence validation.",
               "lint": {**res.get("lint", {}), "ok": False, "reason": fallback or "model writer required"},
               "verify": res.get("verify", {})}
    elif used == "code":
        with SessionLocal() as db:
            res = await check(db, code_digest(pack, audience=audience, language=language, definition=lens),
                              pack_ids=pack["evidence_ids"], required_sections=secs, falsifier_sections=fals,
                              lang=language)
    status = "published" if res["ok"] else "blocked"
    with SessionLocal() as db:
        prod = Product(id=new_id("prd"), **({"namespace": namespace} if namespace else {}), kind="digest", key=key, audience=audience, period=period,
                       title=TEXT[language]["title"].format(aud=lens["name"], period=period_label),
                       body=res["body"] if model_owned else f"{res['body']}\n\n{FOOTER[language]}",
                       sections={"pack": {k: v for k, v in pack.items() if k != "evidence_ids"}, "fallback": fallback,
                           "repaired_from": cfg.get("report_repair_product_id")},
                       evidence_ids=list(dict.fromkeys([*pack["evidence_ids"], *([res["verify"]["authority_evidence_id"]] if res["verify"].get("authority_evidence_id") else [])])), insight_ids=pack["insight_ids"], lint=res["lint"],
                       verify=res["verify"], language=language, status=status, run_id=run_id, writer=used,
                       published_at=as_of if status == "published" else None)
        db.add(prod)
        if status == "blocked":
            db.query(DigestRun).filter(DigestRun.date == period, DigestRun.digest_key == key).delete()
        db.commit()
        return {"product_id": prod.id, "status": status, "writer": used, "lint": res["lint"], "fallback": fallback}
