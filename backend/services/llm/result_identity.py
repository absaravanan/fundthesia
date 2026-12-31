"""Gateway-observed result identities, not provider signatures or independent truth."""
from db.types import sha256


def response_digest(content, tool_calls):
    return sha256({"format": "gateway-response/v1", "content": content, "tool_calls": tool_calls or []})


def parsed_digest(parsed):
    if parsed is None:
        return None
    value = parsed.model_dump(mode="json") if hasattr(parsed, "model_dump") else parsed
    return sha256({"format": "gateway-parsed/v1", "value": value})
