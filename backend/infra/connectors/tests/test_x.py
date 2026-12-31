from datetime import datetime, timezone

import httpx
import pytest

from infra.connectors.base import BudgetExceeded
from infra.connectors.sources.x import XConnector
from infra.connectors.testing import make_connector, mock_transport

NOW = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)
SECRETS = {"bearer_token": "test-token"}

USERS = {
    "data": [
        {
            "id": "111",
            "username": "alice",
            "name": "Alice",
            "description": "Research at LabA",
            "public_metrics": {"followers_count": 1000},
        },
        {
            "id": "222",
            "username": "bob",
            "name": "Bob",
            "description": "Engineer",
            "public_metrics": {"followers_count": 50},
        },
    ]
}


def tweets(user_id: str, ids: list[int]) -> dict:
    if not ids:
        return {"meta": {"result_count": 0}}
    return {
        "data": [
            {
                "id": str(i),
                "text": f"post {i} by {user_id}",
                "created_at": "2026-11-12T10:00:00.000Z",
                "conversation_id": str(i),
                "public_metrics": {"like_count": 3, "retweet_count": 1},
                "entities": {"urls": [{"expanded_url": "https://example.com/a"}]},
            }
            for i in sorted(ids, reverse=True)
        ],
        "meta": {"result_count": len(ids), "newest_id": str(max(ids)), "oldest_id": str(min(ids))},
    }


class FakeX:
    def __init__(self, timelines: dict[str, list[int]], users: dict | None = None):
        self.timelines = timelines
        self.users = users or USERS
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.headers["authorization"] == "Bearer test-token"
        path = request.url.path
        if path == "/2/users/by":
            return httpx.Response(200, json=self.users)
        user_id = path.split("/")[3]
        since = request.url.params.get("since_id")
        ids = [i for i in self.timelines.get(user_id, []) if not since or i > int(since)]
        ids = sorted(ids, reverse=True)[: int(request.url.params["max_results"])]
        return httpx.Response(200, json=tweets(user_id, ids))

    def timeline_params(self) -> list[httpx.QueryParams]:
        return [r.url.params for r in self.requests if r.url.path.endswith("/tweets")]


async def run(conn, cursor=None):
    items, final = [], dict(cursor or {})
    async for batch in conn.list_changes("timelines", since=None, cursor=dict(cursor or {})):
        for r in batch.records:
            items.extend(conn.normalize(r))
        final = batch.cursor
    return items, final


def make(fake, **config):
    cfg = {"usernames": ["@alice", "bob"], **config}
    return make_connector(XConnector, cfg, secrets=SECRETS, transport=mock_transport(fake), now=NOW)


async def test_x_first_run_reads_five_without_backfill():
    fake = FakeX({"111": list(range(1, 21)), "222": [7]})
    items, cursor = await run(make(fake))
    params = fake.timeline_params()
    assert [p["max_results"] for p in params] == ["5", "5"]
    assert all("since_id" not in p for p in params)
    assert params[0]["exclude"] == "replies,retweets"
    assert len([i for i in items if i.meta["user_id"] == "111"]) == 5
    assert cursor["since_ids"] == {"111": "20", "222": "7"}
    assert cursor["user_ids"]["alice"]["id"] == "111"
    # 2 user lookups + 6 posts
    assert cursor["usage"] == {"month": "2026-11", "reads": 8, "est_cost_usd": 0.04}

    tweet = items[0]
    assert tweet.kind == "tweet"
    assert tweet.url == "https://x.com/alice/status/20"
    assert tweet.meta["username"] == "alice"
    assert tweet.meta["public_metrics"]["like_count"] == 3
    assert tweet.published_at == datetime(2026, 11, 12, 10, 0, tzinfo=timezone.utc)


async def test_x_incremental_uses_since_id_and_no_duplicates():
    fake = FakeX({"111": [1, 2, 3], "222": [5]})
    _, cursor = await run(make(fake))

    fake2 = FakeX({"111": [1, 2, 3, 4, 6], "222": [5]})
    items, cursor2 = await run(make(fake2), cursor)
    assert not any(r.url.path == "/2/users/by" for r in fake2.requests)  # ids cached
    params = fake2.timeline_params()
    assert [p["since_id"] for p in params] == ["3", "5"]
    assert [p["max_results"] for p in params] == ["10", "10"]
    assert [i.external_id for i in items] == ["6", "4"]
    assert cursor2["since_ids"] == {"111": "6", "222": "5"}
    assert cursor2["usage"]["reads"] == cursor["usage"]["reads"] + 2


async def test_x_budget_exceeded_after_yielding_what_it_has():
    fake = FakeX({"111": [1, 2], "222": [3]})
    cursor = {
        "user_ids": {
            "alice": {"id": "111", "username": "alice", "name": "Alice", "description": "Research at LabA", "refreshed_at": NOW.isoformat()},
            "bob": {"id": "222", "username": "bob", "name": "Bob", "description": "Engineer", "refreshed_at": NOW.isoformat()},
        },
        "since_ids": {"111": "0", "222": "0"},
        "usage": {"month": "2026-11", "reads": 85},
    }
    conn = make(fake, monthly_read_cap=96)
    got = []
    with pytest.raises(BudgetExceeded):
        async for batch in conn.list_changes("timelines", since=None, cursor=cursor):
            got.append(batch)
    assert len(got) == 1  # alice read (85 + 10 <= 96), bob would exceed (87 + 10 > 96)
    assert [r.external_id for r in got[0].records] == ["2", "1"]
    assert got[0].cursor["usage"]["reads"] == 87
    assert len(fake.timeline_params()) == 1


async def test_x_usage_resets_each_month():
    fake = FakeX({"111": [1], "222": [2]})
    cursor = {"usage": {"month": "2026-10", "reads": 4999}}
    _, final = await run(make(fake, monthly_read_cap=5000), cursor)
    assert final["usage"]["month"] == "2026-11"
    assert final["usage"]["reads"] == 4


async def test_x_weekly_refresh_emits_profile_change():
    old = datetime(2026, 11, 1, tzinfo=timezone.utc).isoformat()
    cursor = {
        "user_ids": {
            "alice": {"id": "111", "username": "alice", "name": "Alice", "description": "Research at LabB", "refreshed_at": old},
            "bob": {"id": "222", "username": "bob", "name": "Bob", "description": "Engineer", "refreshed_at": NOW.isoformat()},
        },
        "since_ids": {"111": "9", "222": "9"},
    }
    fake = FakeX({"111": [], "222": []}, users={"data": [USERS["data"][0]]})
    items, final = await run(make(fake), cursor)
    lookups = [r for r in fake.requests if r.url.path == "/2/users/by"]
    assert lookups[0].url.params["usernames"] == "alice"  # only the stale one
    assert [i.kind for i in items] == ["profile_change"]
    change = items[0]
    assert change.meta["old"]["description"] == "Research at LabB"
    assert change.meta["new"]["description"] == "Research at LabA"
    assert change.external_id.startswith("profile:111:")
    assert final["user_ids"]["alice"]["refreshed_at"] == NOW.isoformat()


async def test_x_spec_has_secret_and_bounded_history():
    caps = XConnector.capabilities()
    assert caps["secret_fields"] == ["bearer_token"]
    assert caps["cost"] == "paid" and caps["cursor"] == "since_id"
    assert caps["supports_backfill"] is True
    properties = XConnector.spec.config_schema["properties"]
    assert properties["history_mode"]["default"] == "timeline"
    assert properties["history_max_pages"]["maximum"] == 100
    assert properties["history_page_size"]["default"] == 10
