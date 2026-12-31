"""T4: publish gate per field — ``publishable | caveated | blocked``. A blocked forecast still ships the event,
without the call. Fields are gated by code from the verification record; nothing here asks a model.

Rules:
* ``claim``: publishable if T1–T3 passed; caveated if any number sat in the 1–10 % review band or the only source
  is social; blocked never ships (the item would have been dropped earlier).
* ``forecast``: blocked without a price panel for the ticker, with a ticker off the exposure map, when the
  debate is contested, or before ``min_settled`` forecasts have settled if the pack hides p until then
  (REVIEW_V4 D4, your open call: ``show_p_before_settled``).
* ``thesis_impacts``: blocked for a thesis id the pack does not define.
* ``audience_takes``: caveated when confidence < 0.4.
"""

from __future__ import annotations

from typing import Any

FIELDS = ("claim", "forecast", "thesis_impacts", "audience_takes", "falsifier")


def gate(insight: Any, *, has_price_panel: bool, allowed_tickers: set[str], thesis_ids: set[str],
         settled_forecasts: int = 0, min_settled: int = 30, show_p_before_settled: bool = False,
         review_numbers: list[str] | None = None) -> dict[str, str]:
    status: dict[str, str] = {}
    f = insight.features or {}
    status["claim"] = "caveated" if (review_numbers or f.get("source_tier") == "social") else "publishable"
    fc = insight.forecast
    if fc is None:
        status["forecast"] = "absent"
    elif not has_price_panel or fc.get("ticker", "").upper() not in allowed_tickers or f.get("contested"):
        status["forecast"] = "blocked"
    elif settled_forecasts < min_settled and not show_p_before_settled:
        status["forecast"] = "caveated"  # direction ships, p hidden in the UI until enough have settled
    else:
        status["forecast"] = "publishable"
    bad_theses = [t for t in (insight.thesis_impacts or []) if t.get("thesis") not in thesis_ids]
    status["thesis_impacts"] = "blocked" if bad_theses else "publishable"
    status["audience_takes"] = "caveated" if (insight.confidence or 0) < 0.4 else "publishable"
    status["falsifier"] = "publishable" if insight.falsifier else "absent"
    return status


def apply(insight: Any, status: dict[str, str]) -> None:
    """Blocked fields are removed from what ships; the event itself ships."""
    if status.get("forecast") == "blocked":
        insight.forecast = None
    if status.get("thesis_impacts") == "blocked":
        insight.thesis_impacts = []
    insight.field_status = status
    insight.status = "caveated" if "caveated" in status.values() else "verified"


class PublicationError(ValueError):
    pass


def require_publishable(db, insight, *, as_of=None) -> None:
    from db.data_models import Evidence
    from services.verify.ledger import payload_matches

    if insight is None or insight.status not in ("verified", "caveated", "published", "retracted"):
        raise PublicationError("only gated insights may be published")
    from db.workflow_privacy import workflow_is_private
    if workflow_is_private(db, insight.run_id):
        raise PublicationError("private research requires selected-insight publication with an evidence preview")
    if insight.change_kind != "retraction":
        if (insight.field_status or {}).get("claim") not in ("publishable", "caveated"):
            raise PublicationError("claim has no publish gate result")
        from sqlalchemy import select

        from db.insight_models import InsightLedger
        latest = db.execute(select(InsightLedger).where(InsightLedger.insight_id == insight.id)
                            .order_by(InsightLedger.seq.desc()).limit(1)).scalar_one_or_none()
        if latest is None or latest.event not in ("gated", "published") or not payload_matches(db, insight):
            raise PublicationError("insight has no matching publish gate ledger entry or changed after verification")
    if insight.change_kind != "retraction":
        from services.insights.exposure_scoring import require
        require(db, insight, as_of=as_of)
    if not insight.evidence_ids:
        raise PublicationError("publication requires evidence")
    for eid in insight.evidence_ids:
        ev = db.get(Evidence, eid)
        if ev is not None and ev.visibility != "workspace":
            raise PublicationError("private evidence requires an explicit selected-insight publication")
        if ev is None or (as_of is not None and (ev.available_at is None or ev.available_at > as_of)):
            raise PublicationError(f"missing or future evidence {eid}")
