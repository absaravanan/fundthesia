"""Configured public PDF refresh; LLM extraction/review, operator acceptance only.

No discovery, semantic name rules, or automatic accepted-book changes. Schedule
configuration is opt-in and starts disabled. Model abstention remains review work.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import io
import json
from datetime import date, datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy import text as sql_text

from db.base import SessionLocal
from db.data_models import SourceRevision
from db.kg_models import Node
from db.platform_models import Connection, ConnectorRun, Schedule, SourceItem
from db.types import now, sha256
from infra.connectors import runtime
from infra.connectors.base import ChangeBatch, RawRecord
from infra.scheduler.pipelines import RunContext, register_pipeline
from infra.workspace import WorkspaceAuthority, current_scope, workspace_scope
from services.auth import Principal, workspace_principal
from services.config.store import ConfigView
from services.files import blobs
from services.investments import access
from services.investments.contracts import PortfolioImportRequest
from services.llm import budget, gateway, prompts
from services.llm.types import Abstain
from services.portfolio import imports
from services.portfolio.public_disclosures import CATALOGUE

VERSION = "public-disclosure-refresh/v1"


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_id: str
    quote: str = Field(min_length=1, max_length=1000)


class Holding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    instrument_id: str | None = None
    asset_class: str | None = Field(default=None, min_length=1, max_length=100)
    weight_percent: float = Field(ge=0, le=100, allow_inf_nan=False)
    evidence: list[Citation] = Field(min_length=2, max_length=8)
    limitation: str = ""


class Disclosure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ready: bool
    fund_matches: bool
    effective_at: date | None = None
    base_currency: str | None = None
    scope: Literal["partial_disclosure", "complete_snapshot"]
    weight_denominator: Literal["total_fund_nav", "not_established"]
    header_evidence: list[Citation] = Field(min_length=1, max_length=16)
    positions: list[Holding] = Field(default_factory=list, max_length=100)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class DisclosureReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["accept", "revise"]
    reason: str = Field(min_length=10, max_length=3000)
    issues: list[str] = Field(default_factory=list, max_length=20)


def pdf_lines(data: bytes) -> list[dict]:
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextLine
    lines = []
    def walk(obj, page):
        if isinstance(obj, LTTextLine):
            text = obj.get_text().strip()
            if text:
                lines.append({"line_id": f"p{page}-l{len(lines)+1}", "page": page,
                    "bbox": [round(v, 1) for v in obj.bbox], "text": text})
        elif hasattr(obj, "__iter__"):
            for child in obj:
                walk(child, page)
    for page, layout in enumerate(extract_pages(io.BytesIO(data)), 1):
        if page > 12:
            raise ValueError("Document exceeds configured 12-page safety bound")
        walk(layout, page)
    if not lines or len(json.dumps(lines)) > 150_000:
        raise ValueError("PDF text absent or exceeds model input bound; needs operator review")
    return lines


def principal_for(workspace, user_id):
    from db.auth_models import User
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None:
            raise ValueError("Configured operator no longer exists")
        return workspace_principal(db, Principal(user.user_id, user.role, tuple(user.audiences), user.read_only), workspace)


def configure(db, principal, *, fund_id, url, cron="0 7 * * 1", pack="frontier"):
    access.writer(db, principal, role="operator", permission="console:manage_connectors")
    imports.require_importer(principal)
    if urlsplit(url).scheme != "https" or not urlsplit(url).hostname or urlsplit(url).username:
        raise ValueError("An explicitly configured public HTTPS PDF URL is required")
    from services.network_policy import validate_url
    validate_url(url, resolve=False)
    fund = db.get(Node, fund_id)
    if not fund or fund.kind != "fund":
        raise ValueError("Configure an existing fund")
    key = sha256([fund_id, url])[:20]
    cid, sid = f"disclosure_{key}", f"disclosure_refresh_{key}"
    existing = db.get(Connection, cid)
    if existing:
        if existing.owner_user_id != principal.user_id:
            raise ValueError("Disclosure source belongs to another operator")
        return {"connection_id": cid, "schedule_id": sid, "created": False}
    db.add(Connection(connection_id=cid, connector_type="crawl", category="web",
        name=f"Public disclosure: {fund.name}", slug=cid, is_enabled=False,
        owner_user_id=principal.user_id, config={"index_urls": [url]}, secrets={},
        tags=["public_disclosure"], meta={"public_disclosure": {"version": VERSION,
            "fund_id": fund_id, "url": url, "pack": pack, "budget_usd": 0.10,
            "extract_prompt": "disclosure_extract", "extract_profile": "extract",
            "review_prompt": "disclosure_review", "review_profile": "judge_a"}}))
    row = Schedule(schedule_id=sid, name=f"Refresh public disclosure: {fund.name}", slug=sid,
        cron=cron, timezone="UTC", target_kind="pipeline", target="portfolio.disclosures.refresh",
        target_args={"connection_id": cid}, is_active=False, owner_user_id=principal.user_id,
        retry_max=0, timeout_s=300, max_concurrency=1,
        notify={"on_success": "never", "on_failure": False},
        meta={"public_disclosure": True, "acceptance": "operator_only"})
    from infra.scheduler.service import compute_initial_next_run
    compute_initial_next_run(row)
    db.add(row)
    db.commit()
    return {"connection_id": cid, "schedule_id": sid, "created": True, "schedule_active": False}


def validate_quotes(extraction, lines, candidates):
    text = {line["line_id"]: line["text"] for line in lines}
    for citation in [*extraction.header_evidence, *[c for p in extraction.positions for c in p.evidence]]:
        if citation.line_id not in text or citation.quote not in text[citation.line_id]:
            raise ValueError(f"Exact source quotation failed: {citation.line_id}")
    ids = {c["id"] for c in candidates}
    selected = [p.instrument_id for p in extraction.positions if p.instrument_id]
    if any(identifier not in ids for identifier in selected) or len(set(selected)) != len(selected):
        raise ValueError("Unknown or duplicate candidate instrument ID")
    if extraction.effective_at and extraction.effective_at > now().date():
        raise ValueError("Future effective date is unsupported")


async def refresh(connection_id: str, principal, *, retry_review=False, schedule_run_id=None, review_pinned=False):
    # Serialize transport/model work for this configured source across manual and
    # scheduler entrypoints; this is an operational lock, not a research rule.
    lock_key = int(sha256([principal.workspace_id, connection_id])[:15], 16)
    with SessionLocal() as lock_db:
        acquired = lock_db.scalar(sql_text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": lock_key})
        if not acquired:
            raise ValueError("This disclosure source is already refreshing")
        return await _refresh(connection_id, principal, retry_review=retry_review, schedule_run_id=schedule_run_id,
            review_pinned=review_pinned)


async def _refresh(connection_id: str, principal, *, retry_review=False, schedule_run_id=None, review_pinned=False):
    state_key = "last_retained_disclosure_review" if review_pinned else "last_disclosure_refresh"
    with SessionLocal() as db:
        access.writer(db, principal, role="operator", permission="console:manage_connectors")
        imports.require_importer(principal)
        row = db.get(Connection, connection_id)
        if not row or row.owner_user_id != principal.user_id:
            raise ValueError("Disclosure connection is missing or owned by another operator")
        config = dict((row.meta or {}).get("public_disclosure") or {})
        previous = dict((row.meta or {}).get(state_key) or {})
        if config.get("version") != VERSION:
            raise ValueError("Not a configured public disclosure source")
        fund = db.get(Node, config["fund_id"])
        if not fund or fund.kind != "fund":
            raise ValueError("Configured fund no longer exists")
        candidates = [{"id": n.id, "name": n.name, "asset_class": n.attrs.get("asset_class"),
            "ticker": n.attrs.get("ticker")} for n in db.scalars(select(Node).where(Node.kind == "instrument",
                Node.redirect_to.is_(None))) if not n.attrs.get("sample")]
        context = {"target_fund": {"id": fund.id, "name": fund.name, "isins": fund.attrs.get("isins", [])},
            "source_url": config["url"], "instrument_candidates": candidates}
        view = ConfigView(db, config.get("pack", "frontier"))
        from dataclasses import replace
        extract_profile, review_profile = config.get("extract_profile", "extract"), config.get("review_profile", "judge_a")
        extract_prompt = replace(prompts.parse(view.body("prompt", config.get("extract_prompt", "disclosure_extract"))), role=extract_profile)
        review_prompt = replace(prompts.parse(view.body("prompt", config.get("review_prompt", "disclosure_review"))), role=review_profile)
    pinned = None
    if review_pinned:
        if schedule_run_id:
            raise ValueError("Schedules cannot substitute retained PDFs for a live fetch")
        catalogue = json.loads(CATALOGUE.read_text())
        source = next((s for f in catalogue["funds"] if f["id"] == config["fund_id"]
            for s in f.get("factsheets", []) if s["url"] == config["url"]), None)
        if source is None:
            raise ValueError("Configured fund and URL do not match a retained public catalogue source")
        path = (CATALOGUE.parent / source["file"]).resolve()
        if path.parent != CATALOGUE.parent.resolve():
            raise ValueError("Pinned PDF must be a catalogue sibling")
        pinned = path.read_bytes()
        if hashlib.sha256(pinned).hexdigest() != source["sha256"]:
            raise ValueError("Pinned public PDF checksum mismatch")
    run_id = runtime._start_run(connection_id, "scheduled" if schedule_run_id else "manual", schedule_run_id)
    result = {"version": VERSION, "status": "failed", "connection_id": connection_id, "connector_run_id": run_id,
        "fund_id": config["fund_id"], "url": config["url"], "captured_at": now().isoformat(),
        "capture_origin": "retained_pinned_pdf" if review_pinned else "live_public_fetch",
        "network_fetch": not review_pinned,
        "acceptance_performed": False, "calls": [], "cost_usd": 0.0}
    if review_pinned:
        result.update(catalogue_captured_at=catalogue.get("retrieved_at"),
            observation_note="New review of retained public PDF bytes; not a fresh network fetch or newly dated holdings disclosure.")
    connector = runtime.build_connector("crawl", {"index_urls": [config["url"]]}, {}, connection_id=connection_id)
    stats = runtime.SyncStats()
    try:
        if pinned is None:
            response = await connector.ctx.http.get(config["url"])
            if response.status_code != 200:
                raise ValueError(f"Public PDF request returned HTTP {response.status_code}")
            data = response.content
        else:
            data = pinned
        if len(data) > 15_000_000 or not data.startswith(b"%PDF-"):
            raise ValueError("Not a supported PDF or exceeds 15 MB")
        digest = hashlib.sha256(data).hexdigest()
        result.update(document_sha256=digest, sha256=digest)
        stats.fetched = 1
        if digest == previous.get("document_sha256") and not retry_review:
            result.update(status="unchanged", previous_status=previous.get("status"),
                import_id=previous.get("import_id"), document_blob_key=previous.get("document_blob_key"),
                source_item_id=previous.get("source_item_id"), source_revision_id=previous.get("source_revision_id"),
                source_revision_digest=previous.get("source_revision_digest"),
                reason="Identical PDF bytes; no new semantic decision. Use retry-review for unresolved extraction.")
            stats.unchanged = 1
            return result
        prefix = f"workspaces/{sha256(principal.workspace_id)[:24]}/public_disclosures"
        key = blobs.put_bytes(data, "pdf", prefix=prefix)
        result["document_blob_key"] = key
        lines = pdf_lines(data)
        context["lines"] = lines
        context["document_sha256"] = digest
        context["capture_origin"] = result["capture_origin"]
        text = "\n".join(f"[{line['line_id']}] {line['text']}" for line in lines)
        record = RawRecord(stream="articles", external_id=config["url"], payload={
            "url": config["url"], "title": f"Public disclosure: {context['target_fund']['name']}",
            "text": text, "published": None, "extractor": "pdfminer", "document_blob_key": key,
            "document_sha256": digest, "layout_lines": lines, "publication_date_status": "not_established",
            "capture_origin": result["capture_origin"], "catalogue_captured_at": result.get("catalogue_captured_at")})
        items = connector.normalize(record)
        for item in items:
            item.meta.update(document_blob_key=key, document_sha256=digest, public_disclosure=True,
                capture_origin=result["capture_origin"], catalogue_captured_at=result.get("catalogue_captured_at"))
        counts = runtime._commit_batch(connection_id=connection_id, connector_type="crawl", stream="articles",
            batch=ChangeBatch(records=[record], cursor={}), normalized=[(record, items)], run_id=run_id)
        stats.batches = 1
        stats.new, stats.updated, stats.unchanged = counts["new"], counts["updated"], counts["unchanged"]
        with SessionLocal() as db:
            source = db.scalar(select(SourceItem).where(SourceItem.connection_id == connection_id, SourceItem.external_id == config["url"]))
            result["source_item_id"] = source.item_id
            revision = db.scalar(select(SourceRevision).where(SourceRevision.item_id == source.item_id)
                .order_by(SourceRevision.observed_at.desc()).limit(1))
            if revision is None:
                raise ValueError("Immutable source revision missing")
            result.update(source_revision_id=revision.id, source_revision_digest=revision.content_digest)
        issues = []
        with budget.step_budget(min(float(config.get("budget_usd", .10)), .10), label=VERSION):
            for _attempt in range(2):
                answer = await gateway.call(extract_profile, extract_prompt, {"context": context, "issues": issues},
                    schema=Disclosure, ref={"workflow": VERSION, "source": connection_id}, overrides={"max_output_tokens": 5000})
                if isinstance(answer, Abstain):
                    result.update(status="needs_review", reason=str(answer))
                    return result
                result["calls"].append({"role": "extract", "call_id": answer.call_id, "model": answer.model, "prompt_ref": extract_prompt.ref})
                result["cost_usd"] += answer.cost_usd
                extraction = answer.parsed
                result["extraction"] = extraction.model_dump(mode="json")
                result["disclosed_weight_sum_percent"] = round(sum(p.weight_percent for p in extraction.positions), 10)
                try:
                    validate_quotes(extraction, lines, candidates)
                except ValueError as exc:
                    issues = [str(exc)]
                    continue
                review = await gateway.call(review_profile, review_prompt,
                    {"context": context, "extraction": extraction.model_dump(mode="json")}, schema=DisclosureReview,
                    ref={"workflow": VERSION, "source": connection_id}, overrides={"max_output_tokens": 2500}, tier="judge")
                if isinstance(review, Abstain):
                    result.update(status="needs_review", reason=str(review))
                    return result
                result["calls"].append({"role": "review", "call_id": review.call_id, "model": review.model, "prompt_ref": review_prompt.ref})
                result["cost_usd"] += review.cost_usd
                result["review"] = review.parsed.model_dump()
                if review.parsed.verdict == "accept":
                    break
                issues = review.parsed.issues or [review.parsed.reason]
            else:
                result.update(status="needs_review", reason="Bounded extraction/review did not pass", issues=issues)
                return result
        if (not extraction.ready or not extraction.fund_matches or not extraction.positions
                or not extraction.effective_at or not extraction.base_currency
                or extraction.weight_denominator != "total_fund_nav"):
            result.update(status="needs_review", reason="Reviewed disclosure has unresolved required facts")
            return result
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=["instrument_id", "name", "weight", "asset_class", "currency"])
        writer.writeheader()
        for p in extraction.positions:
            writer.writerow({"instrument_id": p.instrument_id or "", "name": p.name,
                "weight": p.weight_percent, "asset_class": p.asset_class or "unspecified", "currency": extraction.base_currency})
        body = PortfolioImportRequest(fund_id=config["fund_id"], source_name="Configured public PDF disclosure",
            filename=f"{digest}.csv", csv_text=output.getvalue(),
            effective_at=datetime.combine(extraction.effective_at, datetime.min.time(), tzinfo=timezone.utc),
            scope=extraction.scope, base_currency=extraction.base_currency, weight_basis="percent", sample=False,
            source_provenance={**{k: v for k, v in result.items() if k != "status"}, "currency_basis": "fund_NAV_reporting_currency", "publication_date": None,
                "publication_date_status": "not_established", "limitation": "Public disclosed positions only; operator acceptance required."},
            # Explicit re-review has a new audited provenance generation. Ordinary
            # identical-byte polls return above and cannot create another import.
            idempotency_key="disclosure-refresh:" + sha256([config["fund_id"], digest, run_id, output.getvalue()])[:48])
        with SessionLocal() as db:
            staged = imports.stage(db, body, principal)
            db.commit()
            result.update(status="staged" if staged.validation.valid else "needs_review", import_id=staged.id,
                import_status=staged.status, snapshot_id=staged.snapshot_id,
                validation_valid=staged.validation.valid, errors=[i.model_dump() for i in staged.validation.errors])
        return result
    except Exception as exc:
        result.update(status="failed", reason=f"{type(exc).__name__}: {exc}")
        stats.errors.append(result["reason"])
        return result
    finally:
        stats.requests = connector.ctx.http.request_count
        await runtime._close(connector)
        with SessionLocal() as db:
            row = db.get(Connection, connection_id)
            # Preserve the semantic outcome across unchanged polls.
            retained = previous if result["status"] == "unchanged" else result
            poll_key = "last_retained_disclosure_poll" if review_pinned else "last_disclosure_poll"
            row.meta = {**row.meta, state_key: retained,
                poll_key: {k: v for k, v in result.items() if k not in ("extraction", "review")}}
            db.commit()
        stats.streams["public_disclosure"] = result
        status = "failed" if result["status"] == "failed" else "succeeded"
        error = result.get("reason") if result["status"] == "failed" else None
        if review_pinned:
            # A successful archive review cannot turn a blocked live connector
            # healthy, or reset its actual network failure counter.
            with SessionLocal() as db:
                run = db.get(ConnectorRun, run_id)
                run.status, run.finished_at, run.stats, run.error = status, now(), stats.to_dict(), error
                db.commit()
        else:
            runtime._finish_run(connection_id, run_id, status, stats, error)


@register_pipeline("portfolio.disclosures.refresh", description="Refresh one configured public PDF; stage reviewed holdings, never accept.",
    params_schema={"type": "object", "properties": {"connection_id": {"type": "string"}}, "required": ["connection_id"], "additionalProperties": False})
async def scheduled_refresh(ctx: RunContext, *, connection_id: str):
    workspace = current_scope().workspace_id
    with SessionLocal() as db:
        schedule = db.get(Schedule, ctx.schedule_id)
        connection = db.get(Connection, connection_id)
        if not schedule or not connection or not schedule.owner_user_id or schedule.owner_user_id != connection.owner_user_id:
            raise ValueError("Schedule must retain the configured disclosure operator owner")
        principal = principal_for(workspace, schedule.owner_user_id)
    with workspace_scope(workspace, principal.user_id, authority=WorkspaceAuthority.for_principal(principal)):
        result = await refresh(connection_id, principal, schedule_run_id=ctx.run_id)
    ctx.log("public_disclosure_refresh", **result)
    if result["status"] == "failed":
        raise RuntimeError(result.get("reason", "Disclosure refresh failed"))
    return {**result, "artifacts": [{"kind": "portfolio_import", "id": result["import_id"]}] if result.get("import_id") else []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default="frontier")
    parser.add_argument("--user", required=True)
    parser.add_argument("--configure", action="store_true")
    parser.add_argument("--fund", default="fund:bit_global_technology_leaders")
    parser.add_argument("--url")
    parser.add_argument("--connection")
    parser.add_argument("--retry-review", action="store_true")
    parser.add_argument("--review-pinned", action="store_true", help="Review exact catalogue-pinned bytes; no network fetch, separate receipt")
    args = parser.parse_args()
    with workspace_scope(args.workspace, args.user):
        principal = principal_for(args.workspace, args.user)
        with workspace_scope(args.workspace, args.user, authority=WorkspaceAuthority.for_principal(principal)):
            if args.configure:
                catalogue = json.loads(CATALOGUE.read_text())
                url = args.url or next(f["factsheets"][0]["url"] for f in catalogue["funds"] if f["id"] == args.fund)
                with SessionLocal() as db:
                    result = configure(db, principal, fund_id=args.fund, url=url)
            else:
                if not args.connection:
                    parser.error("--connection is required unless configuring")
                result = asyncio.run(refresh(args.connection, principal, retry_review=args.retry_review,
                    review_pinned=args.review_pinned))
    print(json.dumps(result, indent=2, default=str))
    if result.get("status") == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
