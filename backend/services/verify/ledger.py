"""Hash-chained ledgers (RC28): ``insight_ledger`` (every revision and publish), ``decision_log`` (frozen
forecasts) and ``frozen_alerts`` (exactly what was sent). ``verify_*`` recomputes the chain end to end."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from db.insight_models import DecisionLog, FrozenAlert, Insight, InsightLedger
from db.types import canonical_json, new_id, now, sha256

_LOCK_INSIGHT = 74_2026_17
_LOCK_DECISION = 74_2026_18


def _head(db, model):
    from infra.workspace import workspace_id
    db.check_scope()
    # The shared chain also commits private entries. Only its numeric head and
    # digest are needed to append; visible-row filters must not fork the chain.
    return db.connection().execute(select(model.seq, model.row_hash).where(
        model.workspace_id == workspace_id()).order_by(model.seq.desc()).limit(1)).first()


def _integrity_rows(db, model):
    from infra.workspace import workspace_id
    db.check_scope()
    # Integrity verification returns only a boolean/sequence, never hidden rows.
    return db.connection().execute(select(model).where(model.workspace_id == workspace_id()).order_by(model.seq))


def insight_payload(i: Insight) -> dict[str, Any]:
    return {"id": i.id, "revision": i.revision, "type": i.type, "claim": i.claim, "citations": i.citations,
            "exposure_paths": i.exposure_paths, "thesis_impacts": i.thesis_impacts, "forecast": i.forecast,
            "falsifier": i.falsifier, "tier": i.tier, "status": i.status, "field_status": i.field_status,
            "supersedes_id": i.supersedes_id, "change_kind": i.change_kind, "score_version": i.score_version, "features": i.features, "evidence_ids": i.evidence_ids,
            "audience_takes": i.audience_takes, "technical_detail": i.technical_detail, "confidence": i.confidence}


def append(db: Session, insight: Insight, event: str, *, prompt_keys: list[str] | None = None) -> InsightLedger:
    db.execute(text("select pg_advisory_xact_lock(:k)"), {"k": _LOCK_INSIGHT})
    last = _head(db, InsightLedger)
    prev = last.row_hash if last else ""
    payload_hash = sha256(insight_payload(insight))
    at = now()
    seq = (last.seq + 1) if last else 1
    row_hash = sha256(prev + "|" + canonical_json({"seq": seq, "insight": insight.id, "rev": insight.revision,
                                                   "event": event, "payload": payload_hash, "at": at.isoformat()}))
    row = InsightLedger(seq=seq, insight_id=insight.id, revision=insight.revision, event=event,
                        payload_hash=payload_hash, prompt_keys=prompt_keys or [], prev_hash=prev, row_hash=row_hash,
                        at=at)
    db.add(row)
    db.flush()
    return row


def verify_insight_ledger(db: Session) -> tuple[bool, int | None]:
    prev = ""
    for r in _integrity_rows(db, InsightLedger):
        expect = sha256(prev + "|" + canonical_json({"seq": r.seq, "insight": r.insight_id, "rev": r.revision,
                                                     "event": r.event, "payload": r.payload_hash,
                                                     "at": r.at.isoformat()}))
        if r.prev_hash != prev or r.row_hash != expect:
            return False, r.seq
        prev = r.row_hash
    return True, None


def payload_matches(db: Session, insight: Insight) -> bool:
    """Has the stored insight been edited since its last ledger entry?"""
    last = db.execute(select(InsightLedger).where(InsightLedger.insight_id == insight.id)
                      .order_by(InsightLedger.seq.desc()).limit(1)).scalar_one_or_none()
    return last is not None and last.payload_hash == sha256(insight_payload(insight))


def forward_anchor(at: datetime) -> datetime:
    """A date lower bound, not a guessed exchange session or holiday calendar."""
    date = at.astimezone(timezone.utc).date() + timedelta(days=1)
    return datetime.combine(date, datetime.min.time(), tzinfo=timezone.utc)


def freeze_forecast(db: Session, *, insight_id: str, t0: datetime, source: str = "single", agent: str | None = None,
                    prompt_ref: str | None = None, insight_type: str | None = None, ticker: str | None = None,
                    direction: str | None = None, p: float | None = None, horizon_days: int | None = None,
                    probability_event: str | None = None, session_anchor: str = 'explicit_session_date',
                    capture_key: str | None = None, shadow: bool = False
                    ) -> DecisionLog:
    if t0.tzinfo is None or t0.utcoffset() is None:
        raise ValueError('A frozen forecast requires a timezone-aware forward anchor')
    if p is not None:
        if isinstance(p, bool) or not isfinite(float(p)) or not 0 <= float(p) <= 1:
            raise ValueError('A probability must be an explicit finite number between zero and one')
        p = float(p)
    ticker = ticker.upper() if ticker else None
    db.execute(text("select pg_advisory_xact_lock(:k)"), {"k": _LOCK_DECISION})
    if capture_key:
        existing = db.scalar(select(DecisionLog).where(DecisionLog.insight_id == insight_id, DecisionLog.source == source,
            DecisionLog.capture_version == 2, DecisionLog.forecast_context['capture_key'].astext == capture_key).limit(1))
        if existing:
            if (existing.ticker, existing.direction, existing.p, existing.horizon_days, existing.forecast_context.get('probability_event')) != (
                    ticker, direction, p, horizon_days, probability_event):
                raise ValueError('A frozen finding revision cannot acquire different forecast inputs; publish a new revision')
            return existing
    last = _head(db, DecisionLog)
    prev = last.row_hash if last else ""
    seq = (last.seq + 1) if last else 1
    insight = db.get(Insight, insight_id)
    from services.agents_v2.tools.market import benchmark_for
    from services.investments.conditions import source as eligible_source
    at = now()
    t0 = t0.astimezone(timezone.utc)
    sources = [eligible_source(db, identifier, at, 36500, shared=True) for identifier in (insight.evidence_ids or [])[:30]] if insight else []
    if prompt_ref is None and source == 'single':
        entries = db.scalars(select(InsightLedger).where(InsightLedger.insight_id == insight_id).order_by(InsightLedger.seq.desc()).limit(20))
        prompt_ref = next((key for entry in entries for key in entry.prompt_keys or [] if key), None)
    context = {'probability_event': probability_event,
        'settlement_method': 'market_model_scaled_abnormal_return/v2', 'horizon_unit': 'trading_observations',
        'session_anchor': session_anchor, 'capture_key': capture_key, 'shadow': shadow,
        'flat_band': [-0.25, 0.25], 'benchmark': benchmark_for(ticker) if ticker else None,
        'story_id': insight.story_id if insight else None, 'entities': insight.entities if insight else [],
        'finding_revision': insight.revision if insight else None, 'evidence_ids': insight.evidence_ids if insight else [],
        'source_eligible': bool(insight and sources and len(insight.evidence_ids) <= 30 and all(sources)),
        'sample_inputs': bool(insight and ((insight.features or {}).get('sample') or insight.namespace.startswith('sample')))
            or any(item and item['sample_inputs'] for item in sources)}
    row = DecisionLog(namespace=insight.namespace if insight else "live:frontier", seq=seq, id=new_id("dec"), insight_id=insight_id, source=source, agent=agent,
                      prompt_ref=prompt_ref, insight_type=insight_type, ticker=ticker, direction=direction, p=p,
                      horizon_days=horizon_days, t0=t0, frozen_at=at, prev_hash=prev,
                      capture_version=2, forecast_context=context)
    row.row_hash = sha256(prev + '|' + canonical_json(decision_fields(row)))
    db.add(row)
    db.flush()
    db.info.setdefault('frozen_forecast_created_ids', set()).add(row.id)
    return row


def decision_fields(row) -> dict:
    fields = {'seq': row.seq, 'insight': row.insight_id, 'source': row.source, 'ticker': row.ticker,
        'direction': row.direction, 'p': row.p, 'h': row.horizon_days, 't0': row.t0.isoformat()}
    if row.capture_version == 2:
        fields.update(capture_version=2, context=row.forecast_context, namespace=row.namespace,
            agent=row.agent, prompt_ref=row.prompt_ref, insight_type=row.insight_type, frozen_at=row.frozen_at.isoformat())
    return fields


def verify_decision_log(db: Session) -> tuple[bool, int | None]:
    prev = ""
    for r in _integrity_rows(db, DecisionLog):
        fields = decision_fields(r)
        if r.prev_hash != prev or r.row_hash != sha256(prev + "|" + canonical_json(fields)):
            return False, r.seq
        prev = r.row_hash
    return True, None


def freeze_alert(db: Session, *, alert_id: str, insight_id: str, audience: str, body: str,
                 forecast: dict | None) -> FrozenAlert:
    row = db.get(FrozenAlert, alert_id)
    if row is not None:
        return row
    row = FrozenAlert(alert_id=alert_id, insight_id=insight_id, audience=audience, body=body, forecast=forecast,
                      row_hash=sha256({"a": alert_id, "b": body, "f": forecast}))
    db.add(row)
    db.flush()
    return row
