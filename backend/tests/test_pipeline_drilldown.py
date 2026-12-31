# ruff: noqa: F811
"""Step inputs/outputs drill-down on the run page and per-connection sync history."""
from datetime import datetime, timedelta, timezone

from tests.test_ather_port import client, h  # noqa: F401

T0 = datetime(2026, 11, 15, 19, 45, tzinfo=timezone.utc)


def _seed(db):
    from db.insight_models import Story, StoryItem
    from db.llm_models import LLMCache, LLMCall
    from db.platform_models import Connection, ConnectorRun, RawItem, SourceItem
    from db.workflow_models import ItemStage, WorkflowRun

    db.add(Connection(connection_id="dd-conn", connector_type="rss", category="source", name="Lab blog", slug="dd-conn"))
    db.add(WorkflowRun(id="dd-run", preset="frontier/frontier.events@1", status="succeeded", fingerprint="t"))
    db.flush()
    db.add(RawItem(raw_id="dd-raw", connection_id="dd-conn", stream="posts", external_id="p1", content_hash="h",
                   payload={"title": "Lab ships model", "summary": "<p>We shipped it.</p>"}))
    db.flush()
    db.add(SourceItem(item_id="dd-item", raw_id="dd-raw", text="We shipped it.", connection_id="dd-conn", connector_type="rss", stream="posts", external_id="p1",
                      kind="news", title="Lab ships model", url="https://lab.example/post", content_hash="h",
                      published_at=T0, fetched_at=T0, updated_at=T0, available_at=T0))
    for sid, title in (("dd-sto-1", "Lab ships model"), ("dd-sto-2", "Customer webinar")):
        db.add(Story(id=sid, title=title, canonical_url=f"https://lab.example/{sid}", status="open"))
    db.flush()
    db.add(StoryItem(story_id="dd-sto-1", item_id="dd-item"))
    db.add(ItemStage(unit_kind="item", unit_id="dd-item", step="normalise", status="done", run_id="dd-run"))
    db.add(ItemStage(unit_kind="story", unit_id="dd-sto-1", step="prefilter", status="done", run_id="dd-run"))
    db.add(ItemStage(unit_kind="story", unit_id="dd-sto-2", step="prefilter", status="dropped",
                     drop_reason="score 1.04 < 1.5", run_id="dd-run"))
    db.add(ItemStage(unit_kind="story", unit_id="dd-sto-1", step="extract", status="done", run_id="dd-run"))
    db.add(LLMCache(key="dd-key", role="extract", model="fake/model", prompt_ref="news_reader@1",
                    response={"parsed": {"claim": "Lab shipped a model"}}))
    db.add(LLMCall(id="dd-call", role="extract", model="fake/model", prompt_ref="news_reader@1", outcome="ok",
                   run_id="dd-run", step="extract", unit_id="dd-sto-1", cache_key="dd-key", cost_usd=0.01))
    for i, (status, stats, error) in enumerate([("succeeded", {"records": 12, "new": 3, "updated": 1}, None),
                                                ("failed", {"streams": {"posts": {"window_covered": False, "oldest_seen_at": "2026-11-14T00:00:00+00:00", "dropped_before_since": 2}}}, "401 Unauthorized")]):
        db.add(ConnectorRun(run_id=f"dd-crun-{i}", connection_id="dd-conn", trigger="backfill" if i else "schedule",
                            status=status, stats=stats, error=error, started_at=T0 - timedelta(hours=i),
                            finished_at=T0 - timedelta(hours=i) + timedelta(seconds=4)))
    db.commit()


def test_step_units_show_status_drop_reason_subject_and_model_output(client, db):
    _seed(db)
    r = client.get("/api/system/runs/dd-run/steps/prefilter/units", headers=h("admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["counts"] == {"done": 1, "dropped": 1} and body["total"] == 2
    dropped = [u for u in body["units"] if u["status"] == "dropped"][0]
    assert dropped["drop_reason"] == "score 1.04 < 1.5" and dropped["title"] == "Customer webinar"

    only = client.get("/api/system/runs/dd-run/steps/prefilter/units?status=dropped", headers=h("admin")).json()
    assert only["total"] == 1 and [u["unit_id"] for u in only["units"]] == ["dd-sto-2"]

    item = client.get("/api/system/runs/dd-run/steps/normalise/units", headers=h("admin")).json()["units"][0]
    assert item["url"] == "https://lab.example/post" and item["source"] == "rss"

    extract = client.get("/api/system/runs/dd-run/steps/extract/units", headers=h("admin")).json()["units"][0]
    assert extract["llm"]["output"] == {"claim": "Lab shipped a model"} and extract["llm"]["outcome"] == "ok"
    assert extract["source"] == "1 item(s)"


def test_step_units_validates_run_and_status(client, db):
    _seed(db)
    assert client.get("/api/system/runs/missing/steps/prefilter/units", headers=h("admin")).status_code == 404
    assert client.get("/api/system/runs/dd-run/steps/prefilter/units?status=bogus", headers=h("admin")).status_code == 422
    empty = client.get("/api/system/runs/dd-run/steps/cluster/units", headers=h("admin")).json()
    assert empty["units"] == [] and empty["total"] == 0


def test_connector_sync_history_newest_first_with_counts_and_errors(client, db):
    _seed(db)
    r = client.get("/api/admin/connectors/dd-conn/runs", headers=h("admin"))
    assert r.status_code == 200, r.text
    runs = r.json()
    assert [x["id"] for x in runs] == ["dd-crun-0", "dd-crun-1"]
    assert runs[0]["new"] == 3 and runs[0]["records"] == 12 and runs[0]["duration_s"] == 4.0
    assert runs[1]["trigger"] == "backfill" and runs[1]["error"] == "401 Unauthorized"
    assert runs[1]["window_covered"] is False and runs[1]["dropped_before_since"] == 2
    assert runs[0]["window_covered"] is None
    assert client.get("/api/admin/connectors/missing/runs", headers=h("admin")).status_code == 404


def test_unit_detail_shows_cleaned_text_raw_payload_and_story_members(client, db):
    _seed(db)
    item = client.get("/api/system/runs/units/item/dd-item", headers=h("admin"))
    assert item.status_code == 200, item.text
    body = item.json()
    assert body["text"] == "We shipped it." and body["text_length"] == 14 and body["source"] == "rss"
    assert body["raw"]["payload"] == {"title": "Lab ships model", "summary": "<p>We shipped it.</p>"}
    assert body["raw"]["truncated"] is False and body["raw"]["stream"] == "posts"

    story = client.get("/api/system/runs/units/story/dd-sto-1", headers=h("admin")).json()
    assert [i["item_id"] for i in story["items"]] == ["dd-item"]

    assert client.get("/api/system/runs/units/item/missing", headers=h("admin")).status_code == 404
    assert client.get("/api/system/runs/units/insight/x", headers=h("admin")).status_code == 422


def test_fetched_data_tree_and_stream_items(client, db):
    _seed(db)
    r = client.get("/api/admin/fetched", headers=h("admin"))
    assert r.status_code == 200, r.text
    rss = [s for s in r.json() if s["connector_type"] == "rss"][0]
    conn = [c for c in rss["connections"] if c["connection_id"] == "dd-conn"][0]
    assert conn["name"] == "Lab blog" and conn["streams"][0]["stream"] == "posts"
    assert conn["streams"][0]["items"] == 1 and conn["streams"][0]["raw"] == 1 and conn["streams"][0]["no_text"] == 0

    items = client.get("/api/admin/fetched/dd-conn/posts", headers=h("admin")).json()
    assert items["total"] == 1 and items["items"][0]["item_id"] == "dd-item" and items["items"][0]["text_length"] == 14
    assert client.get("/api/admin/fetched/dd-conn/posts?q=nomatch", headers=h("admin")).json()["total"] == 0
    assert client.get("/api/admin/fetched/missing/posts", headers=h("admin")).status_code == 404
