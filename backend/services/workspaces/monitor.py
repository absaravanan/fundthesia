"""Domain-neutral source monitoring through the verified publication lifecycle.

The starter workflow extracts attributed source text, never invents analysis.
Interpretive agents can build on these private candidates through their own
versioned configuration. Only trusted workspace automation may auto-publish.
"""
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from db.platform_models import Connection, SourceItem
from db.publication_models import InsightDraft
from db.types import sha256
from services import publication
from services.auth.service import SERVICE_USER_ID, execution_principal, in_service_context
from services.evidence import store as evidence
from services.workflow.step import StepContext, step


class MonitorSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    insight_type: str = "research"
    max_items: int = Field(default=25, ge=1, le=200)
    quote_chars: int = Field(default=320, ge=40, le=2000)
    kinds: list[str] = Field(default_factory=lambda: ["article", "news", "filing", "release", "record", "post", "paper", "page_change"])
    connection_ids: list[str] = Field(default_factory=list)
    report_title: str = Field(default="Research update", min_length=1, max_length=200)
    findings_heading: str = Field(default="Findings", min_length=1, max_length=100)


@step("workspace.sync_sources", input="None", output="dict", config_deps=("rules/monitor",))
async def sync_sources(ctx: StepContext, _: object) -> dict:
    if ctx.clock.is_replay or ctx.params.get("skip_sync"):
        return {"skipped": "replay" if ctx.clock.is_replay else "skip_sync"}
    return await sync_configured_sources(ctx.view)


async def sync_configured_sources(view) -> dict:
    """Live preparation before freezing the analysis clock; never used by replay."""
    import asyncio

    from db.base import SessionLocal
    from infra.connectors.runtime import sync_connection
    principal = execution_principal()
    if principal.read_only or not principal.at_least("operator"):
        return {"skipped": "source collection requires a writable operator"}
    settings = MonitorSettings.model_validate(view.body("rules", "monitor")["table"])
    with SessionLocal() as db:
        query = select(Connection.connection_id).where(Connection.is_enabled.is_(True), Connection.category == "source")
        if settings.connection_ids:
            query = query.where(Connection.connection_id.in_(settings.connection_ids))
        ids = list(db.scalars(query))
    semaphore = asyncio.Semaphore(4)

    async def sync(cid):
        async with semaphore:
            try:
                principal = execution_principal()
                if principal.read_only or not principal.at_least("operator"):
                    return cid
                result = await sync_connection(cid, trigger="workflow")
                return cid if result["status"] != "succeeded" else None
            except Exception:
                return cid
    return {"connections": len(ids), "failed": [cid for cid in await asyncio.gather(*(sync(cid) for cid in ids)) if cid]}


@step("workspace.monitor_candidates", input="None", output="dict", critical=True, config_deps=("rules/monitor",))
async def monitor_candidates(ctx: StepContext, _: object) -> dict:
    settings = MonitorSettings.model_validate(ctx.view.body("rules", "monitor")["table"])
    principal = execution_principal()
    if principal.read_only or not principal.at_least("analyst"):
        raise PermissionError("monitoring candidates require a writable workspace analyst")
    automated = principal.user_id == SERVICE_USER_ID and in_service_context()
    counts = {"created": 0, "published": 0, "submitted": 0, "existing": 0, "blocked": 0}
    published_ids, private_ids = [], []
    start, end = ctx.clock.window()
    with ctx.session() as db:
        # Only configured, workspace-shared connector sources enter automation.
        query = select(SourceItem).join(Connection, Connection.connection_id == SourceItem.connection_id).where(
            Connection.is_enabled.is_(True), Connection.category == "source",
            SourceItem.available_at > start, SourceItem.available_at <= end,
            SourceItem.kind.in_(settings.kinds)).order_by(SourceItem.available_at.desc(), SourceItem.item_id)
        if settings.connection_ids:
            query = query.where(Connection.connection_id.in_(settings.connection_ids))
        items = list(db.scalars(query.limit(settings.max_items)))
        entity_ids = set(publication.workspace_entities(db))
        workspace, revision = publication.config(db)
        policy = revision.body["publication"]
        for item in items:
            from services.evidence.snapshots import as_of
            item = as_of(db, item, ctx.clock)
            if item is None:
                continue
            text = (item.text or "").strip()
            if len(text) < 12 or (item.meta or {}).get("deleted"):
                continue
            # Preserve exact bytes for source verification. No prompt or tools
            # interpret instructions that appear inside a source paragraph.
            quote = text.split("\n\n", 1)[0][:settings.quote_chars].strip()
            if len(quote) < 12:
                continue
            identity = {"workspace": workspace.id, "owner": principal.user_id, "item": item.item_id,
                        "text": sha256(item.text or ""), "settings": settings.model_dump(), "quote": quote,
                        "replay": ctx.run_id if ctx.clock.is_replay else None}
            draft_id = "draft_monitor_" + sha256(identity)[:40]
            row = db.get(InsightDraft, draft_id)
            if row is not None:
                counts["existing"] += 1
                if row.published_insight_id:
                    published_ids.append(row.published_insight_id)
                elif ctx.private:
                    private_ids.append(row.id)
                continue
            ev = evidence.put(db, kind="quote", value=quote, producer="workspace:source_monitor",
                              source_item_id=item.item_id, visibility="private", run_id=ctx.run_id)
            row = InsightDraft(id=draft_id, owner_id=principal.user_id, visibility="private", claim=quote,
                               summary="", insight_type=settings.insight_type,
                               entities=[e for e in (item.entities or []) if e in entity_ids], evidence_ids=[ev.id])
            db.add(row)
            db.flush()
            counts["created"] += 1
            await publication.verify(db, row, principal)
            if not row.verification.get("ok"):
                counts["blocked"] += 1
                continue
            if ctx.private:
                private_ids.append(row.id)
            if automated:
                if policy["scheduled_publication"] and not policy["review_required"] and not ctx.clock.is_replay:
                    shared = publication.publish(db, row, principal, request_id=draft_id, share_selected_evidence=True)
                    published_ids.append(shared.id)
                    counts["published"] += 1
                elif not ctx.clock.is_replay:
                    publication.submit(db, row, principal, share_selected_evidence=True)
                    counts["submitted"] += 1
            # Human and replay research always stays private. The regular draft
            # preview is the only path by which a human selects its publication.
        ctx.notes.update(counts)
    return {**counts, "published_insight_ids": published_ids, **({"private_draft_ids": private_ids} if ctx.private else {})}


@step("workspace.monitor_report", input="dict", output="dict", critical=True, config_deps=("rules/monitor",))
def monitor_report(ctx: StepContext, candidates: dict) -> dict:
    """Code-render verified findings; personal runs keep their report private."""
    import re

    from db.insight_models import Insight, Product
    from db.types import now
    from infra.workspace import current_scope
    settings = MonitorSettings.model_validate(ctx.view.body("rules", "monitor")["table"])
    private = ctx.private
    rows, evidence_ids, insight_ids = [], [], []
    with ctx.session() as db:
        workspace, revision = publication.config(db)
        for identifier in candidates.get("published_insight_ids", []):
            insight = db.get(Insight, identifier)
            if insight is not None and insight.status == "published":
                rows.append({"claim": insight.claim, "evidence_ids": list(insight.evidence_ids), "insight_id": insight.id})
                evidence_ids.extend(insight.evidence_ids)
                insight_ids.append(insight.id)
        if private:
            for identifier in candidates.get("private_draft_ids", []):
                draft = db.get(InsightDraft, identifier)
                if draft is not None and (draft.verification or {}).get("ok"):
                    rows.append({"claim": draft.claim, "evidence_ids": list(draft.evidence_ids)})
                    evidence_ids.extend(draft.evidence_ids)
        identity = {"workspace": workspace.id, "owner": current_scope().user_id if private else None,
                    "rows": rows, "settings": settings.model_dump(), "revision": revision.version,
                    "day": ctx.clock.as_of.date().isoformat(), "replay": ctx.run_id if ctx.clock.is_replay else None}
        identifier = "report_" + sha256(identity)[:40]
        existing = db.get(Product, identifier)
        if existing is not None:
            return {"report_id": existing.id, "findings": len(rows), "visibility": "private" if private else "workspace"}

        def escaped(value):
            return re.sub(r"([\\`*_{}\[\]()#+.!<>|])", r"\\\1", value)
        lines = [f"# {escaped(settings.report_title)}", f"## {escaped(settings.findings_heading)}"]
        if not rows:
            lines.append("No verified source updates in this monitoring window.")
        for item in rows:
            lines.append(f'- {escaped(item["claim"])} ' + " ".join(f'[{eid}]' for eid in item["evidence_ids"]))
        body = "\n\n".join(lines)
        from services.evidence.render import render_footnotes
        rendered = render_footnotes(db, body)
        if rows and not rendered["text"]:
            raise ValueError("report evidence is unavailable")
        product = Product(id=identifier, namespace=ctx.namespace, kind="note", key="workspace-monitor", audience=revision.body["default_audience"],
            period=ctx.clock.as_of.date().isoformat(), title=settings.report_title, body=rendered["text"],
            sections={"findings": rows, "footnotes": rendered["footnotes"]}, evidence_ids=list(dict.fromkeys(evidence_ids)),
            insight_ids=list(dict.fromkeys(insight_ids)), status="draft" if private else "published", run_id=ctx.run_id,
            writer="workspace:monitor", published_at=None if private else now(), verify={"ok": True, "method": "verified_source_findings"})
        db.add(product)
        return {"report_id": identifier, "findings": len(rows), "visibility": "private" if private else "workspace"}
