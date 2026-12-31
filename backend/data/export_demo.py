"""Export a public research demo from a disposable sanitization clone, never the runtime DB.

Default is a preparation audit only. --export writes the two dumps, referenced blobs and an audit receipt.
Unknown tables are empty in the clone; unknown source kinds and nonpublic portfolio inputs fail closed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pgvector.sqlalchemy  # noqa: F401 - register reflected vector columns
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

KEEP = set("""alembic_version workspaces workspace_config_revisions users workspace_members audiences
config_objects pack_releases pack_heads connections connection_streams connector_runs
kg_nodes kg_edges register_membership affiliations identities channels claims register_candidates
register_changelog contributor_scores resolution_judgements
items raw_items source_revisions source_snapshots item_embeddings coverage_gaps
stories story_items story_timeline extractions insights why_flagged suppression_log insight_ledger
features evidence lab_kpis lab_compute_contracts model_benchmarks experiment_cards products corrections
workflow_runs step_runs item_stages digest_runs llm_calls llm_cache
portfolio_imports portfolio_snapshots portfolio_positions economic_relationship_revisions
fund_finding_assessments fund_relevance_policy_revisions fund_finding_impacts
price_bars fundamentals holdings_13f""".split())
PUBLIC_CONNECTORS = set("rss crawl site_map page_diff arxiv github huggingface x youtube job_board edgar openalex bluesky gdelt prices".split())
PUBLIC_PRESETS = ("frontier/frontier.events@", "frontier/frontier.analyst@", "frontier/frontier.weekly_digest_",
                  "frontier/frontier.morning_note@", "frontier/frontier.weekly_reviews@", "frontier/assignment.operations.")
PUBLIC_CORRECTION_PRESETS = frozenset({"frontier/assignment.coverage_corrected.investment@0",
                                      "frontier/assignment.coverage_corrected.ai_team@0",
                                      "frontier/assignment.audience_review.investment@0",
                                      "frontier/assignment.audience_review.ai_team@0",
                                      "frontier/assignment.structured_report.investment@0",
                                      "frontier/assignment.structured_report.ai_team@0",
                                      "frontier/assignment.structured_report.revalidate@0",
                                      "frontier/assignment.investigation.smoke@0",
                                      "frontier/assignment.historical_completion@0",
                                      "frontier/assignment.alert_journey@0",
                                      "frontier/assignment.fortran_correction@0"})
SECRET_ENV = re.compile(r"(SECRET|TOKEN|API_KEY|PASSWORD|PRIVATE_KEY|ENCRYPTION_KEY)", re.I)


def pg_env(url):
    env = dict(os.environ)
    env.update(PGHOST=url.host or "localhost", PGPORT=str(url.port or 5432), PGUSER=url.username or "",
               PGPASSWORD=url.password or "", PGDATABASE=url.database or "")
    return env


def command(args, url, **kwargs):
    """Use matching container clients when host pg_dump is older/newer than the server."""
    container = os.getenv("PG_CLIENT_CONTAINER")
    opened = []
    env = pg_env(url)
    try:
        if container:
            env.update(PGHOST="127.0.0.1", PGPORT="5432")
            if args[0] == "pg_dump" and "-f" in args:
                index = args.index("-f")
                handle = open(args[index + 1], "wb")
                opened.append(handle)
                kwargs["stdout"] = handle
                args = args[:index] + args[index + 2:]
            elif args[0] == "pg_restore":
                handle = open(args[-1], "rb")
                opened.append(handle)
                kwargs["stdin"] = handle
                args = args[:-1]
            args = ["docker", "exec", "-i", *[v for key in ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE")
                        for v in ("-e", key)], container, *args]
        else:
            args = [os.getenv(args[0].upper() + "_BIN", args[0]), *args[1:]]
        result = subprocess.run(args, env=env, stderr=subprocess.PIPE, **kwargs)
        if result.returncode:
            raise RuntimeError(f"Postgres artifact command failed (exit {result.returncode}); no artifact published. Use a matching PG_CLIENT_CONTAINER or PG_DUMP_BIN/PG_RESTORE_BIN.")
    finally:
        for handle in opened:
            handle.close()


def known_secrets():
    return [(k, v.encode()) for k, v in os.environ.items() if SECRET_ENV.search(k) and len(v) >= 12]


def scan_bytes(data, location, secrets):
    matches = [key for key, value in secrets if value in data]
    if matches:
        raise RuntimeError(f"Credential match in {location}: environment names {', '.join(matches)}; values withheld")
    if re.search(rb"(?:sk-or-v1-[A-Za-z0-9]{30,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})", data):
        raise RuntimeError(f"Credential-shaped value in {location}; value withheld")


def credential_fields(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key.lower() in {"api_key", "bearer_token", "access_token", "refresh_token", "client_secret", "password", "authorization", "credentials", "secrets", "cookies"} and item:
                return True
            if credential_fields(item):
                return True
    elif isinstance(value, list):
        return any(credential_fields(item) for item in value)
    return False


def public_url(value):
    import ipaddress
    parsed = urlsplit(value or "")
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return False
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        if not ipaddress.ip_address(host).is_global:
            return False
    except ValueError:
        pass
    return not any(k.lower() in {"token", "api_key", "key", "password", "access_token", "signature", "x-amz-signature"}
                   for k, _ in parse_qsl(parsed.query))


def normalize_schema(engine):
    """Run the real downgrade only on the disposable clone; never pretend a schema was applied."""
    if not engine.url.database.startswith("fundthesia_demo_export_"):
        raise ValueError("Schema normalization requires a disposable export clone")
    target = "0060_comparison_fx"
    with engine.connect() as db:
        before = db.execute(text("select version_num from alembic_version")).scalars().all()
    if before != [target]:
        if before != ["0061_agent_goals"]:
            raise ValueError("Unreviewed source schema; export refused")
        env = dict(os.environ)
        env["ALEMBIC_DATABASE_URL"] = engine.url.render_as_string(hide_password=False)
        result = subprocess.run([sys.executable, "-m", "alembic", "downgrade", target], env=env,
            cwd=Path(__file__).resolve().parents[1], capture_output=True)
        if result.returncode:
            raise RuntimeError("Export clone's real Alembic downgrade failed; no artifact published")
    with engine.connect() as db:
        after = db.execute(text("select version_num from alembic_version")).scalars().all()
        has_goals = db.execute(text("select to_regclass('public.agent_goals')")).scalar()
    if after != [target] or has_goals is not None:
        raise RuntimeError("Export schema normalization did not remove the uncommitted goal table")
    return {"source_revision": before[0], "target_revision": target,
            "method": "alembic downgrade" if before != after else "already at target", "agent_goals_present": False}


def purge_private(db, schema, tables, cols, quote):
    """Apply the application's run privacy rules before discarding task/owner evidence."""
    runs = list(db.execute(text("select r.id from workflow_runs r where r.trigger='agent' "
        "or r.params->>'background_task_id' is not null or exists "
        "(select 1 from background_tasks t where t.workspace_id=r.workspace_id and t.workflow_run_id=r.id)" )).scalars())
    excluded_calls = list(db.execute(text("select id from llm_calls where run_id=any(:runs)"), {"runs": runs}).scalars())
    stories = list(db.execute(text("select id from stories where run_id=any(:runs) or namespace like 'private:%'"), {"runs": runs}).scalars())
    evidence = list(db.execute(text("select id from evidence where run_id=any(:runs) or visibility='private'"), {"runs": runs}).scalars())
    findings = list(db.execute(text("select id from insights where run_id=any(:runs) or story_id=any(:stories) "
        "or namespace like 'private:%' or evidence_ids ?| cast(:evidence as text[])"),
        {"runs": runs, "stories": stories, "evidence": evidence}).scalars())
    products = list(db.execute(text("select id from products where run_id=any(:runs) or namespace like 'private:%' "
        "or insight_ids ?| cast(:findings as text[]) or evidence_ids ?| cast(:evidence as text[])"),
        {"runs": runs, "findings": findings, "evidence": evidence}).scalars())
    params = {"runs": runs, "stories": stories, "findings": findings, "evidence": evidence, "products": products}
    identifiers = {"workflow_runs": "runs", "stories": "stories", "insights": "findings", "evidence": "evidence", "products": "products"}
    removed = {}
    # Reverse FK order prevents dependants from outliving private parents. Privacy is never inferred from a preset name.
    for table, _ in reversed(schema.get_sorted_table_and_fkc_names()):
        if table is None or table not in tables:
            continue
        clauses = []
        for col, key in (("run_id", "runs"), ("story_id", "stories"), ("insight_id", "findings"),
                         ("finding_id", "findings"), ("product_id", "products")):
            if col in cols[table]:
                clauses.append(f"{quote(col)}=any(:{key})")
        if table in identifiers:
            clauses.append(f"id=any(:{identifiers[table]})")
        if "visibility" in cols[table] and table not in {"llm_cache", "llm_calls", "budgets", "spend_reservations", "block_cache"}:
            clauses.append("visibility='private'")
        if clauses:
            removed[table] = db.execute(text(f"delete from {quote(table)} where " + " or ".join(clauses)), params).rowcount
    return {"private_workflow_runs": len(runs), "excluded_private_call_ids": excluded_calls,
            "reason": "Private execution lineage is excluded; source snapshot hashes are never rewritten to hide it.",
            "removed_rows": {k: v for k, v in removed.items() if v}}


def public_corrections_plan(db, workspace):
    """Read-only eligibility plan; apply it only in the guarded disposable clone."""
    private_runs = set(db.execute(text("select r.id from workflow_runs r where r.trigger='agent' "
        "or r.params->>'background_task_id' is not null or exists "
        "(select 1 from background_tasks t where t.workspace_id=r.workspace_id and t.workflow_run_id=r.id)")).scalars())
    findings = {r["id"]: r for r in db.execute(text("select id,story_id,run_id,namespace,supersedes_id,change_kind,evidence_ids "
        "from insights where workspace_id=:workspace"), {"workspace": workspace}).mappings()}
    stories = {r["id"]: r for r in db.execute(text("select id,run_id,namespace from stories where workspace_id=:workspace"),
        {"workspace": workspace}).mappings()}
    evidence = {r["id"]: r for r in db.execute(text("select id,run_id,visibility,source_item_id,inputs from evidence "
        "where workspace_id=:workspace"), {"workspace": workspace}).mappings()}
    sources = {r["item_id"]: r["url"] for r in db.execute(text("select item_id,url from items where workspace_id=:workspace"),
        {"workspace": workspace}).mappings()}
    products = {r["id"]: r for r in db.execute(text("select id,run_id,namespace,kind,key,period,insight_ids,evidence_ids "
        "from products where workspace_id=:workspace"), {"workspace": workspace}).mappings()}

    def namespace_public(value):
        return value == f"live:{workspace}" or isinstance(value, str) and value.startswith(f"replay:{workspace}:")

    def evidence_public(identifier, seen=None):
        seen = set() if seen is None else seen
        row = evidence.get(identifier)
        if identifier in seen or row is None or row["visibility"] != "workspace" or row["run_id"] in private_runs:
            return False
        if row["source_item_id"] is not None and not public_url(sources.get(row["source_item_id"])):
            return False
        return all(evidence_public(parent, seen | {identifier}) for parent in row["inputs"] or [])

    def source_backed(identifier, seen=None):
        seen = set() if seen is None else seen
        row = evidence.get(identifier)
        if row is None or identifier in seen:
            return False
        return bool(row["source_item_id"] and public_url(sources.get(row["source_item_id"]))) or any(
            source_backed(parent, seen | {identifier}) for parent in row["inputs"] or [])

    def finding_public(identifier):
        row = findings.get(identifier)
        story = stories.get(row["story_id"]) if row else None
        return bool(row and story and namespace_public(row["namespace"]) and namespace_public(story["namespace"])
            and row["run_id"] not in private_runs and story["run_id"] not in private_runs
            and row["evidence_ids"] and all(evidence_public(eid) for eid in row["evidence_ids"])
            and any(source_backed(eid) for eid in row["evidence_ids"]))

    kept, dropped = [], []
    for row in db.execute(text("select id,insight_id,superseded_id,kind,cited_by from corrections "
            "where workspace_id=:workspace"), {"workspace": workspace}).mappings():
        current, previous = findings.get(row["insight_id"]), findings.get(row["superseded_id"])
        if (not finding_public(row["insight_id"]) or not finding_public(row["superseded_id"])
                or current["supersedes_id"] != previous["id"] or current["story_id"] != previous["story_id"]
                or row["kind"] not in ("correction", "retraction") or row["kind"] != current["change_kind"]):
            dropped.append(row["id"])
            continue
        citations = []
        for citation in row["cited_by"] or []:
            if not isinstance(citation, dict) or set(citation) != {"product_id", "kind", "key", "period", "insight_id"}:
                continue
            product = products.get(citation["product_id"])
            if (product is None or product["run_id"] in private_runs or not namespace_public(product["namespace"])
                    or not all(finding_public(iid) for iid in product["insight_ids"] or [])
                    or not all(evidence_public(eid) for eid in product["evidence_ids"] or [])
                    or citation["insight_id"] not in (product["insight_ids"] or [])
                    or citation["insight_id"] not in (row["insight_id"], row["superseded_id"])
                    or any(citation[key] != product[key] for key in ("kind", "key", "period"))):
                continue
            citations.append(citation)
        kept.append({"id": row["id"], "cited_by": citations,
                     "removed_citation_count": len(row["cited_by"] or []) - len(citations)})
    return {"kept": kept, "dropped_ids": dropped}


def public_decision_call_ids(db, workspace="frontier"):
    """Admit standalone calls only through explicit retained public decision receipts."""
    found = set()
    legacy = {}
    def visit(value):
        if isinstance(value, dict):
            if isinstance(value.get("call_id"), str):
                found.add(value["call_id"])
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    for label, query in (
        ("fund_impacts", "select result from fund_finding_impacts where visibility='workspace'"),
        ("identity_decisions", "select evidence from resolution_judgements where \"by\" like 'llm:%'"),
        ("directory_decisions", "select jsonb_build_array(args,evidence) from register_changelog where actor like 'llm:%'"),
    ):
        legacy[label] = 0
        for result in db.execute(text(query)).scalars():
            before = len(found)
            visit(result)
            if before == len(found) and '"call_id"' not in json.dumps(result):
                legacy[label] += 1
    # This reviewed registration pilot uses guarded agent writes, not a private
    # agent-triggered workflow. Admit its decision only through public quotations.
    from services.verify.quotes import is_verbatim
    for evidence in db.execute(text("select evidence from register_changelog "
            "where actor='agent:register_agent@admin'")).scalars():
        if not isinstance(evidence, list) or not any(isinstance(e, dict) and e.get("decision_call_id") for e in evidence):
            continue
        for entry in evidence:
            if not isinstance(entry, dict) or not isinstance(entry.get("decision_call_id"), str):
                raise RuntimeError("Public researcher review lacks explicit decision provenance")
            call = db.execute(text("select workflow,prompt_ref,ts from llm_calls where id=:id"),
                              {"id": entry["decision_call_id"]}).mappings().one_or_none()
            approved_registration = {("assignment.researcher_review", "assignment_researcher_review@1"),
                                     ("assignment.researcher_anchor_review", "assignment_researcher_anchor_review@1")}
            source_url = entry.get("url") or entry.get("source_url")
            if (call is None or (call["workflow"], call["prompt_ref"]) not in approved_registration
                    or not public_url(source_url)):
                raise RuntimeError("Unreviewed standalone registration call; export refused")
            texts = db.execute(text("select text from items where url=:url and available_at<=:at"),
                               {"url": source_url, "at": call["ts"]}).scalars()
            if not any(is_verbatim(entry.get("quote", ""), body or "", min_len=8) for body in texts):
                raise RuntimeError("Public registration decision lacks retained source quotation")
            found.add(entry["decision_call_id"])
    from db.types import sha256
    for row in db.execute(text("select e.value,e.span_start,e.span_end,e.meta,i.text,i.url,i.available_at "
            "from evidence e join items i on i.item_id=e.source_item_id and i.workspace_id=e.workspace_id "
            "where e.producer='assignment:model_quote_enrichment' and e.visibility='workspace'")).mappings():
        meta = row["meta"] or {}
        call_id = meta.get("selection_call_id")
        call = db.execute(text("select workflow,prompt_ref,ts,input_digest,interface_digest from llm_calls where id=:id"),
                          {"id": call_id}).mappings().one_or_none()
        inputs = {"url": row["url"], "text": row["text"], "html_inspection": meta.get("supplemental_inspection")}
        if meta.get("selection_prompt") == "assignment_exact_quote_selection@5":
            excerpts = []
            for anchor, length in (("Q1 FY27 Financial Results", 400),
                    ("Non-GAAP Metric Reconciliation – Net Debt", 900), ("After quarter-end:", 600)):
                offset = (row["text"] or "").find(anchor)
                if offset < 0:
                    raise RuntimeError("Public quote selection excerpt anchor is absent")
                excerpts.append({"original_offset": offset, "text": row["text"][offset:offset + length]})
            inputs["text"] = {"scope": "Bounded excerpts of unchanged retained source; gaps are not contiguous text", "excerpts": excerpts}
        start, end = row["span_start"], row["span_end"]
        supported_selection = call is not None and (
            (call["workflow"] == "assignment.quote_enrichment"
             and re.fullmatch(r"assignment_exact_quote_selection@[1-5]", call["prompt_ref"] or ""))
            or (call["workflow"] == "frontier/assignment.fortran_correction@0"
                and call["prompt_ref"] == "assignment_exact_quote_selection@6"))
        if (not supported_selection
                or call["prompt_ref"] != meta.get("selection_prompt") or not public_url(row["url"])
                or row["available_at"] > call["ts"] or not isinstance(start, int) or not isinstance(end, int)
                or not 0 <= start < end <= len(row["text"] or "") or row["text"][start:end] != row["value"]
                or call["input_digest"] != meta.get("selection_input_digest")
                or call["input_digest"] != sha256(inputs)):
            raise RuntimeError("Public quote enrichment lacks exact retained source and model input provenance")
        # The reviewed quote-selector schema is fixed across these public pilot
        # prompt versions; its full schema is retained in the audit artifacts.
        expected_schema = "17a6b1022198f039fc4b423b11031c0150f2eed0ede8eaddcb5ee1d28464fe76"
        expected_interface = "27029a3460a0700788329154f56edcaa7765dcdb0d9ac39164c7950ea823fb25"
        if (meta.get("selection_schema_digest") != expected_schema or call["interface_digest"] != expected_interface
                or (meta.get("selection_interface_digest") and meta["selection_interface_digest"] != call["interface_digest"])):
            raise RuntimeError("Public quote enrichment model interface provenance differs")
        found.add(call_id)
    disclosure_prefix = "workspaces/" + hashlib.sha256(workspace.encode()).hexdigest()[:24] + "/public_disclosures/sha256/"
    disclosure_reviews = list(db.execute(text("select validation->'source_provenance' from portfolio_imports "
        "where validation->'source_provenance'->'calls' is not null")).scalars())
    for field in ("last_disclosure_refresh", "last_retained_disclosure_review"):
        disclosure_reviews.extend(db.execute(text(f"select meta->'{field}' from connections where connector_type='crawl' "
            f"and meta->'public_disclosure'->>'version'='public-disclosure-refresh/v1' and meta->'{field}'->'calls' is not null")).scalars())
    for review in disclosure_reviews:
        if not review.get("calls"):
            continue
        key = review.get("document_blob_key") or ""
        digest = review.get("sha256") or review.get("document_sha256") or ""
        if (not public_url(review.get("url")) or not key.startswith(disclosure_prefix) or not key.endswith(".pdf")
                or not re.fullmatch(r"[0-9a-f]{64}", digest) or Path(key).stem != digest):
            raise RuntimeError("Public disclosure review lacks bound retained public PDF provenance")
        visit(review["calls"])
    existing = set(db.execute(text("select id from llm_calls where id=any(:ids)"), {"ids": sorted(found)}).scalars())
    if found - existing:
        raise RuntimeError("A retained public decision references missing or private model-call provenance; export refused")
    return sorted(found), legacy


def sanitize(engine, workspace):
    if not engine.url.database.startswith("fundthesia_demo_export_"):
        raise ValueError("Sanitization is permitted only inside a disposable export clone")
    schema = inspect(engine)
    unexpected_schemas = set(schema.get_schema_names()) - {"public", "information_schema"}
    unexpected_schemas = {name for name in unexpected_schemas if not name.startswith("pg_")}
    if unexpected_schemas:
        raise ValueError("Unreviewed database schemas present; export refused")
    tables = set(schema.get_table_names())
    quote = engine.dialect.identifier_preparer.quote
    cols = {t: {c['name'] for c in schema.get_columns(t)} for t in tables}
    report = {"emptied_tables": sorted(tables - KEEP), "policy": "public-research-demo/v1", "workspace": workspace}
    with engine.begin() as db:
        preserve = {name: db.execute(text(f"select count(*) from {quote(name)}")).scalar()
                    for name in ("items", "insights", "products", "evidence", "portfolio_snapshots", "portfolio_positions", "fund_finding_impacts")}
        workspaces = db.execute(text("select id from workspaces")).scalars().all()
        if workspaces != [workspace]:
            raise ValueError("Export requires a source containing only the explicitly selected public research workspace")
        for table in ("stories", "insights", "products"):
            namespaces = db.execute(text(f"select distinct namespace from {quote(table)}")).scalars()
            if any(value != f"live:{workspace}" and not value.startswith(f"replay:{workspace}:") for value in namespaces):
                raise ValueError("Private research namespace present; export refused")
        kinds = set(db.execute(text("select distinct connector_type from connections")).scalars())
        if kinds - PUBLIC_CONNECTORS:
            raise ValueError("Unreviewed connector kinds present; export refused")
        pending_public = 0
        disclosure_prefix = "workspaces/" + hashlib.sha256(workspace.encode()).hexdigest()[:24] + "/public_disclosures/sha256/"
        for status, provenance in db.execute(text("select status, validation->'source_provenance' from portfolio_imports")):
            provenance = provenance or {}
            if not public_url(provenance.get("url")):
                raise ValueError("Portfolio input without public URL provenance; export refused")
            if status != "accepted":
                key = provenance.get("document_blob_key") or ""
                digest = provenance.get("sha256") or ""
                if (status != "staged" or not key.startswith(disclosure_prefix) or not key.endswith(".pdf")
                        or not re.fullmatch(r"[0-9a-f]{64}", digest) or Path(key).stem != digest):
                    raise ValueError("Pending portfolio input lacks retained public PDF provenance; export refused")
                pending_public += 1
        report["public_pending_portfolio_imports"] = pending_public
        for url in db.execute(text("select distinct url from items where url is not null")).scalars():
            if not public_url(url):
                raise ValueError("Nonpublic or credential-bearing source URL; export refused")
        if db.execute(text("select count(*) from raw_items where payload->>'private' = 'true'")).scalar():
            raise ValueError("Private provider records present; export refused")
        for table in ('config_objects', 'workspace_config_revisions'):
            for body in db.execute(text(f"select body from {quote(table)}")).scalars():
                if credential_fields(body):
                    raise ValueError(f"Credential fields in {table}; export refused")
        # Append-only protections are bypassed only in this named disposable clone, then restored.
        for table in sorted(tables):
            db.execute(text(f"alter table {quote(table)} disable trigger user"))
        report["privacy_exclusion"] = purge_private(db, schema, tables, cols, quote)
        correction_plan = public_corrections_plan(db, workspace)
        if correction_plan["dropped_ids"]:
            db.execute(text("delete from corrections where id=any(:ids)"), {"ids": correction_plan["dropped_ids"]})
        for correction in correction_plan["kept"]:
            if correction["removed_citation_count"]:
                db.execute(text("update corrections set cited_by=cast(:value as jsonb) where id=:id"),
                    {"id": correction["id"], "value": json.dumps(correction["cited_by"])})
        report["public_corrections"] = {"retained_ids": [r["id"] for r in correction_plan["kept"]],
            "dropped_count": len(correction_plan["dropped_ids"]),
            "removed_private_or_unavailable_citations": sum(r["removed_citation_count"] for r in correction_plan["kept"])}
        # Truncate unknown/private queues, chat, checkpoints, session tokens, uploads and traces together.
        omitted = sorted(tables - KEEP)
        if omitted:
            db.execute(text("truncate table " + ", ".join(quote(t) for t in omitted) + " restart identity cascade"))
        db.execute(text("update connections set secrets='{}', config='{}', is_enabled=false, owner_user_id=null, "
                        "last_check_message=null, meta=meta - 'credentials' - 'headers'"))
        db.execute(text("update audiences set channels='[]', delivery='{}'"))
        db.execute(text("update users set email=user_id || '@demo.invalid', name=user_id, prefs='{}'"))
        unknown_users = db.execute(text("select count(*) from users where user_id not in ('admin','demo-user','demo','reviewer')")).scalar()
        if unknown_users:
            raise ValueError("Non-demo users present; export refused rather than republishing personal identities")
        db.execute(text("update users set read_only=true where user_id in ('admin','reviewer')"))
        db.execute(text("update workspace_members set read_only=true where user_id in ('admin','reviewer')"))
        runs = db.execute(text("select id,preset,params from workflow_runs")).all()
        public_parameters = {"audience", "agent_budget_usd", "analyst", "analyst_lookback_days", "analyst_max_entities",
            "analyst_only", "days", "digest_key", "historical_dataset", "implications", "max_items",
            "__preset_body__", "replay_namespace", "research_decisions", "research_historical", "skip_sync",
            "source_item_ids", "_source_manifest", "insight_ids", "capability_smoke", "language", "historical_sampling",
            "source_product_id", "report_review_profile", "analysis_finding_ids", "inbox_only"}
        if any((not preset.startswith(PUBLIC_PRESETS) and preset not in PUBLIC_CORRECTION_PRESETS)
               or set(params or {}) - public_parameters for _, preset, params in runs):
            raise ValueError("Unreviewed workflow or private input parameters present; export refused")
        public_findings = set(db.execute(text("select id from insights")).scalars())
        public_products = set(db.execute(text("select id from products")).scalars())
        for _, _, params in runs:
            params = params or {}
            if "inbox_only" in params and params["inbox_only"] is not True:
                raise ValueError("Public alert journey must remain inbox-only")
            research = params.get("research_decisions") or {}
            if isinstance(research, dict) and "report_repair_product_id" in research:
                repair_id = research["report_repair_product_id"]
                if not isinstance(repair_id, str) or repair_id not in public_products:
                    raise ValueError("Report repair lacks a retained public source product")
            if "source_product_id" in params and (not isinstance(params["source_product_id"], str)
                    or params["source_product_id"] not in public_products):
                raise ValueError("Report revalidation lacks a retained public source product")
            if "report_review_profile" in params and params["report_review_profile"] != "report_review":
                raise ValueError("Unreviewed public report review profile")
            sample = params.get("historical_sampling")
            if sample is not None and (not isinstance(sample, dict)
                    or set(sample) != {"selection", "period_index", "preceding_incomplete_periods"}
                    or sample.get("selection") != "chronological_prefix"
                    or type(sample.get("period_index")) is not int or not 0 <= sample["period_index"] < 90
                    or type(sample.get("preceding_incomplete_periods")) is not int
                    or not 0 <= sample["preceding_incomplete_periods"] <= sample["period_index"]):
                raise ValueError("Unreviewed historical sampling context; export refused")
            if "language" in params and (not isinstance(params["language"], str) or params["language"] not in ("en", "de")):
                raise ValueError("Unreviewed public report language; export refused")
            for field in ("insight_ids", "analysis_finding_ids"):
                if field in params and (not isinstance(params[field], list)
                        or any(not isinstance(value, str) or value not in public_findings for value in params[field])):
                    raise ValueError("Workflow finding references are not retained public findings; export refused")
            if "capability_smoke" in params and params["capability_smoke"] != (
                    "Older 2025 public coauthored research captured today; not a 90-day or recent-event claim."):
                raise ValueError("Unreviewed capability probe annotation; export refused")
        allowed = [rid for rid, _, _ in runs]
        # Remove any user/chat-specific workflow context, retain public pipeline receipts and snapshot hashes.
        decision_calls, legacy_receipts = public_decision_call_ids(db, workspace)
        db.execute(text("delete from llm_calls where (run_id is null or not (run_id = any(:ids))) "
                        "and not (id = any(:decision_calls))"), {"ids": allowed, "decision_calls": decision_calls})
        report["retained_public_decision_call_ids"] = decision_calls
        report["legacy_public_decision_receipts_without_call_id"] = legacy_receipts
        db.execute(text("delete from llm_cache where key not in (select cache_key from llm_calls where cache_key is not null)"))
        db.execute(text("delete from step_runs where not (run_id = any(:ids))"), {"ids": allowed})
        db.execute(text("delete from workflow_runs where not (id = any(:ids))"), {"ids": allowed})
        db.execute(text("update llm_calls set error=null, execution_origin=null"))
        db.execute(text("update workflow_runs set triggered_by='demo:public-research', error=null, "
                        "params=params - 'user_id' - 'thread_id' - 'conversation_id' - 'message' - 'prompt'"))
        for table in ('fund_finding_impacts', 'fund_finding_assessments', 'economic_relationship_revisions'):
            if table in tables and 'visibility' in cols[table]:
                if db.execute(text(f"select count(*) from {quote(table)} where visibility <> 'workspace'")).scalar():
                    raise ValueError(f"Private portfolio research in {table}; export refused")
        # Every retained row is scanned after explicit credential removal. Do not silently rewrite evidence hashes.
        secret_values = known_secrets()
        counts = {}
        for table in sorted(tables):
            count = db.execute(text(f"select count(*) from {quote(table)}")).scalar()
            counts[table] = count
            if table not in KEEP and count:
                raise RuntimeError(f"Private table {table} was not empty")
            if not count:
                continue
            for row in db.execute(text(f"select row_to_json(t)::text from {quote(table)} t")):
                scan_bytes(row[0].encode(), f"table {table}", secret_values)
        removed_private = report["privacy_exclusion"]["removed_rows"]
        if any(counts.get(name) != count - removed_private.get(name, 0) for name, count in preserve.items()):
            raise RuntimeError("Sanitization unexpectedly removed retained public research; export refused")
        report['research_counts_before_privacy_filter'] = preserve
        report['preserved_research_counts'] = {name: counts[name] for name in preserve}
        for table in sorted(tables):
            db.execute(text(f"alter table {quote(table)} enable trigger user"))
        report['table_counts'] = counts
        report['retained_public_workflow_runs'] = len(allowed)
    return report


def blobs(engine, root, stage, secrets, workspace):
    keys = set()
    with engine.connect() as db:
        keys.update(db.execute(text("select distinct blob_key from raw_items where blob_key is not null")).scalars())
        keys.update(db.execute(text("select distinct file_key from portfolio_imports")).scalars())
        documents = set(db.execute(text("select distinct payload->>'document_blob_key' from raw_items "
            "where payload->>'document_blob_key' is not null")).scalars())
        documents.update(db.execute(text("select distinct validation->'source_provenance'->>'document_blob_key' "
            "from portfolio_imports where validation->'source_provenance'->>'document_blob_key' is not null")).scalars())
        prefix = "workspaces/" + hashlib.sha256(workspace.encode()).hexdigest()[:24] + "/public_disclosures/sha256/"
        if any(not key.startswith(prefix) or not key.endswith(".pdf") for key in documents):
            raise RuntimeError("Public disclosure reference is outside its approved content-addressed namespace")
        keys.update(documents)
    inventory = []
    archive = stage / 'demo-blobs.tar.gz'
    with tarfile.open(archive, 'w:gz') as output:
        for key in sorted(keys):
            path = root / key
            if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink() or not path.is_file():
                raise RuntimeError("Missing or unsafe referenced public blob; export refused")
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            if path.stem != digest:
                raise RuntimeError("Referenced public blob hash mismatch; export refused")
            scan_bytes(content, 'referenced public blob', secrets)
            info = output.gettarinfo(str(path), arcname=key)
            info.uid = info.gid = 0
            info.uname = info.gname = ''
            info.mtime = 0
            with path.open('rb') as handle:
                output.addfile(info, handle)
            inventory.append({'key': key, 'sha256': digest, 'bytes': len(content)})
    return inventory


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', default='frontier')
    parser.add_argument('--out', default=str(Path(__file__).resolve().parents[2] / 'data'))
    parser.add_argument('--export', action='store_true', help='Write distributable artifacts after clone checks pass')
    args = parser.parse_args(argv)
    if not os.getenv('DATABASE_URL'):
        parser.error('Set DATABASE_URL explicitly to the public research source database')
    source = make_url(os.environ['DATABASE_URL'])
    if not source.database or source.database.startswith('fundthesia_demo_export_'):
        raise ValueError('A non-export source database is required')
    for binary in (('docker',) if os.getenv('PG_CLIENT_CONTAINER') else ('pg_dump', 'pg_restore')):
        if not shutil.which(os.getenv(binary.upper() + '_BIN', binary)):
            raise RuntimeError(f'{binary} is required')
    target_name = 'fundthesia_demo_export_' + datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    target = source.set(database=target_name)
    admin = create_engine(source.set(database='postgres'), isolation_level='AUTOCOMMIT')
    clone = None
    try:
        with admin.connect() as db:
            db.execute(text(f'create database "{target_name}"'))
        with tempfile.TemporaryDirectory(prefix='fundthesia-demo-export-') as private:
            stage = Path(private)
            command(['pg_dump', '-Fc', '--no-owner', '--no-privileges', '-f', str(stage/'source.dump')], source)
            command(['pg_restore', '--no-owner', '--no-privileges', '--exit-on-error', '-d', target_name,
                     str(stage/'source.dump')], target, stdout=subprocess.DEVNULL)
            clone = create_engine(target)
            report = sanitize(clone, args.workspace)
            report['schema'] = normalize_schema(clone)
            report['table_counts'].pop('agent_goals', None)
            report['blobs'] = blobs(clone, Path(os.environ.get('BLOB_DIR', 'data/files/blobs')), stage, known_secrets(), args.workspace)
            report.update(created_at=datetime.now(timezone.utc).isoformat(), source_database=source.database,
                          mode='export' if args.export else 'audit_only', credential_scan='passed',
                          private_tables='empty', connections='disabled and credential-free',
                          auth='no tokens/session credentials; hydration seeds explicit demo principals')
            if args.export:
                command(['pg_dump', '-Fc', '--no-owner', '--no-privileges', '--exclude-table-data=llm_cache',
                         '-f', str(stage/'demo.dump')], target)
                command(['pg_dump', '-Fc', '--no-owner', '--no-privileges', '-t', 'llm_cache',
                         '-f', str(stage/'llm_cache.dump')], target)
                report['artifacts'] = {name: {'bytes': (stage/name).stat().st_size,
                    'sha256': hashlib.sha256((stage/name).read_bytes()).hexdigest()}
                    for name in ('demo.dump', 'llm_cache.dump', 'demo-blobs.tar.gz')}
                out = Path(args.out)
                out.mkdir(parents=True, exist_ok=True)
                # Receipt last: interrupted replacement is detected by hash checks before hydrate.
                for name in report['artifacts']:
                    temp = out / (name + '.tmp')
                    shutil.copyfile(stage/name, temp)
                    os.replace(temp, out/name)
                receipt = out/'demo-manifest.json'
                receipt.with_suffix('.json.tmp').write_text(json.dumps(report, indent=2)+'\n')
                os.replace(receipt.with_suffix('.json.tmp'), receipt)
            print(json.dumps({k: v for k, v in report.items() if k not in ('blobs', 'table_counts')}
                | {'referenced_blobs': len(report['blobs']), 'retained_rows': sum(report['table_counts'].values()),
                   'research_counts': {name: report['table_counts'].get(name, 0) for name in
                       ('items', 'insights', 'products', 'evidence', 'portfolio_positions', 'fund_finding_impacts', 'llm_cache')}}, indent=2))
    finally:
        if clone is not None:
            clone.dispose()
        with admin.connect() as db:
            db.execute(text(f'drop database if exists "{target_name}" with (force)'))
        admin.dispose()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
