"""Original workspace/owner-scoped gateway observations; no administrative private-log bypass."""
from db.base import SessionLocal
from db.llm_models import LLMCall
from services.llm.result_identity import response_digest


def model_for_call(db, call_id, *, run_id):
    if not isinstance(call_id, str) or not isinstance(run_id, str):
        return None
    row = db.get(LLMCall, call_id)
    if row is None or row.run_id != run_id or row.outcome not in ("ok", "repaired") or not row.response_digest:
        return None
    return row.model if isinstance(row.model, str) and row.model else None


def agent_model(result):
    if (not isinstance(result, dict) or not isinstance(result.get("answer"), str)
            or not result["answer"].strip() or result.get("abstained") or result.get("stopped")
            or result.get("interrupt") or result.get("lint")):
        return None
    with SessionLocal() as db:
        model = model_for_call(db, result.get("answer_call_id"), run_id=result.get("run_id"))
        row = db.get(LLMCall, result.get("answer_call_id")) if model is not None else None
        if row is None:
            return None
        if result.get("structured_report") is not None:
            from services.insights.structured_report import bound_document
            from services.llm.result_identity import parsed_digest
            try:
                draft = bound_document(result)
            except (ValueError, TypeError):
                return None
            if (not isinstance(result.get("raw_answer"), str)
                    or row.response_digest != response_digest(result["raw_answer"], [])
                    or row.parsed_digest != parsed_digest(draft)):
                return None
        elif row.response_digest != response_digest(result["answer"], []):
            return None
    return model if model == result.get("answer_model") else None
