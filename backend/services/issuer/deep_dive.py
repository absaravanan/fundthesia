"""Issuer deep dive: register → ingestion → extraction → scoring → agent review → brief, for any SEC filer.

    python -m services.issuer.deep_dive --workspace ws_… --ticker IREN \
        --holding-context "BIT Global Technology Leaders: 8.7% of fund, factsheet dated 2026-10-30" --out ../docs/briefs

Each stage is idempotent: SEC fetches use cursors and content hashes, extraction answers are cached on
(prompt, model, text) and evidence ids are content addressed, so a re-run after a failure costs only what failed.
Model spend goes through the one gateway and its budget; ``--max-eur`` additionally stops this run between stages.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from services.issuer.extract import extract_document

HERE = Path(__file__).parent
EXHIBIT_PREFIXES = ("EX-99", "EX-10", "EX-4", "EX-1")


def _now():
    return datetime.now(timezone.utc)


def _load_md(path: Path) -> dict[str, Any]:
    import yaml

    _, front, text = path.read_text().split("---", 2)
    return {"front": yaml.safe_load(front), "text": text.strip()}


def run_cost(run_id: str) -> dict[str, Any]:
    from sqlalchemy import func, or_, select

    from db.base import SessionLocal
    from db.llm_models import LLMCall

    with SessionLocal() as db:
        rows = db.execute(select(LLMCall.model, func.count(), func.sum(LLMCall.input_tokens),
                                 func.sum(LLMCall.output_tokens), func.sum(LLMCall.cost_usd))
                          .where(or_(LLMCall.run_id == run_id, LLMCall.run_id.like(f"{run_id}:%")))
                          .group_by(LLMCall.model)).all()
    by_model = [{"model": m, "calls": int(n), "input_tokens": int(i or 0), "output_tokens": int(o or 0),
                 "cost_usd": round(float(c or 0), 5)} for m, n, i, o, c in rows]
    return {"by_model": by_model, "cost_usd": round(sum(r["cost_usd"] for r in by_model), 5)}


def default_user_agent(db) -> str:
    """Reuse the operator's declared SEC identity from an existing EDGAR connection in this workspace."""
    import os

    from sqlalchemy import select

    from db.platform_models import Connection

    for conn in db.scalars(select(Connection).where(Connection.connector_type == "edgar")):
        ua = (conn.config or {}).get("user_agent")
        if ua:
            return ua
    ua = os.getenv("EDGAR_IDENTITY")
    if not ua:
        raise SystemExit("No SEC User-Agent: configure an EDGAR connection or set EDGAR_IDENTITY")
    return ua


def select_documents(db, identity, *, since: datetime, limit: int) -> tuple[list[Any], list[dict[str, Any]]]:
    """Retained, readable documents for this CIK, best first; returns (chosen, skipped-with-reason)."""
    from sqlalchemy import select

    from db.platform_models import SourceItem

    names = {n.lower() for n in [identity.legal_name, *identity.former_names] if n}
    rows = db.scalars(select(SourceItem).where(SourceItem.kind == "filing")).all()
    best: dict[tuple, Any] = {}
    skipped = []
    for r in rows:
        m = r.meta or {}
        if str(m.get("cik")) != str(identity.cik) or m.get("deleted") or m.get("sample"):
            continue
        company = (m.get("company") or "").lower()
        if company and names and not any(company.split()[0] in n for n in names):
            skipped.append({"item_id": r.item_id, "title": r.title, "reason": "company name does not match register"})
            continue
        if len(r.text or "") < 500 or m.get("document_status") not in ("retrieved", None):
            continue
        if (r.published_at or r.available_at) < since:
            continue
        key = (m.get("accession") or r.external_id, m.get("primary_document"))
        if key not in best or len(r.text or "") > len(best[key].text or ""):
            best[key] = r
    docs = list(best.values())

    def form(r):
        return ((r.meta or {}).get("form") or "").upper()

    def when(r):
        return r.published_at or r.available_at

    periodic = sorted([d for d in docs if form(d) in ("10-K", "10-Q", "20-F", "40-F")], key=when, reverse=True)
    chosen = []
    k = next((d for d in periodic if form(d) in ("10-K", "20-F", "40-F")), None)
    qs = [d for d in periodic if form(d) == "10-Q"][:2]
    chosen += [d for d in [*qs[:1], k, *qs[1:]] if d is not None]
    rest = [d for d in docs if d not in chosen and form(d) not in ("10-K", "10-Q", "20-F", "40-F")]

    def rank(r):
        m = r.meta or {}
        ex = (m.get("exhibit_type") or "").upper()
        if form(r).startswith("424B") or ex.startswith(("EX-4", "EX-1")):
            return 0
        if ex.startswith(("EX-99", "EX-10")):
            return 1
        return 2  # 8-K bodies and other short forms

    rest.sort(key=lambda r: (rank(r), -when(r).timestamp()))
    chosen += rest
    return chosen[:limit], skipped


def budget_for(item) -> int:
    form = ((item.meta or {}).get("form") or "").upper()
    # Periodic reports carry the liquidity, debt and commitments notes; 70k characters (~18k tokens, <$0.001 on the
    # extraction model) reached the quarter-end facility balances that 35k missed (IREN 10-Q, 18 Nov 2026).
    return {"10-K": 70_000, "20-F": 70_000, "10-Q": 70_000}.get(form, 18_000)


def install_agent(db) -> str:
    from services.config import store
    from services.workspaces.runtime import resolve

    pack = resolve(db).default_pack
    body = _load_md(HERE / "agents" / "issuer_risk_analyst.md")
    try:
        current = store.get_active(db, pack, "agent", body["front"]["id"], fallback_global=False)
        if current.body == body:
            return pack
    except store.ConfigNotFound:
        pass
    store.propose(db, pack=pack, kind="agent", key=body["front"]["id"], body=body, author="issuer_deep_dive",
                  change_note="issuer funding/dilution/delay analyst", status="active")
    db.commit()
    return pack


def _parse_json(text: str) -> dict[str, Any] | None:
    from services.llm.gateway import parse_json

    try:
        out = parse_json(text or "")
        return out if isinstance(out, dict) else None
    except Exception:  # noqa: BLE001
        return None


_NUM = re.compile(r"(?<![\w.-])\$?\d[\d,]*(?:\.\d+)?")


def _number_pool(text: str) -> set[float]:
    pool: set[float] = set()
    for t in _NUM.findall(text):
        try:
            v = abs(float(t.replace(",", "").lstrip("$")))
        except ValueError:
            continue
        # a writer may restate 5098500000 as $5.0985B or $5.1B, or 0.368 as 36.8%
        for scale in (1, 1e3, 1e6, 1e9, 0.01):
            for digits in (0, 1, 2, 3, 4):
                pool.add(round(v / scale, digits))
    return pool


def _claims(line: str) -> list[tuple[str, float]]:
    body = re.sub(r"\[ev-[0-9a-f]+\]|ev-[0-9a-f]+", "", line)
    out = []
    for tok in _NUM.findall(body):
        raw = tok.replace(",", "").lstrip("$")
        try:
            val = abs(float(raw))
        except ValueError:
            continue
        if (1900 <= val <= 2100) or (val < 10 and val.is_integer()):
            continue  # years and small ordinals (section numbers, "3 bullets") are not claims
        out.append((tok, val))
    return out


def _supported(val: float, pool: set[float]) -> bool:
    return any(round(val, d) == val and round(val, d) in pool for d in (0, 1, 2, 3, 4))


def lint_brief(brief: str, *, known_ids: set[str], inputs_text: str,
               evidence_text: dict[str, str] | None = None) -> dict[str, Any]:
    """Deterministic output checks.

    - unknown_ids: cited evidence that does not exist.
    - unsupported_numbers: numbers found nowhere in the writer's inputs (invented).
    - misattributed: numbers in a line that cites evidence, but appear in none of the cited rows (wrong citation).
    """
    cited = set(re.findall(r"ev-[0-9a-f]{6,}", brief))
    pool = _number_pool(inputs_text)
    unsupported, misattributed, checked = [], [], 0
    cache: dict[str, set[float]] = {}
    # A claim is bound to the citation group that follows it ("… $3.5B [ev-a][ev-b]. Next claim … [ev-c]"), so a
    # bullet with several sentences is checked sentence by sentence, and a table row by its own citation cell.
    segments: list[tuple[str, list[str]]] = []
    for line in brief.splitlines():
        parts = re.split(r"((?:\s*\[ev-[0-9a-f]{6,}\])+)", line)
        for k in range(0, len(parts), 2):
            group = parts[k + 1] if k + 1 < len(parts) else ""
            segments.append((parts[k], re.findall(r"ev-[0-9a-f]{6,}", group)))
    for line, ids in segments:
        for tok, val in _claims(line):
            if not _supported(val, pool):
                unsupported.append(tok)
                continue
            if ids and evidence_text is not None:
                checked += 1
                local: set[float] = set()
                for i in ids:
                    if i not in cache:
                        cache[i] = _number_pool(evidence_text.get(i, ""))
                    local |= cache[i]
                if not _supported(val, local):
                    misattributed.append(tok)
    return {"cited_ids": len(cited), "unknown_ids": sorted(cited - known_ids),
            "unsupported_numbers": sorted(set(unsupported))[:50],
            "numbers_checked_against_citations": checked,
            "misattributed_numbers": sorted(set(misattributed))[:50]}


def repair_citations(brief: str, *, evidence_text: dict[str, str]) -> tuple[str, dict[str, int]]:
    """Deterministic citation repair: a number whose cited evidence does not contain it gets the evidence row that
    does (filing fact or stored calculation), preferring calculation rows for derived figures. A number no row
    contains is marked "(unverified)". No model call; the lint then runs again on the result."""
    pools = {i: _number_pool(t) for i, t in evidence_text.items()}
    calc_first = sorted(evidence_text, key=lambda i: 0 if '"rule"' in evidence_text[i] else 1)
    stats = {"citations_added": 0, "marked_unverified": 0}
    out_lines = []
    for line in brief.splitlines():
        parts = re.split(r"((?:\s*\[ev-[0-9a-f]{6,}\])+)", line)
        for k in range(0, len(parts), 2):
            group = parts[k + 1] if k + 1 < len(parts) else ""
            ids = re.findall(r"ev-[0-9a-f]{6,}", group)
            if not ids:
                continue
            local = set().union(*(pools.get(i, set()) for i in ids))
            extra = []
            for tok, val in _claims(parts[k]):
                if _supported(val, local):
                    continue
                match = next((i for i in calc_first if i not in ids and _supported(val, pools[i])), None)
                if match:
                    extra.append(match)
                    local |= pools[match]
                    stats["citations_added"] += 1
                else:
                    parts[k] = parts[k].replace(tok, tok + " (unverified)", 1)
                    stats["marked_unverified"] += 1
            if extra:
                parts[k + 1] = group + "".join(f" [{i}]" for i in dict.fromkeys(extra))
        out_lines.append("".join(parts))
    return "\n".join(out_lines), stats


def _latest_release(identity) -> tuple[str | None, str]:
    """Text of the issuer's most recent earnings press release (8-K EX-99.x mentioning results)."""
    from sqlalchemy import select

    from db.base import SessionLocal
    from db.platform_models import SourceItem

    with SessionLocal() as db:
        rows = [r for r in db.scalars(select(SourceItem).where(SourceItem.kind == "filing"))
                if str((r.meta or {}).get("cik")) == str(identity.cik)
                and str((r.meta or {}).get("exhibit_type") or "").startswith("EX-99")
                and re.search(r"results|quarter", (r.text or "")[:3000], re.I)]
        if not rows:
            return None, ""
        r = max(rows, key=lambda r: r.published_at or r.available_at)
        return r.item_id, r.text or ""


async def usefulness_proxy(brief: str, identity, run_id: str) -> dict[str, Any]:
    """Proxy for PM usefulness, labelled as such. (1) Deterministic novelty: share of the brief's figures that the
    latest earnings release does not contain. (2) A judge from a different model family than the writer scores a
    fixed rubric. Neither replaces a PM rating."""
    from services.llm import gateway
    from services.llm.prompts import parse

    item_id, release = _latest_release(identity)
    body = re.sub(r"\[ev-[0-9a-f]+\]", "", brief)
    claims = {tok for line in body.splitlines() for tok, _ in _claims(line)}
    rel_pool = _number_pool(release)
    vals = {t: abs(float(t.replace(",", "").lstrip("$"))) for t in claims}
    beyond = sorted(t for t, v in vals.items() if not _supported(v, rel_pool))
    out: dict[str, Any] = {"label": "proxy, not a PM rating", "release_item": item_id,
                           "figures_in_brief": len(claims), "figures_not_in_release": len(beyond),
                           "share_beyond_release": round(len(beyond) / len(claims), 2) if claims else None}
    prompt = parse(_load_md(HERE / "prompts" / "brief_usefulness_judge.md"))
    res = await gateway.call("judge_a", prompt, {"release": release[:12000], "brief": brief},
                             ref={"run_id": f"{run_id}:judge", "workflow": "issuer_deep_dive", "step": "judge"},
                             overrides={"model": "deepseek/deepseek-v4.1-flash-1017", "max_output_tokens": 2500},
                             tier="analyst")
    out["judge"] = (_parse_json(res.content) if res else None) or {"abstained": getattr(res, "reason", "unparsed")}
    out["judge_model"] = getattr(res, "model", None)
    return out


def _compact_risk(risk: dict[str, Any]) -> dict[str, Any]:
    """Round floats so the writer sees the same numbers the brief is linted against."""
    def walk(v):
        if isinstance(v, float):
            return round(v, 2) if abs(v) < 1e5 else round(v)
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v
    return walk(risk)


async def run(args) -> dict[str, Any]:
    from db.base import SessionLocal
    from infra.connectors.runtime import sync_connection
    from infra.workspace import workspace_scope
    from services.agents_v2.tools.issuer import load_facts
    from services.auth import Principal
    from services.issuer import register as reg
    from services.issuer.risk import assess

    run_id = f"idd_{args.ticker.lower()}_{_now().strftime('%Y%m%d%H%M%S')}"
    stages: dict[str, Any] = {}
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"run_id": run_id, "ticker": args.ticker.upper(), "workspace": args.workspace,
                              "started_at": _now().isoformat(), "stages": stages}

    def spent_eur() -> float:
        return run_cost(run_id)["cost_usd"] * args.usd_to_eur

    with workspace_scope(args.workspace, "system"):
        # 1. register
        t = time.monotonic()
        with SessionLocal() as db:
            ua = default_user_agent(db)
        identity = await reg.resolve(args.ticker, user_agent=ua)
        with SessionLocal() as db:
            registered = reg.ensure_registered(db, identity, user_agent=ua, lookback_days=args.lookback_days,
                                               max_documents=args.max_documents)
            db.commit()
        stages["register"] = {"identity": identity.as_dict(), **registered, "seconds": round(time.monotonic() - t, 1)}
        print(f"[register] {identity.legal_name} CIK {identity.cik} FYE {identity.fiscal_year_end} → {registered['connection_id']}")

        # 2. ingestion (one-off, unscheduled)
        t = time.monotonic()
        if not args.skip_ingest:
            sync = await sync_connection(registered["connection_id"], trigger="manual", streams=["filings"],
                                         backfill_days=args.lookback_days)
            stages["ingest"] = {k: sync.get(k) for k in ("run_id", "status", "fetched", "new", "updated", "errors", "streams")}
        else:
            stages["ingest"] = {"skipped": True}
        stages["ingest"]["seconds"] = round(time.monotonic() - t, 1)
        print(f"[ingest] {json.dumps({k: v for k, v in stages['ingest'].items() if k != 'streams'}, default=str)}")

        # 3. extraction (tool-less cheap reader + verification), bounded concurrency
        t = time.monotonic()
        since = _now() - timedelta(days=args.lookback_days)
        with SessionLocal() as db:
            docs, skipped = select_documents(db, identity, since=since, limit=args.extract_docs)
            doc_ids = [d.item_id for d in docs]
        sem = asyncio.Semaphore(args.concurrency)
        reports = []

        async def one(item_id: str):
            from db.platform_models import SourceItem

            async with sem:
                if spent_eur() >= args.max_eur * 0.7:
                    return {"item_id": item_id, "skipped": "run budget (70% of --max-eur) reached before extraction"}
                with workspace_scope(args.workspace, "system"), SessionLocal() as db:
                    item = db.get(SourceItem, item_id)
                    r = await extract_document(db, item, issuer=identity.legal_name, ticker=identity.ticker,
                                               budget_chars=budget_for(item), run_id=f"{run_id}:extract")
                    return {"item_id": r.item_id, "title": r.title, "form": (item.meta or {}).get("form"),
                            "exhibit_type": (item.meta or {}).get("exhibit_type"),
                            "filing_date": (item.meta or {}).get("filing_date"), "chars": r.chars,
                            "sent_chars": r.sent_chars, "calls": r.calls, "kept": len(r.kept),
                            "rejected": r.rejected, "abstained": r.abstained}

        reports = await asyncio.gather(*(one(i) for i in doc_ids))
        kept = sum(r.get("kept", 0) for r in reports)
        rejected = [x for r in reports for x in r.get("rejected", [])]
        stages["extract"] = {"documents": len(doc_ids), "facts_kept": kept, "facts_rejected": len(rejected),
                             "rejection_reasons": _count(x["reason"].split(" ")[0] + " " + x["reason"].split(" ")[-1] for x in rejected),
                             "skipped_documents": skipped, "per_document": reports,
                             "seconds": round(time.monotonic() - t, 1)}
        print(f"[extract] docs={len(doc_ids)} kept={kept} rejected={len(rejected)} €{spent_eur():.3f}")

        # 4. scoring (deterministic)
        with SessionLocal() as db:
            facts = load_facts(db, identity.ticker)
        risk = assess(facts, args.price_grid or None)
        calc_ids = {}
        with SessionLocal() as db:
            from services.agents_v2.tools.issuer import _walk_ids
            from services.evidence import store as evidence

            for part in ("funding", "dilution", "delay"):
                inputs = sorted(set(_walk_ids(risk[part])))
                if not inputs:
                    continue
                ev = evidence.put(db, kind="tool_result", value=_compact_risk(risk[part]), producer="issuer:risk@2",
                                  inputs=inputs, run_id=run_id, visibility="workspace",
                                  meta={"issuer_calc": part, "ticker": identity.ticker})
                calc_ids[part] = ev.id
                risk[part]["calculation_evidence_id"] = ev.id
            db.commit()
        stages["score"] = {"facts_after_dedupe": len(facts), "calculation_evidence": calc_ids,
                           "levels": {k: risk[k]["level"] for k in ("funding", "dilution", "delay")}}
        print(f"[score] {stages['score']}")

        # 5. agent review (cheap model, tools, bounded rounds)
        findings: dict[str, Any] | None = None
        agent_evidence: set[str] = set()
        if not args.skip_agent and spent_eur() < args.max_eur * 0.8:
            from services.agents_v2.runner import run_agent

            t = time.monotonic()
            with SessionLocal() as db:
                pack = install_agent(db)
            principal = Principal(user_id="system", role="admin", audiences=("investment",),
                                  workspace_id=args.workspace)
            msg = (f"Ticker {identity.ticker} ({identity.legal_name}, fiscal year end {identity.fiscal_year_end}). "
                   f"Fund context: {args.holding_context or 'not supplied'}. Assess funding, delay and dilution risk "
                   f"from the verified facts and calculators, following your method. Reply with the JSON object only.")
            res = await run_agent("issuer_risk_analyst", msg, principal=principal, pack=pack,
                                  parent_run=run_id, budget_usd=args.agent_budget_usd)
            answer = res.get("answer") or res.get("output") or ""
            findings = _parse_json(answer if isinstance(answer, str) else json.dumps(answer))
            agent_evidence = set(res.get("source_evidence_ids") or [])
            stages["agent"] = {"stopped": res.get("stopped"), "abstained": res.get("abstained"),
                               "parsed": findings is not None, "tool_calls": res.get("tool_calls"),
                               "plan_status": res.get("plan_status"), "plan_nudges": res.get("plan_nudges"),
                               "plan": res.get("plan"),
                               "cited_evidence": len(res.get("ev_ids") or []), "model": res.get("answer_model"),
                               "thread_id": res.get("thread_id"), "seconds": round(time.monotonic() - t, 1),
                               "raw_answer": answer if findings is None else None}
            print(f"[agent] tools={res.get('tool_calls')} stopped={res.get('stopped')} plan={res.get('plan_status')} "
                  f"parsed={findings is not None} €{spent_eur():.3f}")

        # 6. brief (one writer call) + deterministic lint
        brief_path = None
        if not args.skip_brief and spent_eur() < args.max_eur * 0.9:
            from services.llm import gateway
            from services.llm.prompts import parse

            t = time.monotonic()
            prompt = parse(_load_md(HERE / "prompts" / "risk_brief_writer.md"))
            facts_view = [{k: f.get(k) for k in ("evidence_id", "calc_role", "subject", "amount", "amount_scale",
                                                 "scaled_amount", "as_of", "target_date", "conversion_rate",
                                                 "conversion_price", "capacity", "capacity_unit", "status",
                                                 "form", "filing_date", "quote") if f.get(k) not in (None, "")}
                          for f in sorted(facts, key=lambda f: f.get("filing_date") or "", reverse=True)[:120]]
            coverage = {"documents_read": [{k: r.get(k) for k in ("title", "form", "exhibit_type", "filing_date", "kept")}
                                           for r in reports if "title" in r],
                        "facts_kept": kept, "facts_rejected": len(rejected),
                        "rejection_reasons": stages["extract"]["rejection_reasons"],
                        "lookback_days": args.lookback_days, "prices": "no licensed price feed; dilution over a price grid"}
            inputs = {"identity": identity.as_dict(), "holding_context": args.holding_context or "not supplied",
                      "coverage": coverage, "risk": _compact_risk(risk), "findings": findings or {"note": "agent unavailable"},
                      "facts": facts_view}
            res = await gateway.call("writer", prompt, inputs, ref={"run_id": f"{run_id}:brief", "workflow": "issuer_deep_dive",
                                                                     "step": "brief"},
                                     overrides={"max_output_tokens": 8000}, tier="analyst")
            if res:
                brief = res.content.strip()
                known = {f["evidence_id"] for f in facts} | set(calc_ids.values()) | agent_evidence
                evidence_text: dict[str, str] = {}
                with SessionLocal() as db:
                    from db.data_models import Evidence
                    for i in set(re.findall(r"ev-[0-9a-f]{6,}", brief)):
                        row = db.get(Evidence, i)
                        if row is not None:
                            known.add(i)
                            evidence_text[i] = json.dumps(row.value, default=str)
                lint = lint_brief(brief, known_ids=known, inputs_text=json.dumps(inputs, default=str),
                                  evidence_text=evidence_text)
                repair = None
                if lint["misattributed_numbers"]:
                    with SessionLocal() as db:
                        from db.data_models import Evidence
                        candidates = {i: json.dumps(db.get(Evidence, i).value, default=str)
                                      for i in known if db.get(Evidence, i) is not None}
                    brief, repair = repair_citations(brief, evidence_text=candidates)
                    evidence_text.update({i: candidates[i] for i in re.findall(r"ev-[0-9a-f]{6,}", brief) if i in candidates})
                    first = lint
                    lint = lint_brief(brief, known_ids=known, inputs_text=json.dumps(inputs, default=str),
                                      evidence_text=evidence_text)
                    lint["before_repair"] = {k: first[k] for k in ("misattributed_numbers", "numbers_checked_against_citations")}
                    lint["repair"] = repair
                stages["brief"] = {"model": res.model, "lint": lint, "seconds": round(time.monotonic() - t, 1)}
                stages["usefulness_proxy"] = await usefulness_proxy(brief, identity, run_id)
                brief_path = out_dir / f"{identity.ticker}_risk_brief_{_now().strftime('%Y-%m-%d')}.md"
                header = (f"<!-- generated by services.issuer.deep_dive run {run_id}; model {res.model}; "
                          f"lint: {len(lint['unknown_ids'])} unknown ids, {len(lint['unsupported_numbers'])} unsupported numbers, "
                          f"{len(lint['misattributed_numbers'])}/{lint['numbers_checked_against_citations']} numbers not in their cited evidence -->\n")
                brief_path.write_text(header + brief + "\n")
            else:
                stages["brief"] = {"abstained": f"{res.reason}: {res.detail[:300]}"}
            print(f"[brief] {stages['brief'].get('lint') or stages['brief']}")

        report["cost"] = run_cost(run_id)
    report["risk"] = risk
    report["findings"] = findings
    report["cost"]["eur_at_rate"] = round(report["cost"]["cost_usd"] * args.usd_to_eur, 4)
    report["finished_at"] = _now().isoformat()
    report["brief_path"] = str(brief_path) if brief_path else None
    path = out_dir / f"{identity.ticker}_run_{run_id}.json"
    path.write_text(json.dumps(report, indent=1, default=str))
    print(f"[done] cost ${report['cost']['cost_usd']} report {path}")
    return report


def _count(values) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--workspace", required=True)
    p.add_argument("--ticker", required=True)
    p.add_argument("--holding-context", default="")
    p.add_argument("--lookback-days", type=int, default=365)
    p.add_argument("--max-documents", type=int, default=60, help="SEC document bodies per ingestion run")
    p.add_argument("--extract-docs", type=int, default=40, help="documents sent to extraction")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--price-grid", type=float, nargs="*", default=[])
    p.add_argument("--max-eur", type=float, default=2.0, help="stop starting new stages beyond this run spend")
    p.add_argument("--agent-budget-usd", type=float, default=0.40)
    p.add_argument("--usd-to-eur", type=float, default=0.95)
    p.add_argument("--skip-ingest", action="store_true")
    p.add_argument("--skip-agent", action="store_true")
    p.add_argument("--skip-brief", action="store_true")
    p.add_argument("--out", default="../docs/briefs")
    asyncio.run(run(p.parse_args(argv)))


if __name__ == "__main__":
    main()
