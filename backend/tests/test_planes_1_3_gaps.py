"""Planes 1–3 gaps (audit 2026-11-14): budget hold replay and estimate, Message Batches backfill, block budget
and cache, run caps, typed connector outcomes, standard models, blobs, Form D, fundamentals, push receivers,
outbox handlers, reconciler, entity resolution, discovery, ML port, page-diff rules, token auth, revert."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from services.llm.prompts import inline
from services.llm.providers import ProviderResponse
from services.llm.types import Abstain, LLMResult, Usage
from services.workflow.step import StepContext, step
from tests.helpers import prompt_body, put, seed_profiles


class Out(BaseModel):
    label: str
    score: float


P = inline("gaps", "Classify.", "Text: {{text}}")


# ---------------------------------------------------------------------------
# 1–2. budget hold replay; the pre-check includes the call's estimate
# ---------------------------------------------------------------------------


async def test_held_calls_replay_once_budget_has_room(db, fake_llm):
    from db.llm_models import HeldCall
    from services.llm import budget, gateway

    seed_profiles(db)
    fake_llm.script = lambda req: {"label": "x", "score": 0.1}
    budget.set_budget(db, scope="workflow", scope_key="wfh", period="day", cap_usd=1e-9, action="hold")
    db.commit()
    r = await gateway.call("triage", P, {"text": "held one"}, schema=Out, ref={"workflow": "wfh"})
    assert isinstance(r, Abstain) and r.reason == "budget_hold"
    assert len(fake_llm.calls) == 0

    # still over budget → stays held, no duplicate row
    stats = await gateway.replay_held()
    assert stats == {"done": 0, "failed": 0, "still_held": 1}
    db.expire_all()
    assert db.query(HeldCall).count() == 1 and db.query(HeldCall).one().status == "held"

    # the period "resets" (cap raised) → replayed, done, response cached under the live key
    budget.set_budget(db, scope="workflow", scope_key="wfh", period="day", cap_usd=10, action="hold")
    db.commit()
    stats = await gateway.replay_held()
    assert stats["done"] == 1 and len(fake_llm.calls) == 1
    db.expire_all()
    row = db.query(HeldCall).one()
    assert row.status == "done" and row.result["call_id"] and row.attempts == 1
    again = await gateway.call("triage", P, {"text": "held one"}, schema=Out, ref={"workflow": "wfh"})
    assert isinstance(again, LLMResult) and again.cache_hit and again.parsed.label == "x"

    # a replay that abstains is marked failed
    budget.set_budget(db, scope="workflow", scope_key="wfh", period="day", cap_usd=1e-9, action="hold")
    db.commit()
    await gateway.call("triage", P, {"text": "held two"}, schema=Out, ref={"workflow": "wfh"})
    budget.set_budget(db, scope="workflow", scope_key="wfh", period="day", cap_usd=10, action="hold")
    db.commit()
    fake_llm.script = lambda req: "never json"
    stats = await gateway.replay_held()
    assert stats["failed"] == 1
    db.expire_all()
    assert {r.status for r in db.query(HeldCall)} == {"done", "failed"}


async def test_budget_precheck_includes_estimate(db, fake_llm):
    from services.llm import budget, gateway

    seed_profiles(db)
    fake_llm.script = lambda req: {"label": "x", "score": 0.1}
    # nothing spent yet; one triage call is estimated at ~$0.001 (500 output tokens at $2/M)
    budget.set_budget(db, scope="workflow", scope_key="wfe", period="day", cap_usd=0.0005, action="skip_llm")
    db.commit()
    r = await gateway.call("triage", P, {"text": "est"}, schema=Out, ref={"workflow": "wfe"})
    assert isinstance(r, Abstain) and r.reason == "budget_skip" and len(fake_llm.calls) == 0
    budget.set_budget(db, scope="workflow", scope_key="wfe", period="day", cap_usd=0.01, action="skip_llm")
    db.commit()
    r = await gateway.call("triage", P, {"text": "est"}, schema=Out, ref={"workflow": "wfe"})
    assert isinstance(r, LLMResult)


# ---------------------------------------------------------------------------
# 3. Message Batches backfill path (mocked Anthropic API)
# ---------------------------------------------------------------------------


async def test_batch_backfill_fills_live_cache(db, monkeypatch):
    from db.llm_models import LLMBatch, LLMCall
    from services.llm import batches, gateway

    seed_profiles(db, {"triage": {"model": "anthropic/claude-haiku-5-5", "max_output_tokens": 400}})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODE", "live")
    monkeypatch.setenv("USD_TO_EUR", "1")
    submitted: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "test-key"
        url = str(request.url)
        if request.method == "POST" and url.endswith("/messages/batches"):
            submitted.update(json.loads(request.content))
            return httpx.Response(200, json={"id": "msgbatch_1", "processing_status": "in_progress"})
        if url.endswith("/messages/batches/msgbatch_1"):
            return httpx.Response(200, json={"id": "msgbatch_1", "processing_status": "ended",
                                             "results_url": "https://api.anthropic.com/v1/results/msgbatch_1"})
        if url.endswith("/messages/batches/msgbatch_1/results"):
            lines = []
            for r in submitted["requests"]:
                label = "up" if "a" in r["custom_id"] else "down"
                lines.append(json.dumps({"custom_id": r["custom_id"], "result": {"type": "succeeded", "message": {
                    "model": "claude-haiku-5-5", "stop_reason": "end_turn",
                    "content": [{"type": "text", "text": json.dumps({"label": label, "score": 0.5})}],
                    "usage": {"input_tokens": 100, "output_tokens": 20}}}}))
            return httpx.Response(200, text="\n".join(lines))
        return httpx.Response(404)

    t = httpx.MockTransport(handler)
    res = await batches.backfill("triage", P, {"a1": {"text": "alpha"}, "b1": {"text": "beta"}}, schema=Out,
                                 ref={"workflow": "bf"}, transport=t, poll_s=0)
    assert res["submitted"] == 2 and res["cached"] == 0
    assert res["results"]["a1"].label == "up" and res["results"]["b1"].label == "down"
    db.expire_all()
    assert db.query(LLMBatch).one().status == "ended"
    calls = db.query(LLMCall).filter(LLMCall.batch_id.is_not(None)).all()
    assert len(calls) == 2 and all(c.cost_usd > 0 for c in calls)
    # the live path now hits the cache at $0 (cache_only: no provider at all)
    monkeypatch.setenv("LLM_MODE", "cache_only")
    live = await gateway.call("triage", P, {"text": "alpha"}, schema=Out)
    assert isinstance(live, LLMResult) and live.cache_hit and live.parsed.label == "up"
    # a second backfill over the same inputs submits nothing
    res2 = await batches.backfill("triage", P, {"a1": {"text": "alpha"}}, schema=Out, transport=t, poll_s=0)
    assert res2["submitted"] == 0 and res2["cached"] == 1


# ---------------------------------------------------------------------------
# 4. block budget_usd, cache: by_input_hash, run caps
# ---------------------------------------------------------------------------

GAP_CALLS: dict[str, int] = {}


@step("gap.source", output="list[str]")
def gap_source(ctx: StepContext, inp):
    return ["k1", "k2"]


@step("gap.spend", kind="llm", prompt="gap_p", profile="cheap")
async def gap_spend(ctx: StepContext, inp):
    GAP_CALLS["spend"] = GAP_CALLS.get("spend", 0) + 1
    r1 = await ctx.llm({"x": "one"})
    r2 = await ctx.llm({"x": "two"})
    return [type(r1).__name__, type(r2).__name__]


@step("gap.count", input="list[str]", output="dict")
def gap_count(ctx: StepContext, inp):
    GAP_CALLS["count"] = GAP_CALLS.get("count", 0) + 1
    return {"n": len(inp), "items": inp}


def _seed_gap(db, preset: dict, blocks: dict | None = None) -> None:
    seed_profiles(db)
    put(db, "gap", "pack", "gap", {"name": "gap"})
    put(db, "gap", "prompt", "gap_p", prompt_body("gap_p", 1, "Say.", "X: {{x}}", role="cheap"))
    for key, body in (blocks or {}).items():
        put(db, "gap", "block", key, body)
    put(db, "gap", "preset", preset["name"], preset)


def _expensive(req):
    return ProviderResponse(content="ok", usage=Usage(input_tokens=10, output_tokens=5000))  # $0.01 at fake rates


async def test_block_budget_abstains_and_refuses_further_calls(db, fake_llm):
    from db.workflow_models import StepRun
    from services.workflow import engine

    fake_llm.script = _expensive
    _seed_gap(db, {"name": "b1", "steps": [{"id": "spend", "block": "gap.spend"}]},
              {"gap.spend": {"block": "gap.spend", "impl": {"kind": "llm"}, "budget_usd": 0.002}})
    run = await engine.run_preset("gap", "b1", checkpointer=InMemorySaver())
    assert len(fake_llm.calls) == 1  # the second call was refused before the provider
    db.expire_all()
    srow = db.query(StepRun).filter(StepRun.step == "spend").one()
    assert srow.status == "abstained"
    assert srow.detail["budget"]["refused_calls"] == 1 and srow.detail["abstain"]["reason"] == "budget_exceeded"
    assert run["status"] == "succeeded"


async def test_cache_by_input_hash_skips_recompute(db, fake_llm):
    from db.workflow_models import StepRun
    from services.workflow import engine

    GAP_CALLS.clear()
    _seed_gap(db, {"name": "c1", "steps": [{"id": "src", "block": "gap.source"},
                                           {"id": "count", "block": "gap.count", "input_from": "src"}]},
              {"gap.count": {"block": "gap.count", "impl": {"kind": "deterministic"}, "cache": "by_input_hash"}})
    r1 = await engine.run_preset("gap", "c1", checkpointer=InMemorySaver())
    r2 = await engine.run_preset("gap", "c1", checkpointer=InMemorySaver())
    assert r1["status"] == r2["status"] == "succeeded"
    assert GAP_CALLS["count"] == 1
    assert r2["output"]["count"] == {"n": 2, "items": ["k1", "k2"]}
    db.expire_all()
    details = [s.detail.get("cache") for s in db.query(StepRun).filter(StepRun.step == "count")
               .order_by(StepRun.started_at)]
    assert details == ["stored", "hit"]


async def test_run_budget_cap_fails_between_steps_and_degrades_at_end(db, fake_llm):
    from services.workflow import engine

    GAP_CALLS.clear()
    fake_llm.script = _expensive
    _seed_gap(db, {"name": "r1", "caps": {"budget_usd": 0.001},
                   "steps": [{"id": "spend", "block": "gap.spend"},
                             {"id": "count", "block": "gap.count", "input_from": "spend"}]})
    run = await engine.run_preset("gap", "r1", checkpointer=InMemorySaver())
    assert run["status"] == "failed" and "caps.budget_usd" in run["error"]
    assert GAP_CALLS.get("count", 0) == 0  # never ran

    put(db, "gap", "preset", "r2", {"name": "r2", "caps": {"budget_usd": 0.001},
                                    "steps": [{"id": "spend", "block": "gap.spend"}]})
    run = await engine.run_preset("gap", "r2", checkpointer=InMemorySaver())
    assert run["status"] == "degraded" and run["cost_usd"] > 0.001


# ---------------------------------------------------------------------------
# 5. typed connector outcomes, fallback chain, coverage gap instead of an empty list
# ---------------------------------------------------------------------------


async def test_http_5xx_and_timeouts_are_unavailable_missing_key_not_configured():
    from infra.connectors.base import ErrorClass, NotConfigured, Unavailable
    from infra.connectors.sources.x import XConnector
    from infra.connectors.testing import make_connector, mock_transport

    conn = make_connector(XConnector, {"handles": ["a"]},
                          transport=mock_transport({"https://": httpx.Response(503, text="down")}))
    with pytest.raises(Unavailable) as exc:
        await conn.ctx.http.get("https://api.example/x")
    assert exc.value.status_code == 503 and exc.value.error_class == ErrorClass.RETRYABLE

    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)

    conn2 = make_connector(XConnector, {"handles": ["a"]}, transport=httpx.MockTransport(boom))
    with pytest.raises(Unavailable):
        await conn2.ctx.http.get("https://api.example/x")
    with pytest.raises(NotConfigured) as nc:
        conn._headers()
    assert nc.value.error_class == ErrorClass.AUTH
    with pytest.raises(NotConfigured):
        conn.require_secret("bearer_token")


def _conn(db, ctype: str, config: dict, *, name: str) -> str:
    from db.platform_models import Connection
    from db.types import new_id

    cid = new_id("conn")
    db.add(Connection(connection_id=cid, connector_type=ctype, category="source", name=name, slug=cid, config=config))
    db.commit()
    return cid


FEED = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Post one</title><link>https://ex.com/1</link><guid>1</guid><pubDate>Mon, 09 Nov 2026 10:00:00 GMT</pubDate></item>
</channel></rss>"""


async def test_unavailable_falls_through_to_next_connection_and_gaps_otherwise(db):
    from db.data_models import CoverageGap
    from infra.connectors import runtime

    def handler(request):
        if request.url.host == "primary.example":
            return httpx.Response(503, text="maintenance")
        return httpx.Response(200, content=FEED)

    runtime.HTTP_TRANSPORT_OVERRIDE = httpx.MockTransport(handler)
    try:
        fb = _conn(db, "rss", {"feeds": ["https://mirror.example/feed"]}, name="mirror")
        primary = _conn(db, "rss", {"feeds": ["https://primary.example/feed"], "fallbacks": [fb]}, name="primary")
        res = await runtime.sync_connection(primary)
        assert res["status"] == "succeeded"
        assert res["streams"]["_fallbacks"]["entries"]["served_by"] == fb
        lone = _conn(db, "rss", {"feeds": ["https://primary.example/other"]}, name="lone")
        from infra.connectors.base import ConnectorError

        with pytest.raises(ConnectorError):  # nobody could serve it: the sync fails (retryable)
            await runtime.sync_connection(lone)
        db.expire_all()
        gaps = db.query(CoverageGap).filter(CoverageGap.source == lone).all()
        assert len(gaps) == 1 and gaps[0].kind == "unavailable"
    finally:
        runtime.HTTP_TRANSPORT_OVERRIDE = None


async def test_coverage_gap_returned_instead_of_empty_list(db):
    from db.data_models import CoverageGap
    from db.types import new_id
    from infra.connectors.coverage import items_or_gap

    cid = _conn(db, "rss", {"feeds": ["https://ex.com/f"]}, name="quiet feed")
    a, b = datetime(2026, 11, 1, tzinfo=timezone.utc), datetime(2026, 11, 8, tzinfo=timezone.utc)
    res = items_or_gap(db, connection_ids=[cid], start=a, end=b)
    assert res["items"] == [] and not res["complete"] and res["coverage_gaps"][0]["kind"] == "not_synced"
    db.add(CoverageGap(id=new_id("gap"), source=cid, stream="entries", window_start=a, window_end=b,
                       reason="HTTP 503", kind="unavailable"))
    db.commit()
    res = items_or_gap(db, connection_ids=[cid], start=a, end=b)
    kinds = {g["kind"] for g in res["coverage_gaps"]}
    assert "unavailable" in kinds and "not evidence of absence" in res["coverage_gaps"][0]["message"]


# ---------------------------------------------------------------------------
# 6. standard models
# ---------------------------------------------------------------------------


def test_every_emitted_kind_maps_to_a_standard_model():
    import re
    from pathlib import Path

    from infra.connectors.base import Item
    from infra.connectors.standard import KIND_MAP, UNMAPPED_KINDS, to_standard

    src = Path(__file__).resolve().parents[1] / "infra" / "connectors" / "sources"
    kinds = set()
    for f in src.glob("*.py"):
        kinds |= set(re.findall(r'kind="([a-z_0-9]+)"', f.read_text()))
    missing = kinds - set(KIND_MAP) - UNMAPPED_KINDS
    assert not missing, missing
    assert KIND_MAP["model"] == KIND_MAP["dataset"] == "HubArtifact"
    name, std = to_standard("huggingface", Item(kind="model", external_id="m", title="org/m", meta={"author": "org",
                                                                                                    "likes": 3}))
    assert name == "HubArtifact" and std["repo_id"] == "org/m" and std["likes"] == 3
    name, std = to_standard("github", Item(kind="profile_change", external_id="p", meta={
        "login": "jane", "changed_fields": ["company"], "changes": {"company": {"before": "A", "after": "B"}}}))
    assert std["subject"] == "jane" and std["changed_fields"] == ["company"]
    name, std = to_standard("edgar", Item(kind="holding_13f", external_id="h", meta={
        "filer_cik": "1", "accession": "a", "filed_at": "2026-11-01", "period": "2026-09-30", "cusip": "C",
        "issuer": "NVDA", "value": "1000", "shares": "10"}))
    assert std["value_usd"] == 1000.0 and std["cusip"] == "C"
    name, std = to_standard("edgar", Item(kind="fundamental", external_id="f", meta={
        "cik": "1", "concept": "Revenues", "end": "2026-09-30", "val": 5, "accn": "x", "filed": "2026-10-30"}))
    assert std["period_end"] == "2026-09-30" and std["value"] == 5.0
    name, std = to_standard("edgar", Item(kind="filing_item", external_id="acc#2.02", text="Results",
                                          meta={"accession": "acc", "item": "2.02"}))
    assert std["item"] == "2.02"
    for kind in ("funding_round", "site_section", "repo_stats", "contributor_stats", "scholar_author", "org_change"):
        assert to_standard("x", Item(kind=kind, external_id="e", title="T", meta={
            "org": "o", "domain": "d", "prefix": "/p", "date": "2026-11-01", "full_name": "a/b", "repo": "a/b"}))[1]


# ---------------------------------------------------------------------------
# 7. blobs: S3 (SigV4 over httpx) and every raw payload offloaded by content hash
# ---------------------------------------------------------------------------


def test_s3_blob_backend_and_config_error(monkeypatch):
    from infra.s3 import S3Client, sign
    from services.files import blobs

    store: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=ak/")
        assert "x-amz-content-sha256" in request.headers
        path = request.url.path
        if request.method == "PUT":
            store[path] = request.content
            return httpx.Response(200)
        if path in store:
            return httpx.Response(200, content=store[path] if request.method == "GET" else b"")
        return httpx.Response(404)

    monkeypatch.setenv("BLOB_BACKEND", "s3")
    monkeypatch.delenv("S3_ENDPOINT", raising=False)
    monkeypatch.setattr(blobs, "_S3_CLIENT", None)
    with pytest.raises(blobs.BlobConfigError):
        blobs.put_bytes(b"x")
    monkeypatch.setenv("S3_ENDPOINT", "http://minio:9000")
    monkeypatch.setattr(blobs, "_S3_CLIENT", S3Client("http://minio:9000", "ak", "sk", bucket="raw",
                                                       transport=httpx.MockTransport(handler)))
    key = blobs.put_bytes(b'{"a": 1}', ext="json")
    assert f"/raw/{key}" in store and blobs.get_bytes(key) == b'{"a": 1}' and blobs.exists(key)
    assert blobs.put_bytes(b'{"a": 1}', ext="json") == key and len(store) == 1
    # SigV4 is deterministic for a fixed time
    at = datetime(2026, 11, 14, tzinfo=timezone.utc)
    h1 = sign("GET", "http://minio:9000/raw/k", access_key="ak", secret_key="sk", region="us-east-1", at=at)
    h2 = sign("GET", "http://minio:9000/raw/k", access_key="ak", secret_key="sk", region="us-east-1", at=at)
    assert h1 == h2 and "SignedHeaders=host;x-amz-content-sha256;x-amz-date" in h1["authorization"]


async def test_every_raw_item_has_a_blob_and_replay_hydrates(db):
    from db.platform_models import RawItem
    from infra.connectors import runtime
    from services.files.blobs import get_bytes

    big = "word " * 8000
    slim, key = runtime.offload_large_fields({"title": "t", "html": big})
    assert key and "html" not in slim and slim["_blob"]["fields"] == ["html"]
    assert runtime.hydrate_payload(slim)["html"] == big

    runtime.HTTP_TRANSPORT_OVERRIDE = httpx.MockTransport(lambda r: httpx.Response(200, content=FEED))
    try:
        cid = _conn(db, "rss", {"feeds": ["https://ex.com/feed"]}, name="blobfeed")
        await runtime.sync_connection(cid)
    finally:
        runtime.HTTP_TRANSPORT_OVERRIDE = None
    db.expire_all()
    rows = db.query(RawItem).filter(RawItem.connection_id == cid).all()
    assert rows and all(r.blob_key for r in rows)
    assert json.loads(get_bytes(rows[0].blob_key)) == rows[0].payload


# ---------------------------------------------------------------------------
# 8. Form D normaliser and fundamentals sync
# ---------------------------------------------------------------------------

FORM_D_XML = """<?xml version="1.0"?>
<edgarSubmission xmlns="http://www.sec.gov/edgar/formd">
  <primaryIssuer><cik>0001999999</cik><entityName>Stealth Labs Inc</entityName>
    <jurisdictionOfInc>DELAWARE</jurisdictionOfInc></primaryIssuer>
  <relatedPersonsList>
    <relatedPersonInfo><relatedPersonName><firstName>Jane</firstName><lastName>Alumna</lastName></relatedPersonName>
      <relatedPersonRelationshipList><relationship>Executive Officer</relationship></relatedPersonRelationshipList>
    </relatedPersonInfo>
    <relatedPersonInfo><relatedPersonName><firstName>Bob</firstName><lastName>Outsider</lastName></relatedPersonName>
    </relatedPersonInfo>
  </relatedPersonsList>
  <offeringData><industryGroup><industryGroupType>Other Technology</industryGroupType></industryGroup>
    <offeringSalesAmounts><totalOfferingAmount>50000000</totalOfferingAmount><totalAmountSold>30000000</totalAmountSold>
    </offeringSalesAmounts></offeringData>
</edgarSubmission>"""


async def test_form_d_normaliser_features_and_stealth_candidate(db):
    from db.data_models import Feature
    from db.kg_models import Candidate
    from db.platform_models import SourceItem
    from services.ingest.form_d import ingest_form_d, parse_form_d_xml
    from services.kg import register

    parsed = parse_form_d_xml(FORM_D_XML)
    assert parsed["issuer"] == "Stealth Labs Inc" and parsed["amount_sold"] == 30_000_000
    assert [p["name"] for p in parsed["related_persons"]] == ["Jane Alumna", "Bob Outsider"]

    register.upsert_node(db, id="lab:x", kind="lab", name="X Lab", status="core")
    register.upsert_node(db, id="person:jane", kind="person", name="Jane Alumna", status="watch")
    register.record_affiliation(db, person="person:jane", org="lab:x", role="researcher")
    cid = _conn(db, "edgar", {}, name="edgar")
    db.add(SourceItem(item_id="it-d", connection_id=cid, connector_type="edgar", stream="filings", external_id="acc-1",
                      kind="filing", content_hash="h", meta={"form": "D", "cik": 1999999, "accession": "0001-26-000001",
                                                             "company": "Stealth Labs Inc", "filing_date": "2026-11-10"},
                      fetched_at=datetime.now(timezone.utc), first_seen_at=datetime.now(timezone.utc), version=1))
    db.commit()
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, text=FORM_D_XML)

    stats = await ingest_form_d(transport=httpx.MockTransport(handler))
    assert stats["parsed"] == 1 and stats["candidates"] == 1
    assert seen == ["https://www.sec.gov/Archives/edgar/data/1999999/000126000001/primary_doc.xml"]
    db.expire_all()
    f = db.query(Feature).filter(Feature.name == "form_d.amount_sold").one()
    assert f.value == 30_000_000 and f.entity == "cik:1999999"
    c = db.query(Candidate).filter(Candidate.kind == "stealth").one()
    assert c.name == "Stealth Labs Inc" and c.sources == ["form_d"]
    assert (await ingest_form_d(transport=httpx.MockTransport(handler)))["skipped"] == 1  # idempotent


async def test_fundamentals_sync_for_registered_issuers(db):
    from db.data_models import Fundamental
    from services.ingest.fundamentals_sync import sync_fundamentals
    from services.kg import register

    register.upsert_node(db, id="iss:orcl", kind="issuer", name="Oracle", attrs={"cik": "0001341439",
                                                                                  "tickers": ["ORCL"]})
    register.upsert_node(db, id="iss:none", kind="issuer", name="No CIK")
    db.commit()
    calls = []

    def fake_fetch(cik):
        calls.append(cik)
        return [{"concept": "Revenues", "end": "2026-08-31", "val": 100, "unit": "USD", "form": "10-Q",
                 "accn": "a1", "filed": "2026-09-10"},
                {"concept": "Revenues", "end": "2026-08-31", "val": 101, "unit": "USD", "form": "10-Q/A",
                 "accn": "a2", "filed": "2026-10-01"}]

    stats = await sync_fundamentals(fetch=fake_fetch)
    assert calls == ["1341439"] and stats["new"] == 2
    db.expire_all()
    rows = db.query(Fundamental).order_by(Fundamental.filed_at).all()
    assert rows[1].restated == "a1" and rows[0].ticker == "ORCL"


# ---------------------------------------------------------------------------
# 9 + 11. reconciler → WebSub rows + stream filters; subscribe/renew; Jetstream worker
# ---------------------------------------------------------------------------


async def test_reconciler_derives_websub_and_stream_filters_and_jobs_subscribe(db):
    from db.data_models import PushDelivery, WebSubSubscription
    from db.platform_models import ConnectionStream
    from infra import push
    from services.kg import register
    from services.kg.reconcile import reconcile

    register.upsert_node(db, id="lab:y", kind="lab", name="Y Lab", status="core")
    register.add_channel(db, node="lab:y", type="youtube", connector_type="youtube",
                         config={"channel_ids": ["UC" + "a" * 22]})
    register.add_channel(db, node="lab:y", type="blog", connector_type="rss",
                         config={"feeds": ["https://y.example/feed"], "websub_hub": "https://hub.example/"})
    register.add_channel(db, node="lab:y", type="bluesky", connector_type="bluesky",
                         config={"handles": ["y.bsky.social"]})
    register.link_identity(db, node="lab:y", platform="bluesky", handle="y.bsky.social", numeric_id="did:plc:yyy")
    stats = reconcile(db)
    db.commit()
    assert stats["websub_subscribe"] == 2 and stats["stream_filters"] >= 1
    subs = {s.topic: s for s in db.query(WebSubSubscription)}
    assert "https://y.example/feed" in subs and subs["https://y.example/feed"].hub == "https://hub.example/"
    bsky = db.query(ConnectionStream).filter(ConnectionStream.stream == "posts").one()
    assert bsky.metadata_["wanted_dids"] == ["did:plc:yyy"]

    posted = []

    def hub(request):
        posted.append(dict(x.split("=", 1) for x in request.content.decode().split("&")))
        return httpx.Response(202)

    out = await push.sync_websub(transport=httpx.MockTransport(hub))
    assert out["subscribed"] == 2 and {p["hub.mode"] for p in posted} == {"subscribe"}
    # lease renewal: an active sub expiring soon is renewed
    db.expire_all()
    for s in db.query(WebSubSubscription):
        s.status, s.lease_expires_at = "active", datetime.now(timezone.utc) + timedelta(hours=3)
    db.commit()
    posted.clear()
    out = await push.sync_websub(transport=httpx.MockTransport(hub))
    assert out["renewed"] == 2 and len(posted) == 2

    # retiring the lab unsubscribes
    register.set_status(db, "lab:y", "retired", actor="test")
    stats = reconcile(db)
    db.commit()
    assert stats["websub_unsubscribe"] == 2

    # Jetstream worker over a fake stream: dedupe on did+rev, one sync per fresh event
    enq = []

    async def fake_enqueue(cid):
        enq.append(cid)

    register.set_status(db, "lab:y", "core", actor="test")
    reconcile(db)
    db.commit()

    async def fake_stream(dids, cursor):
        assert dids == {"did:plc:yyy"}
        for e in ({"did": "did:plc:yyy", "time_us": 1, "kind": "commit", "commit": {"rev": "r1", "collection":
                                                                                       "app.bsky.feed.post"}},
                  {"did": "did:plc:yyy", "time_us": 2, "kind": "commit", "commit": {"rev": "r1"}},
                  {"did": "did:plc:other", "time_us": 3, "kind": "commit", "commit": {"rev": "r9"}}):
            yield e

    res = await push.jetstream_worker(stream_factory=fake_stream, enqueue=fake_enqueue)
    assert res["events"] == 3 and res["enqueued"] == 1 and len(enq) == 1
    db.expire_all()
    assert db.query(PushDelivery).filter(PushDelivery.channel == "jetstream").count() == 1


# ---------------------------------------------------------------------------
# 10. outbox topics
# ---------------------------------------------------------------------------


def test_outbox_handlers_and_subscribers(db):
    from db.base import SessionLocal
    from db.kg_models import Candidate, Channel, Claim, ContributorScore
    from db.platform_models import Notification, RepairRequest
    from infra import outbox
    from services.kg import register

    register.upsert_node(db, id="lab:z", kind="lab", name="Z Lab", status="core")
    register.upsert_node(db, id="person:ann", kind="person", name="Ann Known", status="watch")
    ch = register.add_channel(db, node="lab:z", type="blog", connector_type="rss", config={"feeds": ["https://z/f"]})
    card = "# Model card\n\n## Contributors\nAnn Known, Bert Newcomer, Carla Fresh*\n\n## Evaluation\nnumbers"
    outbox.emit(db, "new_card_pdf", {"lab_id": "lab:z", "card": "https://z/card.pdf", "text": card})
    outbox.emit(db, "channel_broken", {"channel_id": ch.id, "reason": "HTTP 404 for 3 runs"})
    outbox.emit(db, "identity_changed", {"node_id": "person:ann", "platform": "github", "changes": {
        "bio": {"before": "Researcher at Z", "after": "Building something new. Stealth."}}})
    got = []
    outbox.subscribe("insight_published", lambda s, p: got.append(p["insight_id"]))
    outbox.emit(db, "insight_published", {"insight_id": "ins-1"})
    outbox.emit(db, "task_done", {"task_id": "t1", "user_id": "u1", "status": "done", "title": "deep dive"})
    db.commit()
    try:
        stats = outbox.process(SessionLocal)
    finally:
        outbox.SUBSCRIBERS.pop("insight_published", None)
    assert stats["done"] == 5 and stats["failed"] == 0, stats
    db.expire_all()
    names = {c.name for c in db.query(Candidate).filter(Candidate.sources.contains(["card_contributors"]))}
    assert names == {"Bert Newcomer", "Carla Fresh"}
    assert db.query(ContributorScore).filter(ContributorScore.person_id == "person:ann").one().card_contributor
    assert db.get(Channel, ch.id).status == "broken"
    assert db.query(RepairRequest).filter(RepairRequest.ref == ch.id).count() == 1
    assert db.query(Notification).count() == 1  # only the workspace broadcast in this system context
    from infra.workspace import workspace_scope
    with workspace_scope("frontier", "u1"), SessionLocal() as owner_db:
        assert owner_db.query(Notification).count() == 2  # owner also sees the private task notification
    assert db.query(Claim).filter(Claim.prop == "talent_signal").count() == 1
    assert got == ["ins-1"]


# ---------------------------------------------------------------------------
# 12. entity resolution in production
# ---------------------------------------------------------------------------


def test_resolution_job_queue_split_and_id_recheck(db):
    from db.kg_models import Identity, Node, ResolutionJudgement, ResolutionQueueItem
    from services.kg import register, resolve

    register.upsert_node(db, id="p:1", kind="person", name="Wei Wang", status="watch")
    register.upsert_node(db, id="p:2", kind="person", name="Wei Wang", status="watch")
    register.upsert_node(db, id="p:3", kind="person", name="Ilya Example", status="core")
    register.upsert_node(db, id="p:4", kind="person", name="Ilya Example", status="watch")
    register.link_identity(db, node="p:3", platform="s2", handle="111")
    register.link_identity(db, node="p:4", platform="orcid", handle="0000-1")
    register.link_identity(db, node="p:3", platform="orcid", handle="0000-9")
    db.commit()
    # p:4's orcid differs, but a shared s2 id is added → strong anchor merge
    db.add(Identity(id="idn_x", node_id="p:4", platform="s2", handle="111", anchor="s2"))
    db.flush()
    out = resolve.run_resolution(db)
    assert out["merged"] == 1 and db.get(Node, "p:4").redirect_to == "p:3"
    q = db.query(ResolutionQueueItem).one()  # the ambiguous Wei Wang pair waits for the agent
    assert {q.a, q.b} == {"p:1", "p:2"} and q.reason == "ambiguous_surname"
    assert resolve.run_resolution(db)["newly_queued"] == 0  # queued once

    res = resolve.decide_queued(db, q.id, "not_same", by="agent:register")
    assert res["merged"] == 0 and db.get(ResolutionQueueItem, q.id).status == "judged"

    split = resolve.split(db, "p:4", actor="user:ops", reason="different people")
    assert split["winner"] == "p:3" and db.get(Node, "p:4").redirect_to is None
    assert register.current_status(db, "p:4") == "watch"
    j = db.query(ResolutionJudgement).filter_by(a="p:3", b="p:4").one()
    assert j.verdict == "not_same"
    assert resolve.run_resolution(db)["merged"] == 0  # not_same blocks a re-merge

    def fetch(platform, ext):
        return {"id": "222"} if (platform, ext) == ("s2", "111") else None

    stats = resolve.recheck_external_ids(db, fetch=fetch)
    assert stats["remapped"] >= 1
    assert db.query(Identity).filter(Identity.platform == "s2", Identity.handle == "222",
                                     Identity.superseded_at.is_(None)).count() >= 1


# ---------------------------------------------------------------------------
# 13. discovery sources (HTTP mocked)
# ---------------------------------------------------------------------------


async def test_discovery_jobs_fetch_and_create_candidates(db):
    from db.kg_models import Candidate
    from services.ingest.discovery_jobs import run_discovery
    from services.kg import register

    register.upsert_node(db, id="lab:anthropic", kind="lab", name="Anthropic", status="core")
    db.commit()
    csv_body = "Model,Organization,Publication date\nM1,NewLab,2026-10-01\nM2,Anthropic,2026-09-01\n"

    def handler(request):
        u = str(request.url)
        if "epoch.ai" in u:
            return httpx.Response(200, text=csv_body)
        if "huggingface.co" in u:
            return httpx.Response(200, json=[{"id": "freshorg/model-x", "likes": 900}])
        if "openrouter.ai" in u:
            return httpx.Response(200, json={"data": [{"id": "anthropic/claude"}, {"id": "upstart/m1"}]})
        return httpx.Response(404)

    out = await run_discovery(("epoch", "hf_trending", "openrouter", "coauthors", "card_contributors"),
                              transport=httpx.MockTransport(handler))
    assert out["epoch"] == 1 and out["hf_trending"] == 1 and out["openrouter"] == 1, out
    names = {c.name for c in db.query(Candidate)}
    assert {"NewLab", "freshorg", "upstart"} <= names and "Anthropic" not in names and "anthropic" not in names


# ---------------------------------------------------------------------------
# 14. ML port (data + features; numpy/pandas only)
# ---------------------------------------------------------------------------


def test_ml_port_features_are_leak_free():
    from services.ml.data import synthetic_panel
    from services.ml.features import build_dataset, walk_forward_splits

    panel = synthetic_panel(["A", "B", "C"], days=400, seed=3)
    ds = build_dataset(panel, feature_set="momentum", horizon=5)
    assert len(ds.X) == len(ds.y) > 200
    splits = walk_forward_splits(ds.dates, n_folds=3, min_train_days=150, gap=5)
    for train, test in splits:
        assert train.max() < test.min() and (test.min() - train.max()).days >= 5


# ---------------------------------------------------------------------------
# 15. page-diff ignore / trigger / trivial; token auth and require(role)
# ---------------------------------------------------------------------------


def _pd():
    from infra.connectors.sources.page_diff import PageDiffConnector
    from infra.connectors.testing import make_connector

    return make_connector(PageDiffConnector, {"urls": ["https://lab.example/team"]})


def test_page_diff_ignore_trigger_and_trivial_rules():
    from infra.connectors.sources.page_diff import is_trivial

    conn = _pd()
    page = {"url": "https://lab.example/team", "label": "team", "ignore": [r"^Last updated"], "trigger": []}
    base = "Team\nAlice Lead\nBob Researcher\nLast updated 3 hours ago"
    _, prev = conn._diff_text("changes", page, base, None)  # silent baseline
    # an ignored line changing → no record at all (checksum after ignore is unchanged)
    recs, prev2 = conn._diff_text("changes", page, base.replace("3 hours", "5 hours"), prev)
    assert recs == [] and prev2["hash"] == prev["hash"]
    # trigger: a change that does not match the trigger pattern is dropped
    tpage = {**page, "trigger": [r"\bchief\b|\bhead of\b"]}
    recs, prev3 = conn._diff_text("changes", tpage, base + "\nCarol Engineer", prev)
    assert recs == []
    recs, _ = conn._diff_text("changes", tpage, base + "\nDana Head of Research", prev3)
    assert len(recs) == 1 and "Dana Head of Research" in recs[0].payload["never_seen"]
    # trivial: only numbers/timestamps changed → flagged `~`
    assert is_trivial(["12,345"], ["12,300"]) and not is_trivial(["New team: Robotics"], [])
    page_nt = {"url": "https://lab.example/team", "label": "team", "ignore": [], "trigger": []}
    _, p0 = conn._diff_text("changes", page_nt, "Team\nAlice\n12:00 UTC", None)
    recs, _ = conn._diff_text("changes", page_nt, "Team\nAlice\n12:30 UTC", p0)
    assert len(recs) == 1 and recs[0].payload["trivial"] is True


def test_token_auth_and_require_role(db):
    from fastapi import HTTPException

    from services import auth

    auth.create_user(db, user_id="u-an", email="an@x", role="analyst")
    auth.create_user(db, user_id="u-v", email="v@x", role="viewer")
    t_an = auth.issue_token(db, "u-an")
    t_v = auth.issue_token(db, "u-v")
    db.commit()
    p = auth.current_principal(authorization=f"Bearer {t_an}", x_token=None)
    assert p.user_id == "u-an" and p.role == "analyst"
    assert auth.current_principal(authorization=None, x_token=t_v).role == "viewer"
    with pytest.raises(HTTPException) as e:
        auth.current_principal(authorization=None, x_token=None)
    assert e.value.status_code == 401
    with pytest.raises(HTTPException):
        auth.current_principal(authorization="Bearer nope", x_token=None)
    dep = auth.require("analyst")
    assert dep(p) is p
    with pytest.raises(HTTPException) as e:
        dep(auth.current_principal(authorization=f"Bearer {t_v}", x_token=None))
    assert e.value.status_code == 403
    assert auth.require("viewer")(p) is p
    auth.revoke(db, t_an)
    db.commit()
    with pytest.raises(HTTPException):
        auth.current_principal(authorization=f"Bearer {t_an}", x_token=None)


# ---------------------------------------------------------------------------
# Register revert (one-click undo of a changelog row)
# ---------------------------------------------------------------------------


def test_revert_change_bitemporal_with_lock_and_dependency_refusal(db):
    from db.kg_models import Affiliation, Claim, Node, RegisterChangelog
    from services.kg import register

    register.upsert_node(db, id="lab:r", kind="lab", name="R Lab", status="core")
    register.upsert_node(db, id="p:r", kind="person", name="Rita Revert", status="watch")
    register.set_status(db, "p:r", "core", actor="agent:register")
    s_status = db.query(RegisterChangelog).filter_by(action="set_status").order_by(RegisterChangelog.seq.desc()
                                                                                    ).first().seq
    out = register.revert_change(db, s_status, actor="user:ops", reason="not key")
    assert register.current_status(db, "p:r") == "watch"
    assert out["locked"] and db.query(Claim).filter_by(entity_id="p:r", prop="status", locked=True).one().value == "watch"
    rows = db.query(RegisterChangelog).order_by(RegisterChangelog.seq).all()
    assert rows[-1].action in ("revert", "lock_claim")
    assert db.query(RegisterChangelog).filter_by(seq=s_status).one().outcome == "reverted"
    with pytest.raises(register.RegisterError):
        register.revert_change(db, s_status, actor="user:ops", reason="twice")

    # affiliation: the replaced row is restored as a new row (bitemporal, nothing deleted)
    register.record_affiliation(db, person="p:r", org="lab:r", role="researcher")
    register.record_affiliation(db, person="p:r", org="lab:r", role="lead")
    s_aff = db.query(RegisterChangelog).filter_by(action="record_affiliation").order_by(
        RegisterChangelog.seq.desc()).first().seq
    register.revert_change(db, s_aff, actor="user:ops", reason="wrong role")
    open_rows = db.query(Affiliation).filter(Affiliation.person_id == "p:r", Affiliation.superseded_at.is_(None)).all()
    assert [a.role for a in open_rows] == ["researcher"]
    assert db.query(Affiliation).filter(Affiliation.person_id == "p:r").count() == 3

    # a change with a later dependent change is refused
    register.upsert_node(db, id="p:dup", kind="person", name="Rita R.", status="watch")
    register.merge(db, "p:dup", "p:r", actor="agent:register")
    s_merge = db.query(RegisterChangelog).filter_by(action="merge").one().seq
    register.set_status(db, "p:dup", "watch", actor="agent:register")
    with pytest.raises(register.RegisterError, match="dependent"):
        register.revert_change(db, s_merge, actor="user:ops", reason="x")
    later = db.query(RegisterChangelog).filter_by(action="set_status").order_by(RegisterChangelog.seq.desc()
                                                                                 ).first().seq
    register.revert_change(db, later, actor="user:ops", reason="undo status first")
    res = register.revert_change(db, s_merge, actor="user:ops", reason="different people")
    assert db.get(Node, "p:dup").redirect_to is None and res["action"] == "merge"
