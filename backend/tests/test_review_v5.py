"""Failure-oriented acceptance checks for architecture review v5. No paid providers or live ingestion."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest

from db.base import SessionLocal
from db.types import now, sha256


def test_stale_attempt_cannot_commit_output_and_finish(db):
    from db.config_models import ConfigObject
    from db.workflow_models import ItemStage
    from services.workflow import unit_ledger as units

    ids = units.claim(db, namespace="live:frontier", unit_kind="item", step="read", unit_ids=["a"])
    assert ids == ["a"]
    old = db.info["unit_claims"][("live:frontier", "item", "a", "read")]
    row = db.get(ItemStage, ("live:frontier", "item", "a", "read"))
    row.lease_expires_at = now() - timedelta(seconds=1)
    db.commit()
    with SessionLocal() as replacement:
        assert units.claim(replacement, namespace="live:frontier", unit_kind="item", step="read", unit_ids=["a"]) == ["a"]
        current = replacement.info["unit_claims"][("live:frontier", "item", "a", "read")]
        replacement.commit()
    with pytest.raises(units.LostLease):
        db.add(ConfigObject(id="stale-output", pack="frontier", kind="entity", key="stale", version=1,
                            body={}, body_hash=sha256({})))
        units.finish(db, namespace="live:frontier", unit_kind="item", unit_id="a", step="read",
                     status="done", attempt_token=old)
    db.rollback()
    assert db.get(ConfigObject, "stale-output") is None
    units.finish(db, namespace="live:frontier", unit_kind="item", unit_id="a", step="read",
                 status="done", attempt_token=current)
    db.commit()


def test_unit_namespaces_and_dependency_hash_changes(db):
    from services.workflow import unit_ledger as units

    assert units.claim(db, unit_kind="item", unit_ids=["a"], step="s", version_key="digest1") == ["a"]
    units.finish(db, unit_kind="item", unit_id="a", step="s", status="done")
    db.commit()
    assert units.claim(db, unit_kind="item", unit_ids=["a"], step="s", version_key="digest1") == []
    assert units.claim(db, unit_kind="item", unit_ids=["a"], step="s", version_key="digest2") == ["a"]
    assert units.claim(db, namespace="replay:r", unit_kind="item", unit_ids=["a"], step="s") == ["a"]


def test_outbox_commit_rollback_and_stable_revision_keys(db, monkeypatch):
    from db.insight_models import Insight, Story
    from db.workflow_models import DeliveryIntent
    from services import delivery
    from services.delivery.outbox import dispatch, enqueue
    from services.evidence import store as evidence
    from services.verify.ledger import append

    ev = evidence.put(db, kind="number", value=42, producer="test:published", available_at=now())
    db.add(Story(id="s", title="Shared finding"))
    insight = Insight(id="i", story_id="s", type="research", claim="Shared finding", status="published",
                      evidence_ids=[ev.id], field_status={"claim": "publishable"})
    db.add(insight)
    db.flush()
    append(db, insight, "published")
    db.commit()

    sent = []
    monkeypatch.setattr(delivery, "apprise_send", lambda *a, **kw: sent.append((a, kw)) or True)
    args = dict(namespace="live:frontier", insight_id="i", revision=1, audience="investment", channel="slack",
                title="t", body="b", data={})
    enqueue(db, **args)
    assert not sent
    db.rollback()
    assert dispatch()["sent"] == 0
    enqueue(db, **args)
    enqueue(db, **args)
    newer = Insight(id="i2", story_id="s", revision=2, type="research", claim="Updated shared finding", status="published",
                    evidence_ids=[ev.id], field_status={"claim": "publishable"})
    db.add(newer)
    db.flush()
    append(db, newer, "published")
    enqueue(db, **{**args, "insight_id": "i2", "revision": 2})
    assert enqueue(db, **{**args, "namespace": "replay:frontier:r"}) is None
    db.commit()
    assert db.query(DeliveryIntent).count() == 2 and not sent
    result = dispatch()
    assert result["sent"] == 1 and result["cancelled"] == 1
    assert dispatch()["sent"] == 0 and len(sent) == 1


def test_publication_gate_rejects_ungated_record(db):
    from db.insight_models import Insight
    from services.verify.gate import PublicationError, require_publishable

    ins = Insight(id="i", story_id="s", type="release", claim="unverified", status="verified", evidence_ids=["ev-a"])
    with pytest.raises(PublicationError, match="no publish gate"):
        require_publishable(db, ins)


def test_total_spend_includes_uncertain_and_fixed_liabilities(db, monkeypatch):
    from services.llm.budget import BudgetError, reserve, settle, total_spend

    monkeypatch.setenv("TAKE_HOME_CAP_EUR_MINOR", "100")
    monkeypatch.setenv("SPEND_CONTINGENCY_EUR_MINOR", "0")
    fixed = reserve(db, estimate_usd=0.50, ref={}, category="hosting", receipt="receipt-1")
    settle(db, fixed.id, cost_usd=0.50)
    db.commit()
    pending = reserve(db, estimate_usd=0.40, ref={"workflow": "wf"})
    db.commit()
    settle(db, pending.id, uncertain=True)
    db.commit()
    assert total_spend(db)["liability_minor"] == 90
    with pytest.raises(BudgetError, match="EUR"):
        reserve(db, estimate_usd=0.11, ref={})
    db.rollback()
    assert total_spend(db)["uncertain_minor"] == 40


def test_scope_reservations_cannot_spend_same_remainder(db):
    from services.llm.budget import BudgetError, reserve, set_budget

    set_budget(db, scope="workflow", scope_key="wf", cap_usd=0.1)
    db.commit()
    reserve(db, estimate_usd=0.06, ref={"workflow": "wf"})
    db.commit()
    with SessionLocal() as other:
        with pytest.raises(BudgetError):
            reserve(other, estimate_usd=0.06, ref={"workflow": "wf"})


def test_frozen_config_list_and_fallback_are_stable(db):
    from services.config.store import ConfigView
    from tests.helpers import put

    put(db, "demo", "pack", "demo", {"name": "demo"})
    put(db, "_global", "entity", "one", {"id": "one", "type": "lab", "name": "One"})
    view = ConfigView(db, "demo")
    put(db, "_global", "entity", "one", {"id": "one", "type": "lab", "name": "New"})
    put(db, "demo", "entity", "later", {"id": "later", "type": "lab", "name": "Later"})
    assert view.list("entity") == []
    assert view.get("entity", "one").version == 1
    assert ConfigView(db, "demo").get("entity", "one").version == 2


def test_approval_is_bound_one_use_and_expires(db):
    from db.config_models import OperationApproval
    from services.agents_v2.approvals import consume, issue

    token = issue("config_publish", {"draft_ids": []}, "u")
    assert not consume(token, "config_publish", {"draft_ids": ["different"]}, "u")
    assert not consume(token, "config_publish", {"draft_ids": []}, "another")
    assert consume(token, "config_publish", {"draft_ids": []}, "u")
    assert not consume(token, "config_publish", {"draft_ids": []}, "u")
    expired = issue("config_publish", {"draft_ids": []}, "u")
    db.get(OperationApproval, expired).expires_at = now() - timedelta(seconds=1)
    db.commit()
    assert not consume(expired, "config_publish", {"draft_ids": []}, "u")


def test_unknown_citation_drops_entire_claim_and_long_ids_never_truncate():
    from services.verify.citations import EV, strip_unknown

    eid = "ev-" + "a" * 64
    clean, bad = strip_unknown(f"Unsupported number [{eid}] [ev-deadbeef].\nSupported [{eid}].", [eid])
    assert "Unsupported" not in clean and "Supported" in clean and bad == ["ev-deadbeef"]
    assert EV.findall(eid) == [eid]
    assert EV.findall("ev-" + "a" * 65) == []


def test_numeric_claim_binding_and_currency_are_not_nearest_number_matching():
    from services.verify.numbers import check_binding, check_text, parse

    ev = dict(subject="lab:a", metric="revenue", period="Q3", value=10, unit="million", currency="USD")
    assert check_binding(ev, ev)
    assert not check_binding({**ev, "subject": "lab:b"}, ev)
    assert not check_binding({**ev, "period": "Q4"}, ev)
    assert check_text("€10m", ["$10m"])[0].verdict == "redact"
    assert parse("90%")[0].family == "pct"


def test_operational_and_archived_time_do_not_retrodate_current_bytes():
    from infra.connectors.base import Item
    from infra.connectors.standard import available_at
    from services.workflow.clock import Clock

    seen = now()
    public = seen - timedelta(days=20)
    item = Item(external_id="i", kind="article", published_at=public, text="new bytes")
    assert available_at(item, seen) == seen
    assert not Clock.replay(public).visible({"published_at": public})
    historical = Clock(mode="historical", as_of=public)
    record = {"text": "new bytes", "meta": {"archive": {"url": "https://archive.example/x",
              "captured_at": public.isoformat(), "text_digest": sha256("old bytes")}}}
    assert not historical.visible(record)
    record["meta"]["archive"]["text_digest"] = sha256("new bytes")
    assert historical.visible(record)


def test_notification_consumption_persists_recoverable_message(db):
    from db.background_models import BackgroundTask, TaskNotification
    from services.background import notifier

    task = BackgroundTask(id="bg-1", kind="tool", target="read", spawned_by="u", thread_id="thread", status="succeeded")
    db.add(task)
    db.flush()
    notifier.enqueue(db, task)
    notifier.enqueue(db, task)
    assert db.query(TaskNotification).count() == 1
    assert len(notifier.drain(db, "thread")) == 1
    db.commit()
    # Simulate losing the graph checkpoint AFTER committing notification consumption.
    assert notifier.drain(db, "thread") == []
    recovered = notifier.messages(db, "thread")
    assert len(recovered) == 1 and "bg-1" in recovered[0].body


def test_network_guard_blocks_private_redirect_and_decompression_budget():
    from services.network_policy import UnsafeURL, validate_url

    for target in ("http://127.0.0.1/", "http://169.254.169.254/", "http://[::1]/", "file:///etc/passwd",
                   "https://example.com:5432/", "http://localhost/"):
        with pytest.raises(UnsafeURL):
            validate_url(target, resolve=False)


async def test_http_redirect_cannot_reach_private_service():
    from infra.connectors.base import ConnectorError
    from infra.connectors.http import ConnectorHttp

    calls = []
    def response(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/private"})
    client = ConnectorHttp(rate_key="test", rate_limit=None, transport=httpx.MockTransport(response))
    try:
        with pytest.raises(ConnectorError, match="address denied"):
            await client.get("https://public.example/start")
        assert calls == ["https://public.example/start"]
    finally:
        await client.aclose()


def test_signal_silence_requires_successful_collection(db):
    from db.platform_models import Connection
    from services.insights.products.silence import channel_silence

    at = now()
    conn = Connection(connection_id="c", name="c", slug="c", connector_type="rss", category="source", config={},
                      secrets={}, last_item_at=at-timedelta(days=40), last_success_at=at-timedelta(minutes=1),
                      status="failing", quiet_after_hours=24)
    db.add(conn)
    db.flush()
    assert channel_silence(db, at) == []
    conn.status = "healthy"
    db.flush()
    assert channel_silence(db, at)


def test_syndicated_items_are_not_independent_sources():
    from services.insights.stories import independent_origins

    items = [SimpleNamespace(text="copied press release", url=url, meta={"syndicated_from": "primary"})
             for url in ("https://a.example/news", "https://b.example/news")]
    assert independent_origins(items) == 1


def test_trial_can_be_inconclusive_and_uses_paired_differences(db):
    from services.evals.trials import decide, open_trial

    trial = open_trial(db, hypothesis="test", config={}, author="test")
    decide(db, trial, metric="accuracy", champion=[1]*5, challenger=[1, 1, 0, 1, 1], mode="non_inferior")
    assert trial.decision != "promoted"
    decide(db, trial, metric="accuracy", champion=[0]*5, challenger=[1]*5)
    assert trial.decision == "promoted" and trial.challenger["paired_delta_ci"] == [1, 1]
    decide(db, trial, metric="accuracy", champion=[0], challenger=[1])
    assert trial.decision == "inconclusive"


def test_event_group_cannot_cross_splits_or_mutate_frozen_labels(db, tmp_path):
    from services.evals.gold import freeze_dataset, import_labels, open_locked_test

    path = tmp_path / "labels.jsonl"
    path.write_text('{"story_id":"s","event_group":"event","audience":"investment","label":"high","split":"test"}\n')
    import_labels(db, path)
    release = freeze_dataset(db)
    db.commit()
    assert len(open_locked_test(db, release.id)) == 1
    db.commit()
    with pytest.raises(ValueError, match="already been opened"):
        open_locked_test(db, release.id)
    with pytest.raises(ValueError, match="cross dataset splits"):
        import_labels(db, path, split="validation")
