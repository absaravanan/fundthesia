"""Today (home): ranked feed per audience lens, noise funnel, banners (stale / budget / replay), right rail, search.

Model-owned workspaces display retained audience decisions; legacy results keep their original ranking provenance.
Every read accepts ``as_of`` (replay mode): only insights with ``available_at <= as_of`` are returned.
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select, text

from api.common import VISIBLE, audience_definition, cards, parse_as_of, sort_key
from db.base import SessionLocal
from db.insight_models import Alert, Insight, Product, SuppressionLog, Watchlist
from db.kg_models import Node
from db.platform_models import Connection, SourceItem
from services.auth import Principal, current_principal
from services.kg.queries import held_tickers
from services.workflow.unit_ledger import funnel

router = APIRouter(prefix="/intel", tags=["intel"])


def _stale(conns, at: datetime) -> list[tuple[str, int | None]]:
    out = []
    for c in conns:
        age = int((at - c.last_success_at).total_seconds() // 3600) if c.last_success_at else None
        if age is None or age > (c.quiet_after_hours or 24) or c.status == "error":
            out.append((c.name, age))
    return out


def stale_reason(error: str | None) -> str:
    """Why a source has no fresh data, in words an analyst can act on."""
    text = (error or "").lower()
    if not text:
        return "no successful sync yet"
    if "api key" in text or "http 401" in text:
        return "needs an API key"
    if "http 429" in text or "rate_limited" in text or "too many requests" in text:
        return "rate limited by the source; retries later"
    if "http 403" in text or "robots.txt" in text:
        return "site blocks automated access"
    if "http 404" in text or "http 410" in text:
        return "page not found; check the URL"
    return "last sync failed"


def _stale_reasons(db, conns) -> list[dict]:
    from db.platform_models import ConnectorRun
    out = []
    for c in conns:
        error = db.execute(select(ConnectorRun.error).where(ConnectorRun.connection_id == c.connection_id)
                           .order_by(ConnectorRun.started_at.desc()).limit(1)).scalar_one_or_none()
        out.append({"name": c.name, "connection_id": c.connection_id, "reason": stale_reason(error),
                    "last_success_at": c.last_success_at.isoformat() if c.last_success_at else None})
    return out


def _banners(db, now: datetime, as_of: datetime) -> list[dict]:
    out = []
    if (now - as_of) > timedelta(minutes=5):
        out.append({"kind": "replay", "text": f"Replay as of {as_of.isoformat(timespec='minutes')}"})
    conns = db.execute(select(Connection).where(Connection.is_enabled.is_(True), Connection.category == "source")
                       ).scalars().all()
    stale = _stale(conns, now)
    if len(stale) > 3:
        out.append({"kind": "stale", "text": f"{len(stale)} sources need attention; missing collection may hide developments. "
                    + "Examples: " + ", ".join(name for name, _ in stale[:3])})
    else:
        for name, hours in stale:
            detail = f"last successful sync {hours}h ago" if hours is not None else "has no successful collection recorded"
            out.append({"kind": "stale", "text": f"{name}: {detail}; items may be missing", "source": name})
    try:
        from services.llm.budget import burn

        for b in burn(db)["budgets"]:
            if b["pct"] is not None and b["pct"] >= 100 and b["action"] in ("skip_llm", "degrade"):
                out.append({"kind": "budget", "text": f"Budget {b['scope']}/{b['scope_key']} reached: "
                    "new model work may be pending. Retained findings keep their original decision provenance; "
                    "see Activity for run status."})
    except Exception:  # noqa: BLE001 - a banner must never break the feed
        pass
    return out


EARLIER_DAYS = (7, 14, 30, 90)


def _earlier_priority(db, since: datetime, insight_types, muted) -> dict | None:
    """Critical and high findings just before the window, so a short window never hides them silently. Backfilled
    findings carry their publish dates, so the most important ones are often older than a few days."""
    from services.insights.products.signals import muted_insight
    floor = since - timedelta(days=max(EARLIER_DAYS))
    rows = db.execute(select(Insight).where(Insight.available_at > floor, Insight.available_at <= since,
                                            Insight.tier.in_(("critical", "high")),
                                            Insight.status.in_((*VISIBLE, "retracted")))).scalars().all()
    latest: dict[str, Insight] = {}
    for r in rows:
        if r.story_id not in latest or (r.revision, r.id) > (latest[r.story_id].revision, latest[r.story_id].id):
            latest[r.story_id] = r
    rows = [r for r in latest.values() if r.status in VISIBLE and not muted_insight(r, muted)
            and (not insight_types or r.type in insight_types)]
    if not rows:
        return None
    oldest = min(r.available_at for r in rows)
    return {"critical": sum(r.tier == "critical" for r in rows), "high": sum(r.tier == "high" for r in rows),
            "oldest_at": oldest.isoformat(), "since": since.isoformat()}


@router.get("/feed")
def feed(audience: str | None = None, days: int = 3, as_of: str | None = None, tier: str | None = None,
         type: str | None = None, lab: str | None = None, entity: str | None = None, held: bool = False, lane: str | None = None,
         fund: str | None = None, review_priority: str | None = None, include_candidates: bool = False,
         limit: int = 100, offset: int = 0, sort: str = "rank", snapshot_at: str | None = None,
         p: Principal = Depends(current_principal)) -> dict:
    if not 1 <= limit <= 100 or not 0 <= offset <= 1_000_000 or sort not in ("rank", "recent"):
        raise HTTPException(422, "Feed requires limit 1–100, offset 0–1000000 and sort rank/recent")
    now = datetime.now(timezone.utc)
    # Paging cutoff bounds current results without changing request-wide replay mode.
    # An explicit user replay date always takes precedence.
    at = parse_as_of(as_of or snapshot_at)
    since = at - timedelta(days=days)
    if entity and lab and entity != lab:
        raise HTTPException(400, "entity filter conflicts with its legacy alias")
    selected_entity = entity or lab
    with SessionLocal() as db:
        if db.get_bind().dialect.name == "postgresql":
            # Privacy-scoped feed queries cost more to JIT-compile than to execute.
            # Keep this read-path optimization local to this transaction.
            db.execute(text("SET LOCAL jit = off"))
        from api.common import resolve_audience
        audience = resolve_audience(db, p, audience)
        definition = audience_definition(db, audience)
        rows = db.execute(select(Insight).where(Insight.available_at > since, Insight.available_at <= at,
                                                Insight.status.in_((*VISIBLE, "retracted")))).scalars().all()
        latest: dict[str, Insight] = {}  # latest visible revision per story
        for r in rows:
            if r.story_id not in latest or r.revision > latest[r.story_id].revision:
                latest[r.story_id] = r
        rows = [r for r in latest.values() if r.status in VISIBLE]
        n_verified = len(rows)
        wl = db.execute(select(Watchlist).where(Watchlist.user_id == p.user_id)).scalars().first()
        muted = set(wl.muted_types if wl else [])
        from services.insights.products.signals import muted_insight
        rows = [r for r in rows if not muted_insight(r, muted)]
        if definition["insight_types"]:
            rows = [r for r in rows if r.type in definition["insight_types"]]
        if lane:
            if lane not in definition["lanes"]:
                raise HTTPException(422, "unknown configured audience lane")
            rows = [r for r in rows if r.type in definition["lanes"][lane]]
        context_findings = len(rows)
        earlier = _earlier_priority(db, since, definition["insight_types"], muted)
        if tier:
            rows = [r for r in rows if r.tier in tier.split(",")]
        if type:
            rows = [r for r in rows if r.type in type.split(",")]
        if selected_entity:
            rows = [r for r in rows if selected_entity in r.entities]
        if held and not fund:
            rows = [r for r in rows if any(x.get("held") for x in r.exposure_paths)]
        # watchlist: a tie-break inside a tier, never a gate (REVIEW I15)
        from services.insights.products.signals import watch_hits

        def key(r):
            k = sort_key(r, audience=audience)
            return (k[0], -(watch_hits(wl, r) if wl else 0), *k[1:], r.id)

        rows.sort(key=key)
        fund_context, relevance = None, {}
        if fund:
            from services.investments import economic, fund_relevance
            from services.workspaces.capabilities import require_path
            from services.workspaces.runtime import resolved_settings
            require_path(resolved_settings(db, allow_archived=True), "/intel/portfolio")
            if definition["presentation"] != "investment":
                raise HTTPException(422, "Fund review requires a configured investment research focus")
            ctx = fund_relevance.context(db, fund, at, shared=True)
            retained = []
            for row in rows:
                try:
                    relevance[row.id] = fund_relevance.compute(db, row.id, ctx)
                    retained.append(economic.finding(db, row.id, at, shared=True))
                except HTTPException as exc:
                    if exc.status_code == 404 or (exc.status_code == 422 and str(exc.detail).startswith("Publish the selected private finding")):
                        continue
                    raise
            rows = [row for row in retained if include_candidates or relevance[row.id]["review_priority"] != "low"]
            if held:
                rows = [row for row in rows if relevance[row.id]["status"] == "known_exposure"]
            if review_priority:
                selected_priorities = review_priority.split(",")
                if not set(selected_priorities) <= set(fund_relevance.ORDER):
                    raise HTTPException(422, "Unknown fund review priority")
                rows = [row for row in rows if relevance[row.id]["review_priority"] in selected_priorities]
            rows.sort(key=lambda row: (fund_relevance.ORDER[relevance[row.id]["review_priority"]],
                {"new": 0, "unknown": 1, "repeated": 2}[relevance[row.id]["novelty"]], *key(row)))
            fund_context = {"id": fund, "name": ctx["fund"].name, "snapshot_id": ctx["snapshot"].id if ctx["snapshot"] else None,
                "coverage": ctx["coverage"], "scope": "shared_relevance", "include_candidates": include_candidates}
        fn = funnel(db, unit_kind="item", steps=["normalise"]) + funnel(db, unit_kind="story",
                                                                        steps=["prefilter", "triage", "extract"])
        n_alerted = db.execute(select(func.count()).select_from(Alert).where(
            Alert.audience == audience, Alert.status == "sent", Alert.created_at > since,
            Alert.created_at <= at)).scalar_one()
        fn += [{"step": "verified", "done": n_verified, "total": n_verified},
               {"step": "alerted", "done": n_alerted, "total": n_alerted}]
        reviewed = fn[0].get("total", 0) if fn else 0
        filtered = db.execute(select(func.count()).select_from(SuppressionLog)
                              .where(SuppressionLog.created_at > since, SuppressionLog.created_at <= at)).scalar_one()
        note = db.execute(select(Product).where(Product.kind.in_(("note", "digest")), Product.status != "archived",
                                                Product.audience == audience, Product.created_at <= at)
                          .order_by(Product.created_at.desc()).limit(1)).scalar_one_or_none()
        # Source updates remain distinct from verified analyst insights. Use collection
        # time as well as availability so replay cannot reveal later ingestion.
        updates_query = (select(SourceItem, Connection.name).join(
            Connection, SourceItem.connection_id == Connection.connection_id).where(
                Connection.category == "source", Connection.is_enabled.is_(True),
                SourceItem.available_at > since, SourceItem.available_at <= at,
                SourceItem.fetched_at <= at, SourceItem.title.is_not(None),
                SourceItem.kind.in_(("post", "article", "news", "paper", "release")))
            .order_by(SourceItem.published_at.desc().nulls_last(), SourceItem.item_id).limit(12))
        from services.workspaces.runtime import resolved_settings
        tags = resolved_settings(db, allow_archived=True)["operations"]["source_update_tags"]
        if tags:
            updates_query = updates_query.where(Connection.tags.contains(tags))
        updates = db.execute(updates_query).all()
        material = [r for r in rows if relevance[r.id]["review_priority"] != "low"] if fund else [r for r in rows if r.tier in ("critical", "high", "medium")]
        if sort == "recent":
            rows.sort(key=lambda row: (-(row.available_at.timestamp() if row.available_at else 0), row.id))
        total = len(rows)
        page_rows = rows[offset:offset + limit]
        projected = cards(db, page_rows, audience=audience)
        if fund:
            for card in projected:
                result = relevance[card["id"]]
                card["fund_relevance"] = {key: result[key] for key in ("fund_id", "fund_name", "snapshot_id", "status", "review_priority",
                    "direction", "reason", "novelty", "exposures", "affected_assumptions", "sample_inputs", "knowledge_cutoff")}
        source_connections = list(db.scalars(select(Connection).where(Connection.category == 'source')))
        setup_state = None
        if not as_of:
            if not source_connections:
                setup_state = 'no_sources'
            elif not any(connection.is_enabled for connection in source_connections):
                setup_state = 'sources_disabled'
            elif not any(connection.is_enabled and connection.last_success_at for connection in source_connections):
                setup_state = 'collection_pending'
        empty_reason = None if projected else ('filters' if context_findings and any((tier, type, selected_entity, held, fund, review_priority, lane)) else setup_state or 'no_relevant_findings')
        sample_only = bool(projected) and all(row.id.startswith('smp_') or bool((row.features or {}).get('sample')) for row in page_rows)
        return {"empty_reason": empty_reason, "setup_state": setup_state, "sample_only": sample_only, "audience": audience, "as_of": at.isoformat(), "funnel": fn, "banners": _banners(db, now, at),
                "insights": projected, "fund_context": fund_context,
                "total": total, "offset": offset, "limit": limit, "has_more": offset + limit < total,
                "next_offset": offset + limit if offset + limit < total else None,
                "source_updates": [{"id": item.item_id, "title": item.title, "url": item.url,
                                    "source": name, "published_at": item.published_at.isoformat()
                                    if item.published_at else None,
                                    "collected_at": item.fetched_at.isoformat()} for item, name in updates],
                "earlier_priority": earlier,
                "nothing_material": None if material else {"reviewed": reviewed, "filtered": filtered,
                                                            "since": since.isoformat()},
                "note": {"id": note.id, "title": note.title, "status": note.status,
                         "top_call": (note.sections or {}).get("top_call"), "at": note.created_at.isoformat()}
                if note else None}


@router.get("/rail")
def rail(audience: str | None = None, as_of: str | None = None, fund: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    """Today's right rail: watched cruxes, catalysts due, book moves, data health."""
    at = parse_as_of(as_of)
    with SessionLocal() as db:
        from api.common import resolve_audience
        selected_audience = resolve_audience(db, p, audience)
        from services.insights.watch_history import watches_at
        watching, unavailable = watches_at(db, at if as_of else None, status="open", limit=6)
        catalysts, _ = watches_at(db, at if as_of else None, status="open", kind=("catalyst",),
                                  due_before=at + timedelta(days=7), limit=5)
        week = db.execute(select(Insight).where(Insight.available_at > at - timedelta(days=7),
                                                Insight.available_at <= at, Insight.status.in_((*VISIBLE, "retracted")))).scalars().all()
        latest_week = {}
        for row in week:
            if row.story_id not in latest_week or row.revision > latest_week[row.story_id].revision:
                latest_week[row.story_id] = row
        week = [row for row in latest_week.values() if row.status in VISIBLE]
        from services.investments.relevance import finding_direction
        held = held_tickers(db, at, fund=fund)
        moves: dict[str, dict] = {}
        coverage = None
        if fund:
            from services.investments import fund_relevance
            from services.workspaces.capabilities import require_path
            from services.workspaces.runtime import resolved_settings
            require_path(resolved_settings(db, allow_archived=True), "/intel/portfolio")
            if audience_definition(db, selected_audience)["presentation"] != "investment":
                raise HTTPException(422, "Fund review requires an investment research focus")
            ctx = fund_relevance.context(db, fund, at, shared=True)
            coverage = ctx["coverage"]
            latest = {}
            for row in week:
                if row.story_id not in latest or row.revision > latest[row.story_id].revision:
                    latest[row.story_id] = row
            for row in sorted(latest.values(), key=lambda value: value.available_at, reverse=True)[:100]:
                try:
                    result = fund_relevance.compute(db, row.id, ctx)
                except HTTPException as exc:
                    if exc.status_code == 404 or (exc.status_code == 422 and str(exc.detail).startswith("Publish the selected private finding")):
                        continue
                    raise
                for exposure in result["exposures"]:
                    if exposure["holding_status"] != "held":
                        continue
                    position = ctx["positions"][exposure["instrument_id"]]
                    ticker = position.ticker or position.instrument_id
                    move = moves.setdefault(ticker, {"ticker": ticker, "weight": str(position.weight), "up": 0, "down": 0, "neutral": 0, "mixed": 0, "unknown": 0})
                    direction = {"positive": "up", "negative": "down"}.get(exposure["fund_direction"], exposure["fund_direction"])
                    move[direction] += 1
        else:
            for i in week:
                for t in {x.get("ticker") for x in i.exposure_paths if isinstance(x.get("ticker"), str)}:
                    if t not in held:
                        continue
                    direction = finding_direction(i.exposure_paths, t)
                    # A low-priority finding linked only through a relationship (e.g. "OpenAI -[supplier]-> NVDA")
                    # says nothing about the holding; counting it buries the findings that do.
                    if direction == "unknown" and i.tier not in ("critical", "high", "medium"):
                        continue
                    m = moves.setdefault(t, {"ticker": t, "weight": held[t].get("weight"), "up": 0, "down": 0, "neutral": 0, "mixed": 0, "unknown": 0})
                    m[direction] += 1
        conns = db.execute(select(Connection).where(Connection.is_enabled.is_(True), Connection.category == "source")
                           ).scalars().all()
        stale = [n for n, _ in _stale(conns, at)]
        stale_detail = _stale_reasons(db, [c for c in conns if c.name in set(stale)])
        return {"watch_history_unavailable": unavailable, "fund_id": fund, "fund_coverage": coverage,
                "watching": [{"id": f.id, "kind": f.kind, "text": f.text, "status": "open",
                              "due_at": f.due_at.isoformat() if f.due_at else None} for f in watching],
                "catalysts": [{"id": f.id, "text": f.text, "due_at": f.due_at.isoformat() if f.due_at else None}
                              for f in catalysts],
                "book_moves": sorted(moves.values(), key=lambda m: -sum(m[key] for key in ("up", "down", "neutral", "mixed", "unknown")))[:3],
                "health": {"sources": len(conns), "stale": stale, "stale_detail": stale_detail, "ok": not stale}}


@router.get("/search")
def search(q: str, as_of: str | None = None, p: Principal = Depends(current_principal)) -> dict:
    """Global search (⌘K): findings and workspace records."""
    at = parse_as_of(as_of)
    like = f"%{q}%"
    with SessionLocal() as db:
        nodes = db.execute(select(Node).where(Node.redirect_to.is_(None),
                                              or_(Node.name.ilike(like), Node.id.ilike(like))).limit(12)).scalars().all()
        ins = db.execute(select(Insight).where(Insight.claim.ilike(like), Insight.available_at <= at,
                                               Insight.status.in_(VISIBLE))
                         .order_by(Insight.available_at.desc()).limit(10)).scalars().all()
        return {"entities": [{"id": n.id, "kind": n.kind, "name": n.name,
                              "ticker": (n.attrs or {}).get("ticker")} for n in nodes],
                "insights": [{"id": i.id, "claim": i.claim, "tier": i.tier, "type": i.type} for i in ins]}
