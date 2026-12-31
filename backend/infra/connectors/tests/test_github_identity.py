from datetime import datetime, timezone

import httpx

from infra.connectors.base import MemorySnapshots
from infra.connectors.sources.github import GitHubConnector
from infra.connectors.testing import collect, make_connector, mock_transport

NOW = datetime(2026, 11, 12, 6, tzinfo=timezone.utc)
API = "https://api.github.com"


def user(company="@openai", bio="Research at OpenAI", followers=100):
    return {
        "login": "ada",
        "id": 42,
        "name": "Ada L",
        "company": company,
        "blog": "https://ada.example",
        "twitter_username": "ada_l",
        "email": None,
        "bio": bio,
        "location": "SF",
        "hireable": None,
        "html_url": "https://github.com/ada",
        "created_at": "2015-01-01T00:00:00Z",
        "followers": followers,
        "public_repos": 12,
    }


async def test_profiles_first_sight_then_change_and_noise_ignored():
    snaps = MemorySnapshots()
    cfg = {"people": ["@ada"]}
    routes = {f"{API}/users/ada/orgs": [{"login": "openai"}], f"{API}/users/ada": user()}
    conn = make_connector(GitHubConnector, cfg, transport=mock_transport(routes), snapshots=snaps, now=NOW)
    _, items, cursor = await collect(conn, "profiles")
    assert len(items) == 1
    first = items[0]
    assert first.kind == "github_profile" and first.external_id == "ada"
    assert first.meta["links"] == {"github": "ada", "github_id": 42, "x": "ada_l", "blog": "https://ada.example"}
    assert first.meta["orgs"] == ["openai"]

    # Follower drift alone: no item.
    routes2 = {f"{API}/users/ada/orgs": [{"login": "openai"}], f"{API}/users/ada": user(followers=150)}
    conn2 = make_connector(GitHubConnector, cfg, transport=mock_transport(routes2), snapshots=snaps, now=NOW)
    _, items2, cursor = await collect(conn2, "profiles", cursor=cursor)
    assert items2 == []

    # Company + org change: a talent-move candidate.
    routes3 = {
        f"{API}/users/ada/orgs": [{"login": "thinking-machines"}],
        f"{API}/users/ada": user(company="Thinking Machines", bio="Building at TML"),
    }
    conn3 = make_connector(GitHubConnector, cfg, transport=mock_transport(routes3), snapshots=snaps, now=NOW)
    _, items3, _ = await collect(conn3, "profiles", cursor=cursor)
    assert len(items3) == 1
    change = items3[0]
    assert change.kind == "profile_change"
    assert change.meta["changed_fields"] == ["bio", "company", "orgs"]
    assert change.meta["changes"]["orgs"] == {"before": ["openai"], "after": ["thinking-machines"]}
    assert change.published_at == NOW


async def test_profiles_304_both_skips():
    snaps = MemorySnapshots()
    cfg = {"people": ["ada"]}

    def first(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/orgs"):
            return httpx.Response(200, json=[], headers={"ETag": '"o"'})
        return httpx.Response(200, json=user(), headers={"ETag": '"u"'})

    conn = make_connector(GitHubConnector, cfg, transport=mock_transport(first), snapshots=snaps)
    _, _, cursor = await collect(conn, "profiles")

    def unchanged(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("if-none-match") in ('"o"', '"u"')
        return httpx.Response(304)

    conn2 = make_connector(GitHubConnector, cfg, transport=mock_transport(unchanged), snapshots=snaps)
    batches, items, _ = await collect(conn2, "profiles", cursor=cursor)
    assert items == [] and batches == []


def week(ts_date: str, c: int, a: int = 10, d: int = 2) -> dict:
    ts = int(datetime.fromisoformat(ts_date).replace(tzinfo=timezone.utc).timestamp())
    return {"w": ts, "a": a, "d": d, "c": c}


async def test_contributors_window_and_daily_guard_and_202():
    stats = [
        {"author": {"login": "old-timer", "id": 1, "type": "User"}, "total": 500, "weeks": [week("2024-01-07", 500)]},
        {"author": {"login": "ada", "id": 42, "type": "User"}, "total": 30, "weeks": [week("2026-03-01", 10), week("2026-10-04", 20)]},
        {"author": {"login": "bob", "id": 7, "type": "User"}, "total": 5, "weeks": [week("2026-09-06", 5)]},
        {"author": None, "total": 3, "weeks": [week("2026-09-06", 3)]},
    ]
    cfg = {"repos": ["lab/infer", "lab/train"], "contributor_window_days": 365}
    routes = {
        f"{API}/repos/lab/infer/stats/contributors": stats,
        f"{API}/repos/lab/train/stats/contributors": httpx.Response(202, json={}),
    }
    conn = make_connector(GitHubConnector, cfg, transport=mock_transport(routes), now=NOW)
    _, items, cursor = await collect(conn, "contributors")
    assert len(items) == 1
    item = items[0]
    assert item.external_id == "lab/infer@2026-11-12"
    assert [c["login"] for c in item.meta["contributors"]] == ["ada", "bob"]
    assert item.meta["contributors"][0]["commits"] == 30
    assert item.meta["contributors"][0]["last_week"] == "2026-10-04"
    assert cursor["contrib_day"] == {"lab/infer": "2026-11-12"}  # train retried next run

    def only_train(request: httpx.Request) -> httpx.Response:
        assert "lab/infer" not in request.url.path  # already done today
        return httpx.Response(200, json=stats[1:2])

    conn2 = make_connector(GitHubConnector, cfg, transport=mock_transport(only_train), now=NOW)
    _, items2, cursor2 = await collect(conn2, "contributors", cursor=cursor)
    assert [i.external_id for i in items2] == ["lab/train@2026-11-12"]
    assert set(cursor2["contrib_day"]) == {"lab/infer", "lab/train"}
