"""Monthly spend cap for paid connectors, kept in the connection cursor.

Usage is counted per calendar month in ``cursor["usage"]``. ``reserve`` is
called *before* a billable request and raises ``BudgetExceeded`` when the
request could cross the cap; the runtime then stops the sync cleanly after
committing the batches already read. ``spend`` records what was used.

Paid connectors share the same config fields:

* ``monthly_request_cap``  hard cap on billable units per month (0 = blocked)
* ``cost_per_request_usd`` unit price, used only for the estimate shown in
  run history and the cost model
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from infra.connectors.base import BudgetExceeded

BUDGET_SCHEMA: dict[str, Any] = {
    "monthly_request_cap": {
        "type": "integer",
        "title": "Monthly request cap",
        "description": "Hard cap on billable requests per calendar month. 0 blocks all paid calls.",
        "default": 0,
        "minimum": 0,
    },
    "cost_per_request_usd": {
        "type": "number",
        "title": "Cost per request (USD)",
        "description": "Unit price for the spend estimate. Check the vendor's current price list.",
        "default": 0.0,
        "minimum": 0,
    },
}


class MonthlyBudget:
    def __init__(self, label: str, cursor: dict[str, Any], config: dict[str, Any], now: datetime):
        self.label = label
        self.cap = int(config.get("monthly_request_cap") or 0)
        self.unit_cost = float(config.get("cost_per_request_usd") or 0.0)
        month = now.strftime("%Y-%m")
        usage = dict(cursor.get("usage") or {})
        if usage.get("month") != month:
            usage = {"month": month, "requests": 0, "est_cost_usd": 0.0}
        self.usage = usage

    @property
    def used(self) -> int:
        return int(self.usage.get("requests") or 0)

    def reserve(self, n: int = 1) -> None:
        if self.used + n > self.cap:
            raise BudgetExceeded(
                f"{self.label} monthly request cap reached: {self.used} + {n} > {self.cap} for {self.usage.get('month')}"
            )

    def spend(self, n: int = 1) -> None:
        self.usage["requests"] = self.used + n
        self.usage["est_cost_usd"] = round(self.usage["requests"] * self.unit_cost, 4)

    def snapshot(self) -> dict[str, Any]:
        return dict(self.usage)
