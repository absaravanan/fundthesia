"""Bounded Message Batch identities and complete, unambiguous terminal result sets."""
from __future__ import annotations

import json
import re

MAX_REQUESTS = 10000
MAX_RESULT_BYTES = 32 * 1024 * 1024
MAX_LINE_BYTES = 1024 * 1024
RESULT_FORMAT = "batch-result/v2"


class BatchProtocolError(ValueError):
    pass


def requests_by_id(requests):
    if not isinstance(requests, list) or not 0 < len(requests) <= MAX_REQUESTS:
        raise BatchProtocolError("batch requires a nonempty bounded request list")
    indexed = {}
    for request in requests:
        cid = request.get("custom_id") if isinstance(request, dict) else None
        if not isinstance(cid, str) or not cid or len(cid) > 200 or cid in indexed:
            raise BatchProtocolError("batch request identities are invalid or duplicated")
        indexed[cid] = request
    return indexed


def endpoint(provider_id, *, results=False):
    if not isinstance(provider_id, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,200}", provider_id) is None:
        raise BatchProtocolError("provider batch identity is invalid")
    return "https://api.anthropic.com/v1/messages/batches/" + provider_id + ("/results" if results else "")


def parse_results(text, expected):
    if len(text.encode("utf-8")) > MAX_RESULT_BYTES:
        raise BatchProtocolError("batch results exceed the complete-response bound")
    records = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        if len(line.encode("utf-8")) > MAX_LINE_BYTES:
            raise BatchProtocolError("batch result line exceeds its complete-record bound")
        try:
            record = json.loads(line)
        except (ValueError, RecursionError) as exc:
            raise BatchProtocolError("batch result JSON is malformed") from exc
        cid = record.get("custom_id") if isinstance(record, dict) else None
        if not isinstance(cid, str) or cid not in expected or cid in records:
            raise BatchProtocolError("batch result identities are unknown or duplicated")
        result = record.get("result")
        if not isinstance(result, dict) or result.get("type") not in {"succeeded", "errored", "canceled", "expired"}:
            raise BatchProtocolError("batch result type is invalid")
        records[cid] = result
    if set(records) != set(expected):
        raise BatchProtocolError("batch result identities are incomplete")
    return records


def usage_observation(result):
    """Read model/usage without consuming or retaining generated message text."""
    msg = result.get("message")
    if (not isinstance(msg, dict) or not isinstance(msg.get("model"), str)
            or not 0 < len(msg["model"]) <= 200):
        raise BatchProtocolError("successful batch result lacks an observed model")
    usage = msg.get("usage")
    if not isinstance(usage, dict):
        raise BatchProtocolError("successful batch result lacks observed usage")
    values = {key: usage.get(key, 0) for key in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
    if ("input_tokens" not in usage or "output_tokens" not in usage
            or any(type(value) is not int or not 0 <= value <= 2**31 - 1 for value in values.values())):
        raise BatchProtocolError("batch token usage is incomplete or invalid")
    if values["cache_creation_input_tokens"]:
        raise BatchProtocolError("batch cache-creation price attribution is unavailable")
    return msg, values


def message(result):
    """Return observed text/model/usage only when all required provider fields are typed."""
    msg, values = usage_observation(result)
    blocks = msg.get("content")
    if not isinstance(blocks, list) or any(not isinstance(block, dict) for block in blocks):
        raise BatchProtocolError("batch message content is invalid")
    content = "".join(block["text"] for block in blocks if block.get("type") == "text" and isinstance(block.get("text"), str))
    return msg, values, content
