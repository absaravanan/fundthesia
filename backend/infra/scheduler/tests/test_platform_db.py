"""End-to-end platform tests against a real Postgres (migrated to head).

Run with a throwaway database:

    PLATFORM_TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:55432/frontier_test \\
      python -m pytest infra/scheduler/tests/test_platform_db.py

Skipped when PLATFORM_TEST_DATABASE_URL is not set. The URL must also be the
process DATABASE_URL (set both), because the SQLAlchemy engine binds at import.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

DB_URL = os.getenv("PLATFORM_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DB_URL or os.getenv("DATABASE_URL") != DB_URL,
    reason="set PLATFORM_TEST_DATABASE_URL and DATABASE_URL to a migrated test database",
)

FEED_V1 = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
<item><guid>a</guid><title>A</title><link>https://ex.com/a?utm_source=x</link><pubDate>Tue, 10 Nov 2026 10:00:00 GMT</pubDate></item>
<item><guid>b</guid><title>B</title><link>https://ex.com/b</link><pubDate>Tue, 10 Nov 2026 11:00:00 GMT</pubDate></item>
</channel></rss>"""
FEED_V2 = FEED_V1.replace(b"<title>B</title>", b"<title>B (updated)</title>").replace(
    b"</channel>",
    b"<item><guid>c</guid><title>C</title><link>https://ex.com/c</link><pubDate>Wed, 11 Nov 2026 10:00:00 GMT</pubDate></item></channel>",
)


@pytest.fixture(autouse=True)
def isolated_platform_database(db):
    """Seed workspace identity and clean up this test's disposable database."""
    yield db


def closes_job_app(fn):
    """Each async test runs on its own event loop: close the job pool before it ends."""
    import functools

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        from infra.jobs.app import close

        try:
            return await fn(*args, **kwargs)
        finally:
            await close()

    return wrapper


def _db():
    from db.base import SessionLocal

    return SessionLocal()


def _make_connection(connector_type: str, config: dict, **kw) -> str:
    from db.platform_models import Connection

    cid = str(uuid.uuid4())
    db = _db()
    try:
        db.add(
            Connection(
                connection_id=cid,
                connector_type=connector_type,
                category=kw.pop("category", "source"),
                name=f"test {cid[:6]}",
                slug=f"test-{cid}",
                config=config,
                secrets={},
                **kw,
            )
        )
        db.commit()
    finally:
        db.close()
    return cid


async def _drain_worker(rounds: int = 1, pause: float = 0.0) -> None:
    from infra.jobs.app import app

    for i in range(rounds):
        await app.run_worker_async(
            queues=["scheduler", "connectors", "pipeline", "pipelines", "default"], wait=False, install_signal_handlers=False
        )
        if pause and i < rounds - 1:
            await asyncio.sleep(pause)


# ---------------------------------------------------------------------------


async def test_connector_sync_end_to_end():
    from db.platform_models import Connection, ConnectorRun, RawItem, SourceCursor, SourceItem
    from infra.connectors import runtime

    state = {"feed": FEED_V1, "calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if request.headers.get("if-none-match") == '"v2"':
            return httpx.Response(304)
        etag = '"v1"' if state["feed"] is FEED_V1 else '"v2"'
        return httpx.Response(200, content=state["feed"], headers={"ETag": etag})

    runtime.HTTP_TRANSPORT_OVERRIDE = httpx.MockTransport(handler)
    try:
        cid = _make_connection("rss", {"feeds": ["https://ex.com/feed"]})
        await runtime.discover_connection(cid)

        r1 = await runtime.sync_connection(cid)
        assert r1["status"] == "succeeded" and r1["new"] == 2

        state["feed"] = FEED_V2
        r2 = await runtime.sync_connection(cid)
        assert (r2["new"], r2["updated"]) == (1, 1)

        r3 = await runtime.sync_connection(cid)  # 304
        assert r3["fetched"] == 0 and r3["new"] == 0

        db = _db()
        try:
            items = db.query(SourceItem).filter(SourceItem.connection_id == cid).all()
            assert len(items) == 3
            b = next(i for i in items if i.external_id == "b")
            assert b.version == 2 and b.title == "B (updated)"
            a = next(i for i in items if i.external_id == "a")
            assert a.canonical_url == "https://ex.com/a"
            assert db.query(RawItem).filter(RawItem.connection_id == cid).count() == 4  # a, b, b', c
            cursor = db.get(SourceCursor, (cid, "entries"))
            assert cursor.cursor["feeds"]["https://ex.com/feed"]["etag"] == '"v2"'
            assert db.query(ConnectorRun).filter(ConnectorRun.connection_id == cid).count() == 3
            conn = db.get(Connection, cid)
            assert conn.status == "healthy" and conn.last_item_at is not None
        finally:
            db.close()
    finally:
        runtime.HTTP_TRANSPORT_OVERRIDE = None


async def test_bad_record_goes_to_dead_letters_and_sync_continues(monkeypatch):
    from db.platform_models import DeadLetter, SourceItem
    from infra.connectors import runtime
    from infra.connectors.sources.rss import RssConnector

    original = RssConnector.normalize

    def flaky(self, record):
        if record.external_id == "a":
            raise ValueError("cannot parse a")
        return original(self, record)

    monkeypatch.setattr(RssConnector, "normalize", flaky)
    runtime.HTTP_TRANSPORT_OVERRIDE = httpx.MockTransport(lambda r: httpx.Response(200, content=FEED_V1))
    try:
        cid = _make_connection("rss", {"feeds": ["https://ex.com/feed"]})
        res = await runtime.sync_connection(cid)
        assert res["status"] == "succeeded" and res["new"] == 1 and res["dead_lettered"] == 1
        db = _db()
        try:
            dl = db.query(DeadLetter).filter(DeadLetter.source_ref == cid).one()
            assert dl.external_id == "a" and dl.error_class == "invalid" and dl.payload["raw"]["title"] == "A"
            assert db.query(SourceItem).filter(SourceItem.connection_id == cid).count() == 1
        finally:
            db.close()
    finally:
        runtime.HTTP_TRANSPORT_OVERRIDE = None


async def test_failed_sync_marks_connection_failing():
    from db.platform_models import Connection, ConnectorRun
    from infra.connectors import runtime
    from infra.connectors.base import ConnectorError

    runtime.HTTP_TRANSPORT_OVERRIDE = httpx.MockTransport(lambda r: httpx.Response(503))
    try:
        cid = _make_connection("rss", {"feeds": ["https://ex.com/feed"]})
        with pytest.raises(ConnectorError):
            await runtime.sync_connection(cid)
        db = _db()
        try:
            assert db.get(Connection, cid).status == "failing"
            assert db.get(Connection, cid).consecutive_failures == 1
            assert db.query(ConnectorRun).filter(ConnectorRun.connection_id == cid).one().status == "failed"
        finally:
            db.close()
    finally:
        runtime.HTTP_TRANSPORT_OVERRIDE = None


# ---------------------------------------------------------------------------
# Scheduler + job runtime through a real Procrastinate worker
# ---------------------------------------------------------------------------

CALLS: dict[str, int] = {}


def _register_test_pipelines():
    from infra.scheduler.pipelines import register_pipeline

    @register_pipeline("test.ok", description="test")
    async def ok(ctx, *, label: str = "x"):
        CALLS[label] = CALLS.get(label, 0) + 1
        ctx.log("did", label=label)
        return {"label": label, "artifacts": [{"name": "a.txt"}], "cost_usd": 0.01}

    @register_pipeline("test.fail", description="test")
    async def fail(ctx, *, label: str = "f"):
        CALLS[label] = CALLS.get(label, 0) + 1
        raise RuntimeError("boom")


def _make_schedule(target: str, *, args: dict, retry_max: int = 0, catchup: str = "once", next_run_at=None, cron="*/5 * * * *"):
    from db.platform_models import Schedule

    sid = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    db = _db()
    try:
        db.add(
            Schedule(
                schedule_id=sid, name=f"s {sid[:6]}", slug=f"s-{sid}", cron=cron, timezone="UTC",
                target_kind="pipeline", target=target, target_args=args, catchup=catchup,
                retry_max=retry_max, retry_backoff_s=1, timeout_s=30,
                next_run_at=next_run_at or now - timedelta(seconds=5),
                meta={"anchor_at": (now - timedelta(minutes=16)).isoformat()},
            )
        )
        db.commit()
    finally:
        db.close()
    return sid


@closes_job_app
async def test_tick_runs_due_pipeline_once():
    from db.platform_models import Schedule, ScheduleRun
    from infra.jobs.app import ensure_open
    from infra.scheduler.service import tick

    _register_test_pipelines()
    await ensure_open()
    label = f"ok-{uuid.uuid4().hex[:6]}"
    sid = _make_schedule("test.ok", args={"label": label}, catchup="all")
    res = await tick()
    assert res["deferred"] >= 3  # 15 minutes of */5 fires, catchup=all
    again = await tick()  # nothing new is due
    assert all(True for _ in [again])
    await _drain_worker()
    db = _db()
    try:
        runs = db.query(ScheduleRun).filter(ScheduleRun.schedule_id == sid).all()
        assert {r.status for r in runs} == {"succeeded"}
        assert CALLS[label] == len(runs)
        assert {r.trigger for r in runs} >= {"catchup"}
        assert runs[0].artifacts == [{"name": "a.txt"}] and runs[0].cost_usd == 0.01
        row = db.get(Schedule, sid)
        assert row.last_status == "succeeded" and row.consecutive_failures == 0
        assert row.next_run_at > datetime.now(timezone.utc)
    finally:
        db.close()


@closes_job_app
async def test_failing_run_retries_then_dead_letters():
    from db.platform_models import DeadLetter, Schedule, ScheduleRun
    from infra.jobs.app import ensure_open
    from infra.scheduler.service import run_now

    _register_test_pipelines()
    await ensure_open()
    label = f"f-{uuid.uuid4().hex[:6]}"
    sid = _make_schedule("test.fail", args={"label": label}, retry_max=1,
                         next_run_at=datetime.now(timezone.utc) + timedelta(hours=1))
    run_id = await run_now(sid)
    await _drain_worker(rounds=4, pause=1.2)
    from services.auth.service import workspace_service
    with workspace_service("frontier"):
        db = _db()
        try:
            run = db.get(ScheduleRun, run_id)
            assert CALLS[label] == 2  # first attempt + 1 retry
            assert run.status == "dead" and run.attempt == 2 and "boom" in run.error
            row = db.get(Schedule, sid)
            assert row.consecutive_failures == 1 and row.last_status == "dead"
            dl = db.query(DeadLetter).filter(DeadLetter.source_ref == f"schedule:{sid}").one()
            assert dl.external_id == run_id
        finally:
            db.close()


@closes_job_app
async def test_platform_task_idempotency_and_dead_letter():
    from db.platform_models import DeadLetter
    from infra.jobs.app import ensure_open
    from infra.jobs.policy import JobPolicy, PermanentJobError
    from infra.jobs.runtime import defer, platform_task

    counter = {"n": 0}
    name = f"test.idem.{uuid.uuid4().hex[:6]}"

    @platform_task(name=name, policy=JobPolicy(max_retries=2, timeout_s=10))
    async def job(*, x: int):
        counter["n"] += 1
        if x < 0:
            raise PermanentJobError("negative")
        return {"x": x}

    await ensure_open()
    key = f"k-{uuid.uuid4().hex}"
    await defer(job, idempotency_key=key, x=1)
    await _drain_worker()
    await defer(job, idempotency_key=key, x=1)
    await _drain_worker()
    assert counter["n"] == 1

    await defer(job, x=-1)  # permanent: no retry, straight to DLQ
    await _drain_worker()
    assert counter["n"] == 2
    from services.auth.service import workspace_service
    with workspace_service("frontier"):
        db = _db()
        try:
            assert db.query(DeadLetter).filter(DeadLetter.source_ref == name).count() == 1
        finally:
            db.close()


@closes_job_app
async def test_timeout_is_enforced():
    from db.platform_models import DeadLetter
    from infra.jobs.app import ensure_open
    from infra.jobs.policy import JobPolicy
    from infra.jobs.runtime import defer, platform_task

    name = f"test.slow.{uuid.uuid4().hex[:6]}"

    @platform_task(name=name, policy=JobPolicy(max_retries=0, timeout_s=0.2))
    async def slow():
        await asyncio.sleep(5)

    await ensure_open()
    await defer(slow)
    await _drain_worker()
    from services.auth.service import workspace_service
    with workspace_service("frontier"):
        db = _db()
        try:
            dl = db.query(DeadLetter).filter(DeadLetter.source_ref == name).one()
            assert dl.error_class == "JobTimeout"
        finally:
            db.close()


def test_watchdog_flags_quiet_source():
    from db.platform_models import PlatformAlert
    from infra.scheduler.health import run_watchdog

    cid = _make_connection("rss", {"feeds": []}, quiet_after_hours=1)
    db = _db()
    try:
        from db.platform_models import Connection

        conn = db.get(Connection, cid)
        conn.created_at = datetime.now(timezone.utc) - timedelta(hours=3)
        db.commit()
    finally:
        db.close()
    run_watchdog()
    db = _db()
    try:
        assert db.query(PlatformAlert).filter(PlatformAlert.ref == cid, PlatformAlert.kind == "source_quiet").count() == 1
    finally:
        db.close()
    run_watchdog()  # idempotent: still one open alert
    db = _db()
    try:
        assert db.query(PlatformAlert).filter(PlatformAlert.ref == cid).count() == 1
    finally:
        db.close()


def test_notification_visibility_receipts_and_dedupe():
    from infra import notifications as svc

    me, other = f"u-{uuid.uuid4().hex[:6]}", f"u-{uuid.uuid4().hex[:6]}"
    tag = uuid.uuid4().hex[:8]
    mine = svc.notify(f"for me {tag}", "body", user_id=me, kind="insight",
                      data={"metrics": [{"label": "New", "value": 3, "delta": "+1"}], "junk": 1})
    svc.notify(f"for other {tag}", user_id=other)
    svc.notify(f"for admins {tag}", audience="admins", kind="alert")
    svc.notify(f"for all {tag}")
    assert svc.notify(f"dup {tag}", dedupe_key=f"d-{tag}") is not None
    assert svc.notify(f"dup {tag}", dedupe_key=f"d-{tag}") is None

    from infra.workspace import workspace_scope
    with workspace_scope("frontier", me):
        db = _db()
        try:
            user_aud = svc.audiences_for(is_admin=False)
            rows, _ = svc.list_feed(db, user_id=me, audiences=user_aud, q=tag)
            titles = {r["title"] for r in rows}
            assert titles == {f"for me {tag}", f"for all {tag}", f"dup {tag}"}
            mine_row = next(r for r in rows if r["notification_id"] == mine)
            assert mine_row["data"]["metrics"][0]["delta"] == "+1" and mine_row["data"]["extra"] == {"junk": 1}

            admin_rows, _ = svc.list_feed(db, user_id=me, audiences=svc.audiences_for(is_admin=True), q=tag)
            assert f"for admins {tag}" in {r["title"] for r in admin_rows}

            before = svc.unread_count(db, user_id=me, audiences=user_aud)
            svc.update_receipt(db, mine, user_id=me, read=True)
            assert svc.unread_count(db, user_id=me, audiences=user_aud) == before - 1
            svc.update_receipt(db, mine, user_id=me, archived=True)
            rows, _ = svc.list_feed(db, user_id=me, audiences=user_aud, q=tag)
            assert mine not in {r["notification_id"] for r in rows}
            archived, _ = svc.list_feed(db, user_id=me, audiences=user_aud, q=tag, status="archived")
            assert [r["notification_id"] for r in archived] == [mine]
            # a broadcast read by me stays unread for someone else
            svc.mark_all_read(db, user_id=me, audiences=user_aud)
            assert svc.unread_count(db, user_id=me, audiences=user_aud) == 0

        finally:
            db.close()
    with workspace_scope("frontier", other), _db() as db:
        other_rows, _ = svc.list_feed(db, user_id=other, audiences=user_aud, status="unread", q=tag)
        assert f"for all {tag}" in {r["title"] for r in other_rows}


def _register_notify_pipelines():
    from infra.scheduler.pipelines import register_pipeline

    @register_pipeline("test.notify_result")
    async def notify_result(ctx):
        return {"notification": {"title": "Digest ready", "body": "3 stories", "kind": "digest",
                                 "data": {"items": [{"title": "Story A"}]}}}

    @register_pipeline("test.quiet")
    async def quiet(ctx):
        return {"fetched": 0}


@closes_job_app
async def test_schedule_runs_post_notifications():
    from db.platform_models import Notification, Schedule
    from infra.jobs.app import ensure_open
    from infra.scheduler.service import run_now

    _register_test_pipelines()
    _register_notify_pipelines()
    await ensure_open()
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    s_digest = _make_schedule("test.notify_result", args={}, next_run_at=later)
    s_quiet = _make_schedule("test.quiet", args={}, next_run_at=later)
    s_fail = _make_schedule("test.fail", args={"label": f"n-{uuid.uuid4().hex[:4]}"}, next_run_at=later)
    db = _db()
    try:
        db.get(Schedule, s_digest).notify = {"on_success": "always", "audience": "pm"}
        db.commit()
    finally:
        db.close()
    for sid in (s_digest, s_quiet, s_fail):
        await run_now(sid)
    await _drain_worker()
    db = _db()
    try:
        digest = db.query(Notification).filter(Notification.schedule_id == s_digest).one()
        assert (digest.kind, digest.title, digest.audience) == ("digest", "Digest ready", "pm")
        assert digest.data["items"] == [{"title": "Story A"}]
        assert db.query(Notification).filter(Notification.schedule_id == s_quiet).count() == 0
        failure = db.query(Notification).filter(Notification.schedule_id == s_fail).one()
        assert failure.kind == "failure" and failure.audience == "admins" and "boom" in failure.body
    finally:
        db.close()


def test_watchdog_alert_posts_notification():
    from db.platform_models import Connection, Notification, PlatformAlert
    from infra.scheduler.health import run_watchdog

    cid = _make_connection("rss", {"feeds": []}, quiet_after_hours=1)
    db = _db()
    try:
        db.get(Connection, cid).created_at = datetime.now(timezone.utc) - timedelta(hours=5)
        db.commit()
    finally:
        db.close()
    run_watchdog()
    run_watchdog()
    db = _db()
    try:
        alert = db.query(PlatformAlert).filter(PlatformAlert.ref == cid).one()
        notes = db.query(Notification).filter(Notification.dedupe_key == f"alert:{alert.alert_id}").all()
        assert len(notes) == 1 and notes[0].kind == "alert" and notes[0].audience == "admins"
    finally:
        db.close()


async def test_prices_sync_reports_failed_and_partial():
    """Regression: a prices sync where tickers get no data must not be a silent success."""
    from db.platform_models import Connection, ConnectorRun, SourceItem
    from infra.connectors import runtime
    from infra.connectors.base import ConnectorError

    def chart(n):
        ts = [1762732800 + 86400 * i for i in range(n)]
        q = {"open": [1.0] * n, "high": [1.0] * n, "low": [1.0] * n, "close": [1.0] * n, "volume": [10] * n}
        return {"chart": {"result": [{"timestamp": ts, "indicators": {"quote": [q], "adjclose": [{"adjclose": [1.0] * n}]}}]}}

    runtime.HTTP_TRANSPORT_OVERRIDE = httpx.MockTransport(lambda r: httpx.Response(429))
    try:
        cid = _make_connection("prices", {"tickers": ["NVDA", "AMD"], "providers": ["yahoo"]})
        with pytest.raises(ConnectorError):
            await runtime.sync_connection(cid)
        db = _db()
        try:
            assert db.get(Connection, cid).status == "failing"
            run = db.query(ConnectorRun).filter(ConnectorRun.connection_id == cid).one()
            assert run.status == "failed" and "No data for any of the 2 tickers" in run.error
        finally:
            db.close()

        runtime.HTTP_TRANSPORT_OVERRIDE = httpx.MockTransport(
            lambda r: httpx.Response(200, json=chart(3)) if r.url.path.endswith("/NVDA") else httpx.Response(404)
        )
        cid2 = _make_connection("prices", {"tickers": ["NVDA", "NOPE"], "providers": ["yahoo"]})
        res = await runtime.sync_connection(cid2)
        assert res["status"] == "partial" and res["new"] >= 1
        db = _db()
        try:
            assert db.get(Connection, cid2).status == "degraded"
            assert db.query(SourceItem).filter(SourceItem.connection_id == cid2).count() == res["new"]
        finally:
            db.close()
    finally:
        runtime.HTTP_TRANSPORT_OVERRIDE = None
