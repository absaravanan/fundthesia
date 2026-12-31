"""Column helpers shared by every models module."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import TIMESTAMP, Column
from sqlalchemy.dialects.postgresql import JSONB  # noqa: F401  (re-export)


def now() -> datetime:
    return datetime.now(timezone.utc)


def TS(**kw: Any) -> Column:  # noqa: N802 - column factory
    return Column(TIMESTAMP(timezone=True), **kw)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def sha256(value: Any) -> str:
    data = value if isinstance(value, str) else canonical_json(value)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()
