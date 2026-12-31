"""Usage accounting, authorization, and privacy through the real API and database."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from db.base import SessionLocal
from db.llm_models import Budget, LLMCall, SpendReservation
from db.platform_models import Notification
from db.session_models import WorkspaceMember
from db.types import now
from infra.workspace import workspace_scope
from services.llm import prices, usage
from services.llm.types import Usage
from tests import test_workspace_storage as storage
from tests.test_workspace_storage import h

world = storage.world


def call(identifier, **values):
    return LLMCall(id=identifier, role="writer", model="fake/test", prompt_ref="writer@1", outcome="ok", **values)


def url(wid, suffix=""):
    return f"/api/workspaces/{wid}/admin/usage{suffix}"


def test_reasoning_is_output_subset_and_unknown_usage_is_not_a_free_call():
    u = Usage(input_tokens=1000, output_tokens=500, cached_tokens=200, reasoning_tokens=300)
    assert prices.cost("fake/test", u)[0] == pytest.approx((800 + 200 * .1 + 500 * 2) / 1e6)
    assert prices.cost("fake/test", Usage(observed=False)) == (0, "unknown")
    assert prices.cost("fake/test", Usage(observed=False, cost_usd=.4)) == (.4, "provider")


def test_workspace_totals_and_private_attribution(world):
    client, a, b = world
    for wid, actor, identifier, cost in ((a, "alice", "alice-secret", 2), (a, "bob", "bob-secret", 3), (b, "alice", "other-fund", 90)):
        with workspace_scope(wid, actor), SessionLocal() as db:
            db.add(call(identifier, workflow=identifier, cost_usd=cost, input_tokens=100, output_tokens=20,
                        cached_tokens=10, reasoning_tokens=5, activity_mode="live", usage_observed=True))
            db.commit()
    result = client.get(url(a), headers=h())
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["totals"]["cost_usd"] == data["ledger"]["recorded_cost_usd"] == 5
    assert data["totals"]["tokens"] == 240 and data["private_calls"] == 1
    assert data["visible_totals"]["cost_usd"] == 2
    assert "bob-secret" not in result.text and "other-fund" not in result.text
    assert data["groups"]["workflow"][0]["key"] == "alice-secret"
    assert data["groups"]["provider"][0]["key"] == "fake"
    calls = client.get(url(a, "/calls"), headers=h()).json()
    assert [r["id"] for r in calls["items"]] == ["alice-secret"]
    assert "error" not in calls["items"][0] and "settings" not in calls["items"][0]


def test_ledger_counts_reservations_once_and_retains_uncertainty(world):
    client, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        for status, estimate, actual in (("settled", 8, 2), ("reserved", 3, None), ("uncertain", 4, None), ("released", 9, None)):
            db.add(SpendReservation(id=status, status=status, estimate_usd=estimate, cost_usd=actual,
                category="llm", eur_minor=100, fx_usd_eur=1, ref={}))
        db.add(SpendReservation(id="source", status="settled", estimate_usd=50, cost_usd=50,
            category="source", eur_minor=5000, fx_usd_eur=1, ref={}))
        db.add(call("linked", spend_id="settled", cost_usd=2))
        db.add(call("legacy", cost_usd=1))
        db.commit()
    data = client.get(url(a), headers=h()).json()
    assert data["ledger"] == {"recorded_cost_usd": 3, "settled_usd": 2, "legacy_usd": 1,
                              "reserved_usd": 3, "uncertain_usd": 4, "committed_usd": 10}
    assert data["totals"]["legacy_calls"] == 2


def test_date_mode_filters_comparison_and_pagination(world):
    client, a, _ = world
    at = datetime(2026, 11, 15, 12, tzinfo=timezone.utc)
    with workspace_scope(a, "alice"), SessionLocal() as db:
        for i in range(28):
            db.add(call(f"live-{i:02}", activity_mode="live", usage_observed=True, cost_usd=1, ts=at))
        db.add(call("demo", activity_mode="demo", cost_usd=40, ts=at))
        db.add(call("old", activity_mode="live", cost_usd=10, ts=at-timedelta(days=7)))
        db.commit()
    query = "?start=2026-11-10T00:00:00Z&end=2026-11-16T00:00:00Z&mode=live"
    result = client.get(url(a, query), headers=h())
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["totals"]["calls"] == data["totals"]["cost_usd"] == 28
    assert data["previous"]["cost_usd"] == 10 and len(data["daily"]) == 6
    page = client.get(url(a, "/calls"+query+"&offset=25"), headers=h()).json()
    assert page["total"] == 28 and len(page["items"]) == 3
    assert client.get(url(a, "/calls"+query+"&dimension=outcome&key=error"), headers=h()).json()["total"] == 0
    assert client.get(url(a, "?start=2026-11-10&end=2026-11-09"), headers=h()).status_code == 422
    assert client.get(url(a, "/calls?dimension=owner_id"), headers=h()).status_code == 422


def test_nonadmin_console_access_does_not_grant_usage_access(world):
    client, a, _ = world
    with workspace_scope(a, "alice"), SessionLocal() as db:
        member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.user_id == "bob", WorkspaceMember.workspace_id == a))
        member.role = "operator"
        db.commit()
    for path in ("", "/calls", "/settings"):
        assert client.get(url(a, path), headers=h("bob")).status_code == 403
    assert client.put(url(a, "/budgets"), headers=h("bob"), json={"cap_usd": 1}).status_code == 403


def test_settings_hard_limits_and_replay_guard(world):
    client, a, b = world
    response = client.put(url(a, "/settings"), headers=h(), json={"alerts_enabled": False, "alert_percent": 70})
    assert response.status_code == 200, response.text
    assert client.get(url(a, "/settings"), headers=h("bob")).json()["alert_percent"] == 70
    assert client.get(url(b, "/settings"), headers=h()).json()["alert_percent"] == 80
    assert client.put(url(a, "/settings"), headers=h(), json={"alerts_enabled": True, "alert_percent": 101}).status_code == 422
    assert client.put(url(a, "/settings?as_of=2026-01-01"), headers=h(), json={"alerts_enabled": True, "alert_percent": 80}).status_code == 409
    with workspace_scope(a), SessionLocal() as db:
        db.add(Budget(id="hard", scope="global", scope_key="*", period="month", cap_usd=10, action="skip_llm", hard=True))
        db.commit()
    assert client.put(url(a, "/budgets"), headers=h(), json={"cap_usd": 11}).status_code == 422
    assert client.put(url(a, "/budgets"), headers=h(), json={"cap_usd": 9, "action": "hold"}).status_code == 422
    lowered = client.put(url(a, "/budgets"), headers=h(), json={"cap_usd": 9})
    assert lowered.status_code == 200, lowered.text
    assert lowered.json()["budgets"][0]["cap_usd"] == 9
    assert client.get(url(a), headers=h()).json()["budget_remaining"]["remaining_usd"] == 9
    assert client.put(url(a, "/budgets"), headers=h(), json={"cap_usd": -1}).status_code == 422


def test_alerts_account_for_other_owners_and_dedupe(world):
    _, a, b = world
    for actor, value in (("alice", 3), ("bob", 6)):
        with workspace_scope(a, actor), SessionLocal() as db:
            db.add(call(actor, cost_usd=value))
            db.commit()
    with workspace_scope(a), SessionLocal() as db:
        db.add(Budget(id="monthly", scope="global", scope_key="*", period="month", cap_usd=10, action="skip_llm"))
        db.commit()
        assert usage.send_budget_alerts(db, now()) == 1
        db.commit()
        assert usage.send_budget_alerts(db, now()) == 0
        db.commit()
        notice = db.scalar(select(Notification))
        assert notice.audience == "admins" and "$9.00" in notice.body
        assert "alice" not in notice.body and "bob" not in notice.body
    with workspace_scope(b), SessionLocal() as db:
        assert usage.send_budget_alerts(db, now()) == 0
        assert list(db.scalars(select(Notification))) == []


def test_window_requires_valid_bounded_dates():
    at = datetime(2026, 11, 16, 12, tzinfo=timezone.utc)
    start, end = usage.window(1, as_of=at)
    assert start == at.replace(hour=0) and end == at
    with pytest.raises(ValueError):
        usage.window(start=at-timedelta(days=367), as_of=at)


def test_research_unit_cost_uses_all_attempts_of_completed_visible_runs(world):
    from db.workflow_models import WorkflowRun
    client, a, _ = world
    at = now()
    with workspace_scope(a, "alice"), SessionLocal() as db:
        db.add(WorkflowRun(id="research", preset="research/monitor", fingerprint="usage-test", status="succeeded", ended_at=at,
            started_at=at-timedelta(days=9), clock={"mode": "live"}, params={}))
        db.add(call("early", run_id="research", cost_usd=4, ts=at-timedelta(days=9)))
        db.add(call("late", run_id="research", cost_usd=2, ts=at))
        db.commit()
    result = client.get(url(a), headers=h())
    assert result.status_code == 200, result.text
    assert result.json()["research"] == {"completed_runs": 1, "cost_usd": 6, "cost_per_completed_run": 6}
    assert result.json()["totals"]["cost_usd"] == 2


async def test_new_calls_freeze_rates_and_missing_usage_keeps_liability(db, fake_llm):
    from services.llm import gateway
    from services.llm.providers import ProviderResponse
    from tests.helpers import seed_profiles
    from tests.test_planes_1_3_gaps import Out, P
    seed_profiles(db)
    fake_llm.script = lambda req: {"label": "x", "score": .2}
    first = await gateway.call("triage", P, {"text": "observed"}, schema=Out)
    row = db.get(LLMCall, first.call_id)
    assert row.activity_mode == "demo" and row.usage_observed is True
    assert row.price_snapshot["version"] == "inclusive-output-v1"
    cached = await gateway.call("triage", P, {"text": "observed"}, schema=Out)
    cached_row = db.get(LLMCall, cached.call_id)
    assert cached_row.cache_hit and cached_row.cost_usd == 0 and cached_row.usage_observed is False
    fake_llm.script = lambda req: ProviderResponse(content='{"label":"x","score":0.2}', usage=Usage(observed=False))
    missing = await gateway.call("triage", P, {"text": "missing"}, schema=Out)
    row = db.get(LLMCall, missing.call_id)
    assert row.cost_source == "unknown" and row.usage_observed is False
    reservation = db.get(SpendReservation, row.spend_id)
    assert reservation.status == "uncertain" and reservation.estimate_usd > 0


def test_usage_migration_preserves_historical_rows(db):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    db.add(call("historical", cost_usd=7))
    db.commit()
    # Load the repository revision without shadowing the installed Alembic package.
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("usage_revision", Path(__file__).parents[1] / "alembic/versions/0038_usage_cost.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with Operations.context(MigrationContext.configure(db.connection())):
        migration.downgrade()
        migration.upgrade()
    db.commit()
    db.expire_all()
    row = db.get(LLMCall, "historical")
    assert row.cost_usd == 7 and row.activity_mode is None and row.usage_observed is None and row.price_snapshot is None


def test_usage_permissions_remain_admin_only_and_respect_readonly_and_scopes():
    from services.auth import Principal
    from services.auth.permissions import permissions
    assert "console:view_usage" in permissions(Principal("admin", "admin", read_only=True))
    assert "console:manage_usage" not in permissions(Principal("admin", "admin", read_only=True))
    assert "console:view_usage" not in permissions(Principal("operator", "operator", scopes=("console:view_usage",)))
    assert "console:view_usage" not in permissions(Principal("admin", "admin", scopes=("console:access",)))


async def test_batch_tracking_uses_dispatch_mode_and_logs_cache_reuse(db, monkeypatch):
    import json

    import httpx

    from services.llm import batches
    from services.workflow.clock import CURRENT_CLOCK, Clock
    from tests.helpers import seed_profiles
    from tests.test_planes_1_3_gaps import Out, P
    seed_profiles(db, {"triage": {"model": "anthropic/claude-haiku-5-5", "max_output_tokens": 400}})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODE", "live")
    monkeypatch.setenv("USD_TO_EUR", "1")
    submitted = {}
    def handler(request):
        if request.method == "POST":
            submitted.update(json.loads(request.content))
            return httpx.Response(200, json={"id": "usage_batch"})
        if str(request.url).endswith("/results"):
            return httpx.Response(200, text="\n".join(json.dumps({"custom_id": q["custom_id"], "result": {
                "type": "succeeded", "message": {"model": "claude-haiku-5-5", "stop_reason": "end_turn",
                "content": [{"type": "text", "text": '{"label":"x","score":0.2}'}],
                "usage": {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 10}}}}) for q in submitted["requests"]))
        return httpx.Response(200, json={"processing_status": "ended"})
    transport = httpx.MockTransport(handler)
    result = await batches.backfill("triage", P, {"a": {"text": "batch"}}, schema=Out, transport=transport, wait=False)
    assert result["submitted"] == 1
    token = CURRENT_CLOCK.set(Clock.replay("2025-01-01"))
    try:
        collected = await batches.collect(result["batch_id"], transport=transport)
    finally:
        CURRENT_CLOCK.reset(token)
    row = db.scalar(select(LLMCall).where(LLMCall.batch_id == result["batch_id"]))
    assert row.activity_mode == "live" and row.usage_observed is True
    assert row.price_snapshot["batch_multiplier"] == .5 and row.input_tokens == 110
    assert collected["a"].cost_usd > 0
    again = await batches.backfill("triage", P, {"a": {"text": "batch"}}, schema=Out, transport=transport, wait=False)
    assert again["cached"] == 1 and again["submitted"] == 0
    assert db.scalar(select(LLMCall).where(LLMCall.cache_hit.is_(True))).cost_usd == 0
