from datetime import datetime, timezone

import httpx

from infra.connectors.sources.github import GitHubConnector
from infra.connectors.testing import collect, make_connector, mock_transport

NOW = datetime(2026, 11, 12, 9, 0, tzinfo=timezone.utc)


def repo(full: str, created: str, stars: int, pushed: str = "2026-11-12T08:00:00Z") -> dict:
    owner = full.split("/")[0]
    return {
        "id": abs(hash(full)) % 10**8,
        "full_name": full,
        "owner": {"login": owner},
        "description": f"{full} description",
        "html_url": f"https://github.com/{full}",
        "created_at": created,
        "pushed_at": pushed,
        "stargazers_count": stars,
        "forks_count": 3,
        "open_issues_count": 1,
        "watchers_count": stars,
        "language": "Python",
        "topics": ["llm"],
        "license": {"spdx_id": "MIT"},
        "fork": False,
        "archived": False,
    }


ORG_REPOS = [repo("acme/new-model", "2026-11-11T10:00:00Z", 120), repo("acme/old-tool", "2024-01-01T00:00:00Z", 9000)]
RELEASES = [
    {
        "id": 2,
        "tag_name": "v1.1",
        "name": "v1.1",
        "body": "Faster inference",
        "html_url": "https://github.com/acme/new-model/releases/tag/v1.1",
        "published_at": "2026-11-11T12:00:00Z",
        "draft": False,
        "prerelease": False,
        "author": {"login": "ada"},
    },
    {"id": 3, "tag_name": "v2.0-draft", "draft": True, "published_at": None},
    {
        "id": 1,
        "tag_name": "v1.0",
        "name": "First",
        "body": "Hello",
        "html_url": "https://github.com/acme/new-model/releases/tag/v1.0",
        "published_at": "2026-10-01T12:00:00Z",
        "draft": False,
        "prerelease": True,
        "author": {"login": "ada"},
    },
]


def etagged(payload, etag):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("if-none-match") == etag:
            return httpx.Response(304)
        return httpx.Response(200, json=payload, headers={"ETag": etag})

    return handler


def routes():
    return {
        "https://api.github.com/orgs/acme/repos": etagged(ORG_REPOS, '"org-v1"'),
        "https://api.github.com/repos/acme/new-model/releases": etagged(RELEASES, '"rel-a"'),
        "https://api.github.com/repos/acme/old-tool/releases": etagged([], '"rel-b"'),
        "https://api.github.com/repos/solo/lib/releases": etagged([], '"rel-c"'),
        "https://api.github.com/repos/solo/lib": etagged(repo("solo/lib", "2025-05-05T00:00:00Z", 42), '"solo-v1"'),
    }


CONFIG = {"orgs": ["acme"], "repos": ["solo/lib"], "max_repos_per_org": 5}


async def test_github_releases_read_normalize_and_headers():
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        url = str(request.url).split("?")[0]
        for prefix, h in sorted(routes().items(), key=lambda kv: -len(kv[0])):
            if url.startswith(prefix):
                return h(request)
        return httpx.Response(404)

    conn = make_connector(GitHubConnector, CONFIG, secrets={"token": "ghp_test"}, transport=mock_transport(handler))
    _, items, cursor = await collect(conn, "releases")

    assert all(r.headers["authorization"] == "Bearer ghp_test" for r in sent)
    assert all(r.headers["x-github-api-version"] == "2022-11-28" for r in sent)
    assert all(r.headers["accept"] == "application/vnd.github+json" for r in sent)
    org_req = next(r for r in sent if "/orgs/acme/repos" in str(r.url))
    assert org_req.url.params["sort"] == "pushed"

    assert [i.external_id for i in items] == ["acme/new-model@v1.1", "acme/new-model@v1.0"]  # draft skipped
    rel = items[0]
    assert rel.kind == "release" and rel.title == "acme/new-model v1.1"
    assert rel.text == "Faster inference" and rel.authors == ["ada"]
    assert rel.meta["repo"] == "acme/new-model" and rel.meta["prerelease"] is False
    assert cursor["lists"]["pushed:org:acme"] == ["acme/new-model", "acme/old-tool"]
    assert len(cursor["etags"]) == 4


async def test_github_304_path_uses_cached_repo_list():
    conn = make_connector(GitHubConnector, CONFIG, transport=mock_transport(routes()))
    _, _, cursor = await collect(conn, "releases")

    hits = []

    def only_304(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url).split("?")[0])
        assert request.headers.get("if-none-match"), f"no ETag sent for {request.url}"
        return httpx.Response(304)

    conn = make_connector(GitHubConnector, CONFIG, transport=mock_transport(only_304))
    batches, items, final = await collect(conn, "releases", cursor=cursor)
    assert items == [] and batches == []
    # The org list was 304 but its cached repos were still polled for releases.
    assert "https://api.github.com/repos/acme/old-tool/releases" in hits
    assert final == cursor


async def test_github_releases_incremental_no_duplicates():
    conn = make_connector(GitHubConnector, CONFIG, transport=mock_transport(routes()))
    _, _, cursor = await collect(conn, "releases")
    cursor["etags"] = {}  # force full 200 responses: dedup must come from seen ids
    conn = make_connector(GitHubConnector, CONFIG, transport=mock_transport(routes()))
    _, items, _ = await collect(conn, "releases", cursor=cursor)
    assert items == []


async def test_github_repos_and_daily_stats():
    conn = make_connector(GitHubConnector, CONFIG, transport=mock_transport(routes()), now=NOW)
    _, items, cursor = await collect(conn, "repos")
    kinds = [(i.kind, i.external_id) for i in items]
    assert ("repo", "acme/new-model") in kinds
    assert ("repo_stats", "acme/new-model@2026-11-12") in kinds
    assert ("repo", "solo/lib") in kinds and ("repo_stats", "solo/lib@2026-11-12") in kinds
    stats = next(i for i in items if i.external_id == "acme/old-tool@2026-11-12")
    assert stats.meta["stargazers_count"] == 9000 and stats.meta["forks"] == 3
    assert stats.meta["pushed_at"] == "2026-11-12T08:00:00Z"
    new = next(i for i in items if i.external_id == "acme/new-model")
    assert new.published_at.year == 2026 and new.meta["license"] == "MIT"

    # Next day, list changed (stars moved): only fresh stats, no repeated repo items.
    tomorrow = datetime(2026, 11, 13, 9, 0, tzinfo=timezone.utc)
    cursor["etags"] = {}
    conn = make_connector(GitHubConnector, CONFIG, transport=mock_transport(routes()), now=tomorrow)
    _, items2, _ = await collect(conn, "repos", cursor=cursor)
    assert {i.kind for i in items2} == {"repo_stats"}
    assert all(i.external_id.endswith("@2026-11-13") for i in items2)
