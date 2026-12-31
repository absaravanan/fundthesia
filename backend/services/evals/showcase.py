"""``cli showcase`` → ``docs/showcase.md`` (plan M9 "proof"): five insights with what happened next.

Selection (by code, so nobody cherry-picks by hand): published/verified insights, ranked by tier, then by whether
something happened next (a settled forecast, a follow-up confirmed or refuted, a correction), then by recency.
"What happened next" is only what the database records: settled outcomes S_h and bucket, follow-ups closed,
corrections. Misses are shown as misses."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select

import settings
from db.insight_models import Alert, Correction, DecisionLog, FollowUp, Insight
from services.evals.ranking import TIER_RANK


def _next(db, ins: Insight) -> dict[str, Any]:
    dec = db.execute(select(DecisionLog).where(DecisionLog.insight_id == ins.id, DecisionLog.settled_at.is_not(None))
                     .order_by(DecisionLog.seq)).scalars().all()
    fus = db.execute(select(FollowUp).where(FollowUp.insight_id == ins.id,
                                            FollowUp.status.in_(("confirmed", "refuted")))).scalars().all()
    cor = db.execute(select(Correction).where(Correction.superseded_id == ins.id)).scalars().all()
    alerts = db.execute(select(Alert).where(Alert.insight_id == ins.id, Alert.status == "sent")).scalars().all()
    return {"settled": [{"source": d.source, "ticker": d.ticker, "direction": d.direction, "p": d.p,
                         **{k: (d.outcome or {}).get(k) for k in ("S_h", "bucket", "hit", "horizon", "abstain")}}
                        for d in dec],
            "follow_ups": [{"kind": f.kind, "text": f.text, "status": f.status} for f in fus],
            "corrections": [{"kind": c.kind, "note": c.note} for c in cor],
            "alerts": [{"audience": a.audience, "sent_at": a.sent_at.isoformat() if a.sent_at else None} for a in alerts]}


def select_top(db, n: int = 5) -> list[dict[str, Any]]:
    rows = db.execute(select(Insight).where(Insight.status.in_(("published", "verified", "caveated")))).scalars().all()
    cands = []
    for i in rows:
        nx = _next(db, i)
        has_next = bool(nx["settled"] or nx["follow_ups"] or nx["corrections"])
        cands.append((TIER_RANK.get(i.tier or "low", 9), not has_next,
                      -(i.available_at or i.created_at).timestamp(), i, nx))
    cands.sort(key=lambda t: t[:3])
    return [{"insight": t[3], "next": t[4]} for t in cands[:n]]


def render(picks: list[dict[str, Any]], *, generated: datetime) -> str:
    lines = ["# Showcase: five insights and what happened next", "",
             f"_Generated {generated.date()} by `python -m services.cli showcase` from the database; selection is by "
             "code (tier, then whether an outcome is recorded, then recency)._", ""]
    if not picks:
        lines += ["No verified insights in this database yet. Run `make backfill` (live data, user-gated) or "
                  "`make demo`, let settlement run, then regenerate.", ""]
        return "\n".join(lines)
    for k, p in enumerate(picks, 1):
        i, nx = p["insight"], p["next"]
        lines += [f"## {k}. {i.claim}", "",
                  f"- **Type / tier:** {i.type} / {i.tier} · available {i.available_at.date() if i.available_at else '?'}"
                  f" · status {i.status}",
                  f"- **Why flagged:** {i.tier_rationale or 'see why-flagged'}",
                  f"- **Evidence:** {', '.join((i.evidence_ids or [])[:4]) or '—'}"]
        if i.forecast:
            f = i.forecast
            lines.append(f"- **Forecast:** {f.get('ticker')} {f.get('direction')} over {f.get('horizon_days')}d, "
                         f"p={f.get('p')}")
        lines.append("- **What happened next:**")
        if not (nx["settled"] or nx["follow_ups"] or nx["corrections"]):
            lines.append("  - nothing recorded yet (forecast pending or no forecast)")
        for d in nx["settled"]:
            if d.get("abstain"):
                lines.append(f"  - {d['source']} forecast on {d['ticker']}: not graded ({d['abstain']})")
            else:
                lines.append(f"  - {d['source']} forecast {d['ticker']} {d['direction']}: S_h={d['S_h']} "
                             f"({d['bucket']}) over {d['horizon']}d → **{'hit' if d['hit'] else 'miss'}**")
        for f in nx["follow_ups"]:
            lines.append(f"  - {f['kind']} {f['status']}: {f['text'][:160]}")
        for c in nx["corrections"]:
            lines.append(f"  - {c['kind']}: {c['note'][:160]}")
        lines.append("")
    return "\n".join(lines)


def write(db, path: Path | None = None, *, n: int = 5) -> dict[str, Any]:
    path = path or settings.ROOT / "docs" / "showcase.md"
    picks = select_top(db, n)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(picks, generated=datetime.now(timezone.utc)))
    return {"path": str(path), "insights": [p["insight"].id for p in picks]}
