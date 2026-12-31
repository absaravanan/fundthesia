from typing import Literal

from pydantic import Field

from services.investments.contracts import Contract
from services.investments.review_contracts import Identifier


class AssumptionCheckRequest(Contract):
    fund_id: Identifier
    published_assumption_id: Identifier
    visibility: Literal["private", "workspace"] = "private"
    max_source_age_days: int = Field(default=120, ge=1, le=3650)
    idempotency_key: str = Field(min_length=8, max_length=200)
