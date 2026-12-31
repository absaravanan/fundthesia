"""Shared exact request and successful parsed-verdict binding for model text review."""
from db.types import sha256


def require_call(db, verdict, *, model, claims, quotes):
    from db.llm_models import LLMCall
    from services.llm.result_identity import parsed_digest
    from services.llm.roles import same_family_forbidden
    from services.verify import judge as t3
    from services.verify.provenance import model_for_call
    if (not isinstance(verdict, dict) or verdict.get("issues") != []
            or type(verdict.get("checked_lines")) is not int or not 1 <= len(claims) <= 50
            or len(quotes) != len(claims)):
        raise ValueError("complete successful judge observation unavailable")
    observed = model_for_call(db, verdict.get("judge_call_id"), run_id=verdict.get("judge_run_id"))
    call = db.get(LLMCall, verdict.get("judge_call_id")) if observed is not None else None
    inputs = t3.inputs_for(claims, [], writer_models=[model], claim_evidence=quotes)
    mode = verdict.get("review_mode", "source_claims")
    prompt, schema = t3.review_contract(mode)
    parsed = {"issues": [], "checked_indices": list(range(len(claims)))}
    if mode == "research_report":
        parsed["claim_reviews"] = verdict.get("claim_reviews")
        observed_verdict = schema.model_validate(parsed)
        if not t3.validate_report_reviews(observed_verdict, len(claims), quotes):
            raise ValueError("typed report review is incomplete or unsupported")
    if (not isinstance(model, str) or not model or call is None or observed != verdict.get("judge_model")
            or same_family_forbidden(observed, model) or call.prompt_ref != prompt.ref
            or (verdict.get("judge_profile") is not None and call.role != verdict["judge_profile"])
            or call.input_digest != sha256(inputs) or verdict.get("input_sha256") != call.input_digest
            or call.parsed_digest != parsed_digest(parsed)
            or verdict.get("claim_binding_sha256") != sha256({"claims": claims, "quotes": quotes})
            or verdict.get("checked_lines") != len(claims)):
        raise ValueError("judge differs from the exact original request or successful complete verdict")

