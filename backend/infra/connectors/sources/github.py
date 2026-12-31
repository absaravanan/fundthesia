"""GitHub REST API: releases of tracked repos, new repos and daily repo stats.

Every list request is conditional (``If-None-Match``); GitHub does not count
304 responses against the rate limit, so hourly polling is cheap. ETags live
in the cursor per URL. Repo lists used to pick release targets are cached in
the cursor too, so a 304 on an org listing still knows its repos.

Streams:

* ``releases``  ``/repos/{r}/releases`` for configured repos plus the most
  recently pushed ``max_repos_per_org`` repos of each org / user
* ``repos``     ``/orgs/{org}/repos`` and ``/users/{u}/repos`` sorted by
  creation; emits a ``repo`` item the first time a repo is seen and a
  ``repo_stats`` item per repo per day (stars, forks, pushed_at) so star
  velocity can be computed downstream
* ``profiles``  ``/users/{login}`` + ``/users/{login}/orgs`` for tracked
  people: a ``github_profile`` item the first time (self-declared links such
  as ``twitter_username`` and ``blog`` feed identity resolution) and a
  ``profile_change`` item when company, bio, orgs or links change
  (talent-move signal)
* ``contributors`` ``/repos/{r}/stats/contributors`` once per repo per day:
  commits per author inside ``contributor_window_days`` (top committers to
  lab repos). GitHub answers 202 while it computes the stats; that repo is
  retried on the next run.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any

from infra.connectors.base import (
    Category,
    ChangeBatch,
    ConnectorError,
    ConnectorSpec,
    ErrorClass,
    Item,
    RateLimit,
    RawRecord,
    Snapshot,
    SourceConnector,
    StreamSpec,
    WindowCoverage,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.registry import register

API = "https://api.github.com"
SEEN_RELEASES_PER_REPO = 100
SEEN_REPOS = 5000
RELEASES_PER_PAGE = 30
REPOS_PER_PAGE = 100
PROFILE_FIELDS = (
    "login",
    "id",
    "name",
    "company",
    "blog",
    "twitter_username",
    "email",
    "bio",
    "location",
    "hireable",
    "html_url",
    "created_at",
)
# Fields whose change is worth an item (followers / repo counts drift daily).
PROFILE_WATCHED = ("name", "company", "blog", "twitter_username", "bio", "location", "orgs")


def _copy_state(cursor: dict[str, Any]) -> dict[str, Any]:
    seen = cursor.get("seen") or {}
    return {
        "etags": dict(cursor.get("etags") or {}),
        "lists": dict(cursor.get("lists") or {}),
        "seen": {
            "releases": {k: list(v) for k, v in (seen.get("releases") or {}).items()},
            "repos": list(seen.get("repos") or []),
        },
        "contrib_day": dict(cursor.get("contrib_day") or {}),
    }


@register
class GitHubConnector(SourceConnector):
    spec = ConnectorSpec(
        type="github",
        name="GitHub",
        category=Category.SOURCE,
        description=(
            "Releases, repositories and current activity snapshots. Historical collection paginates releases and "
            "repository listings with isolated resume state; profiles and contributor history remain observation-time data."
        ),
        config_schema={
            "type": "object",
            "properties": {
                "orgs": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Organizations",
                    "description": "GitHub organizations to watch (e.g. openai, deepseek-ai).",
                    "default": [],
                },
                "repos": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Repositories",
                    "description": "Specific repositories as owner/name.",
                    "default": [],
                },
                "users": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Users",
                    "description": "GitHub users whose repositories to watch.",
                    "default": [],
                },
                "people": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "People (profiles)",
                    "description": "GitHub logins whose profile and public orgs are tracked (profiles stream).",
                    "default": [],
                },
                "contributor_window_days": {
                    "type": "integer",
                    "title": "Contributor window (days)",
                    "description": "Commits counted per author over this window (contributors stream).",
                    "default": 365,
                    "minimum": 7,
                    "maximum": 3650,
                },
                "max_repos_per_org": {
                    "type": "integer",
                    "title": "Repos per org for releases",
                    "description": "Most recently pushed repos per org / user whose releases are polled.",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 100,
                },
                "repo_page_size": {"type": "integer", "minimum": 1, "maximum": 100, "default": 100,
                    "description": "Repositories per owner in each live snapshot page; smaller values deliberately limit current coverage."},
                "history_max_pages": {"type": "integer", "minimum": 1, "maximum": 100, "default": 10,
                    "description": "Pages per target per historical run; unfinished targets resume next run."},
                "token": {
                    "type": "string",
                    "title": "Access token",
                    "description": "Optional fine-grained or classic token; raises the limit from 60 to 5000 requests/hour.",
                    "default": "",
                    "secret": True,
                },
            },
        },
        streams=(
            StreamSpec(name="releases", description="Repository releases", cursor_field="published_at", item_kind="release"),
            StreamSpec(
                name="repos",
                description="New repositories plus a daily stats snapshot per repository",
                sync_mode="snapshot_diff",
                cursor_field="created_at",
                item_kind="repo",
            ),
            StreamSpec(
                name="profiles",
                description="Profiles of tracked people: identity links, company, bio, public orgs (changes only)",
                sync_mode="snapshot_diff",
                item_kind="github_profile",
            ),
            StreamSpec(
                name="contributors",
                description="Daily per-repo commit counts per author over a trailing window",
                sync_mode="snapshot_diff",
                cursor_field="date",
                item_kind="contributor_stats",
            ),
        ),
        auth="bearer",
        cursor="etag",
        default_cron="0 * * * *",
        rate_limit=RateLimit(
            5000, 3600, "C", "5000 req/h with a token, 60 req/h unauthenticated; 304 responses are not counted"
        ),
        docs_url="https://docs.github.com/en/rest",
        status="stable",
        supports_backfill=True,
        icon="github",
    )

    # -- http -------------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        token = (self.secrets.get("token") or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def _get_list(self, url: str, params: dict[str, Any], state: dict[str, Any]) -> list[dict[str, Any]] | None:
        """Conditional GET; ``None`` means 304 (unchanged since the stored ETag)."""
        key = url + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        res = await self.ctx.http.get(url, params=params, headers=self._headers(), etag=state["etags"].get(key))
        if res.not_modified:
            return None
        if res.etag:
            state["etags"][key] = res.etag
        data = res.json()
        if not isinstance(data, list):
            raise ConnectorError(f"Unexpected payload from {url}", ErrorClass.INVALID)
        return data

    async def _owner_repos(self, kind: str, name: str, sort: str, per_page: int, state: dict[str, Any]) -> list[dict[str, Any]] | None:
        base = f"{API}/orgs/{name}/repos" if kind == "org" else f"{API}/users/{name}/repos"
        params = {"sort": sort, "direction": "desc", "per_page": per_page}
        if kind == "org":
            params["type"] = "public"
        return await self._get_list(base, params, state)

    # -- read -------------------------------------------------------------
    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        if self.ctx.historical_scope:
            async for batch in self._history(stream, since=since, cursor=cursor):
                yield batch
            return
        state = _copy_state(cursor)
        if stream == "releases":
            async for batch in self._releases(stream, since, state):
                yield batch
        elif stream == "repos":
            async for batch in self._repos(stream, since, state):
                yield batch
        elif stream == "profiles":
            async for batch in self._profiles(stream, state):
                yield batch
        elif stream == "contributors":
            async for batch in self._contributors(stream, state):
                yield batch
        else:
            raise ConnectorError(f"Unknown stream '{stream}'", ErrorClass.INVALID)

    async def _release_targets(self, state: dict[str, Any]) -> list[str]:
        targets: list[str] = [r.strip().strip("/") for r in as_list(self.config.get("repos")) if "/" in r]
        n = int(self.config.get("max_repos_per_org") or 20)
        owners = [("org", o) for o in as_list(self.config.get("orgs"))] + [
            ("user", u) for u in as_list(self.config.get("users"))
        ]
        for kind, name in owners:
            list_key = f"pushed:{kind}:{name}"
            data = await self._owner_repos(kind, name, "pushed", n, state)
            if data is not None:
                state["lists"][list_key] = [r["full_name"] for r in data if not r.get("archived")][:n]
            targets.extend(state["lists"].get(list_key) or [])
        return list(dict.fromkeys(targets))

    async def _releases(self, stream: str, since: datetime | None, state: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        cov = WindowCoverage(since)
        for repo in await self._release_targets(state):
            data = await self._get_list(f"{API}/repos/{repo}/releases", {"per_page": RELEASES_PER_PAGE}, state)
            if data is None:
                continue
            cov.observe(
                repo,
                (parse_datetime(r.get("published_at") or r.get("created_at")) for r in data if not r.get("draft")),
                more=len(data) >= RELEASES_PER_PAGE,
            )
            seen = state["seen"]["releases"].setdefault(repo, [])
            seen_set = set(seen)
            records: list[RawRecord] = []
            for rel in data:
                if rel.get("draft"):
                    continue
                rel_id = str(rel.get("id"))
                if rel_id in seen_set:
                    continue
                published = parse_datetime(rel.get("published_at") or rel.get("created_at"))
                seen.append(rel_id)
                seen_set.add(rel_id)
                if not cov.in_window(published):
                    continue  # remember it, but do not emit history older than the window
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=f"{repo}@{rel.get('tag_name') or rel_id}",
                        payload={
                            "repo": repo,
                            "id": rel.get("id"),
                            "tag_name": rel.get("tag_name"),
                            "name": rel.get("name"),
                            "body": rel.get("body"),
                            "html_url": rel.get("html_url"),
                            "published_at": published.isoformat() if published else None,
                            "prerelease": bool(rel.get("prerelease")),
                            "author": (rel.get("author") or {}).get("login"),
                        },
                    )
                )
            state["seen"]["releases"][repo] = seen[-SEEN_RELEASES_PER_REPO:]
            yield ChangeBatch(records=records, cursor=_copy_state(state), stats=cov.stats())

    async def _repos(self, stream: str, since: datetime | None, state: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        day = self.ctx.now.date().isoformat()
        cov = WindowCoverage(since)
        owners = [("org", o) for o in as_list(self.config.get("orgs"))] + [
            ("user", u) for u in as_list(self.config.get("users"))
        ]
        seen = state["seen"]["repos"]
        seen_set = set(seen)

        def emit(repo: dict[str, Any], records: list[RawRecord]) -> None:
            full = repo.get("full_name")
            if not full:
                return
            if full not in seen_set:
                seen_set.add(full)
                seen.append(full)
                # A repo created before the backfill window is remembered but not emitted as new.
                if cov.in_window(parse_datetime(repo.get("created_at"))):
                    records.append(
                        RawRecord(stream=stream, external_id=full, payload={"kind": "repo", "repo": _repo_fields(repo)})
                    )
            records.append(
                RawRecord(
                    stream=stream,
                    external_id=f"{full}@{day}",
                    payload={"kind": "repo_stats", "date": day, "repo": _repo_fields(repo)},
                )
            )

        for kind, name in owners:
            page_size = max(1, min(100, int(self.config.get("repo_page_size", REPOS_PER_PAGE))))
            data = await self._owner_repos(kind, name, "created", page_size, state)
            if data is None:
                continue
            cov.observe(
                f"{kind}:{name}", (parse_datetime(r.get("created_at")) for r in data), more=len(data) >= page_size
            )
            records: list[RawRecord] = []
            for repo in data:
                emit(repo, records)
            state["seen"]["repos"] = seen[-SEEN_REPOS:]
            yield ChangeBatch(records=records, cursor=_copy_state(state), stats=cov.stats())

        for full in as_list(self.config.get("repos")):
            full = full.strip().strip("/")
            if "/" not in full:
                continue
            url = f"{API}/repos/{full}"
            res = await self.ctx.http.get(url, headers=self._headers(), etag=state["etags"].get(url))
            if res.not_modified:
                continue
            if res.etag:
                state["etags"][url] = res.etag
            records = []
            emit(res.json(), records)
            state["seen"]["repos"] = seen[-SEEN_REPOS:]
            yield ChangeBatch(records=records, cursor=_copy_state(state), stats=cov.stats())

    async def _get_conditional(self, url: str, state: dict[str, Any], params: dict[str, Any] | None = None) -> Any | None:
        key = url + ("?" + "&".join(f"{k}={v}" for k, v in sorted(params.items())) if params else "")
        res = await self.ctx.http.get(url, params=params, headers=self._headers(), etag=state["etags"].get(key))
        if res.not_modified:
            return None
        if res.etag:
            state["etags"][key] = res.etag
        return res.json()

    async def _profiles(self, stream: str, state: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        for login in dict.fromkeys(l.strip().lstrip("@") for l in as_list(self.config.get("people")) if l.strip()):
            previous = await self.ctx.snapshots.get(stream, login.lower())
            user = await self._get_conditional(f"{API}/users/{login}", state)
            orgs = await self._get_conditional(f"{API}/users/{login}/orgs", state, {"per_page": 100})
            if user is None and orgs is None and previous is not None:
                continue  # both 304: unchanged
            if user is None:
                profile = dict((previous or {}).get("profile") or {})
            else:
                if not isinstance(user, dict):
                    raise ConnectorError(f"Unexpected payload for user {login}", ErrorClass.INVALID)
                profile = {f: user.get(f) for f in PROFILE_FIELDS}
                profile["followers"] = user.get("followers")
                profile["public_repos"] = user.get("public_repos")
            if orgs is not None:
                profile["orgs"] = sorted(o.get("login") for o in orgs if isinstance(o, dict) and o.get("login"))
            else:
                profile["orgs"] = list((previous or {}).get("profile", {}).get("orgs") or [])
            watched = {f: profile.get(f) for f in PROFILE_WATCHED}
            watched_hash = stable_hash(watched)
            records: list[RawRecord] = []
            if previous is None:
                records.append(
                    RawRecord(stream=stream, external_id=f"{login.lower()}", payload={"kind": "github_profile", "profile": profile})
                )
            elif previous.get("watched_hash") != watched_hash:
                before = (previous.get("profile") or {})
                changes = {
                    f: {"before": before.get(f), "after": profile.get(f)}
                    for f in PROFILE_WATCHED
                    if stable_hash(before.get(f)) != stable_hash(profile.get(f))
                }
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=f"{login.lower()}:{watched_hash[:12]}",
                        payload={
                            "kind": "profile_change",
                            "profile": profile,
                            "changes": changes,
                            "detected_at": self.ctx.now.isoformat(),
                        },
                    )
                )
            yield ChangeBatch(
                records=records,
                cursor=_copy_state(state),
                snapshots=[
                    Snapshot(key=login.lower(), content={"profile": profile, "watched_hash": watched_hash}, stream=stream)
                ],
            )

    async def _contributors(self, stream: str, state: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        day = self.ctx.now.date().isoformat()
        window = int(self.config.get("contributor_window_days") or 365)
        start_ts = (self.ctx.now - timedelta(days=window)).timestamp()
        for repo in await self._release_targets(state):
            if state["contrib_day"].get(repo) == day:
                continue
            res = await self.ctx.http.get(
                f"{API}/repos/{repo}/stats/contributors", headers=self._headers(), allow_status=(202, 204)
            )
            if res.status_code in (202, 204) or not res.content:
                continue  # stats being computed (202) or empty repo (204): try again next run
            data = res.json()
            if not isinstance(data, list):
                raise ConnectorError(f"Unexpected contributor stats for {repo}", ErrorClass.INVALID)
            authors: list[dict[str, Any]] = []
            for entry in data:
                author = entry.get("author") or {}
                weeks = [w for w in entry.get("weeks") or [] if float(w.get("w") or 0) >= start_ts]
                commits = sum(int(w.get("c") or 0) for w in weeks)
                if not commits or not author.get("login"):
                    continue
                active = [w for w in weeks if int(w.get("c") or 0)]
                authors.append(
                    {
                        "login": author.get("login"),
                        "id": author.get("id"),
                        "type": author.get("type"),
                        "commits": commits,
                        "additions": sum(int(w.get("a") or 0) for w in weeks),
                        "deletions": sum(int(w.get("d") or 0) for w in weeks),
                        "total_commits": entry.get("total"),
                        "first_week": datetime.fromtimestamp(active[0]["w"]).date().isoformat() if active else None,
                        "last_week": datetime.fromtimestamp(active[-1]["w"]).date().isoformat() if active else None,
                    }
                )
            authors.sort(key=lambda a: (-a["commits"], a["login"].lower()))
            state["contrib_day"][repo] = day
            record = RawRecord(
                stream=stream,
                external_id=f"{repo}@{day}",
                payload={"repo": repo, "date": day, "window_days": window, "contributors": authors},
            )
            yield ChangeBatch(records=[record], cursor=_copy_state(state))

    async def _history(self, stream: str, *, since: datetime, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        if stream not in ("repos", "releases"):
            yield ChangeBatch(records=[], cursor=cursor, stats={"window_covered": False,
                "unavailable": "Current profiles and contributor statistics cannot reconstruct historical snapshots"})
            return
        history = {k: dict(v) for k, v in (cursor.get("history") or {}).items()}
        max_pages = max(1, min(100, int(self.config.get("history_max_pages") or 10)))
        if stream == "releases":
            targets = cursor.get("targets")
            if targets is None:
                targets = await self._release_targets(_copy_state({}))
            queries = [(repo, f"{API}/repos/{repo}/releases", {"per_page": RELEASES_PER_PAGE}) for repo in targets]
        else:
            targets = []
            queries = [(f"{kind}:{owner}", f"{API}/{kind}/{owner}/repos",
                        {"per_page": REPOS_PER_PAGE, "sort": "created", "direction": "desc", **({"type": "public"} if kind == "orgs" else {})})
                       for kind, owners in (("orgs", self.config.get("orgs")), ("users", self.config.get("users")))
                       for owner in as_list(owners)]
            queries += [(repo, f"{API}/repos/{repo}", {}) for repo in as_list(self.config.get("repos"))]
        def state():
            return {"history": history, "targets": targets}
        def stats():
            missing = [key for key, _, _ in queries if not history.get(key, {}).get("complete")]
            return {"window_since": since.isoformat(), "window_end": self.ctx.window_end.isoformat(),
                    "window_covered": not missing and bool(queries), "window_uncovered": missing,
                    "subjects": history, "scope": "selected repositories; current descriptions/metrics",
                    "repository_discovery_limit_per_owner": int(self.config.get("max_repos_per_org") or 20)
                        if stream == "releases" else None}
        for key, url, query in queries:
            prior = history.get(key, {})
            if prior.get("complete"):
                continue
            page = int(prior.get("next_page", 1))
            for _ in range(max_pages):
                singleton = not query
                params = {**query, "page": page} if query else None
                res = await self.ctx.http.get(url, params=params, headers=self._headers())
                data = res.json()
                data = [data] if singleton and isinstance(data, dict) else data
                if not isinstance(data, list):
                    raise ConnectorError("Unexpected GitHub history response", ErrorClass.INVALID)
                records = []
                dates = []
                for row in data:
                    when = parse_datetime((row.get("published_at") or row.get("created_at")) if stream == "releases" else row.get("created_at"))
                    if when:
                        dates.append(when)
                    if not when or not since <= when < self.ctx.window_end:
                        continue
                    if stream == "releases":
                        if row.get("draft"):
                            continue
                        records.append(RawRecord(stream=stream, external_id=f"{key}@{row.get('tag_name') or row.get('id')}",
                            payload={"repo": key, "id": row.get("id"), "tag_name": row.get("tag_name"),
                                "name": row.get("name"), "body": row.get("body"), "html_url": row.get("html_url"),
                                "published_at": when.isoformat(), "prerelease": bool(row.get("prerelease")),
                                "author": (row.get("author") or {}).get("login")}))
                    else:
                        records.append(RawRecord(stream=stream, external_id=row["full_name"],
                            payload={"kind": "repo", "repo": _repo_fields(row)}))
                # Repositories are ordered by creation time. Releases can be published out of order.
                reached = stream == "repos" and bool(dates) and min(dates) < since
                complete = singleton or 'rel="next"' not in res.headers.get("link", "") or reached
                history[key] = {"next_page": page + 1, "complete": complete,
                                "count": int(prior.get("count", 0)) + len(data), "pages": page}
                prior = history[key]
                yield ChangeBatch(records=records, cursor=state(), stats=stats())
                if complete:
                    break
                page += 1
        yield ChangeBatch(records=[], cursor=state(), stats=stats())

    # -- normalize --------------------------------------------------------
    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        if record.stream == "profiles":
            prof = p.get("profile") or {}
            login = prof.get("login")
            links = {
                "github": login,
                "github_id": prof.get("id"),
                "x": prof.get("twitter_username"),
                "blog": prof.get("blog") or None,
                "email": prof.get("email"),
            }
            meta = {**prof, "links": {k: v for k, v in links.items() if v}}
            if p.get("kind") == "profile_change":
                changed = sorted((p.get("changes") or {}).keys())
                return [
                    Item(
                        kind="profile_change",
                        external_id=record.external_id,
                        title=f"GitHub @{login} changed {', '.join(changed)}",
                        url=prof.get("html_url"),
                        text="\n".join(
                            f"{f}: {v.get('before')!r} -> {v.get('after')!r}" for f, v in (p.get("changes") or {}).items()
                        ),
                        authors=[login] if login else [],
                        published_at=parse_datetime(p.get("detected_at")),
                        meta={**meta, "platform": "github", "changed_fields": changed, "changes": p.get("changes")},
                    )
                ]
            return [
                Item(
                    kind="github_profile",
                    external_id=record.external_id,
                    title=f"GitHub @{login}" + (f" ({prof.get('name')})" if prof.get("name") else ""),
                    url=prof.get("html_url"),
                    text=prof.get("bio"),
                    authors=[login] if login else [],
                    published_at=parse_datetime(prof.get("created_at")),
                    meta={**meta, "platform": "github"},
                )
            ]
        if record.stream == "contributors":
            top = p.get("contributors") or []
            return [
                Item(
                    kind="contributor_stats",
                    external_id=record.external_id,
                    title=f"{p.get('repo')} top contributors ({p.get('window_days')}d) {p.get('date')}",
                    url=f"https://github.com/{p.get('repo')}/graphs/contributors",
                    text=", ".join(f"{a['login']} ({a['commits']})" for a in top[:20]) or None,
                    authors=[a["login"] for a in top[:20]],
                    published_at=parse_datetime(p.get("date")),
                    meta={
                        "repo": p.get("repo"),
                        "date": p.get("date"),
                        "window_days": p.get("window_days"),
                        "contributors": top,
                    },
                )
            ]
        if record.stream == "releases":
            return [
                Item(
                    kind="release",
                    external_id=record.external_id,
                    title=f"{p.get('repo')} {p.get('name') or p.get('tag_name')}",
                    url=p.get("html_url"),
                    text=p.get("body"),
                    authors=[p["author"]] if p.get("author") else [],
                    published_at=parse_datetime(p.get("published_at")),
                    meta={
                        "repo": p.get("repo"),
                        "tag_name": p.get("tag_name"),
                        "release_id": p.get("id"),
                        "prerelease": p.get("prerelease"),
                    },
                )
            ]
        repo = p.get("repo") or {}
        stats = {
            "full_name": repo.get("full_name"),
            "owner": repo.get("owner"),
            "stargazers_count": repo.get("stargazers_count"),
            "forks": repo.get("forks"),
            "open_issues": repo.get("open_issues"),
            "watchers": repo.get("watchers"),
            "pushed_at": repo.get("pushed_at"),
            "language": repo.get("language"),
            "topics": repo.get("topics") or [],
        }
        if p.get("kind") == "repo_stats":
            return [
                Item(
                    kind="repo_stats",
                    external_id=record.external_id,
                    title=f"{repo.get('full_name')} stats {p.get('date')}",
                    url=repo.get("html_url"),
                    published_at=parse_datetime(p.get("date")),
                    meta={**stats, "date": p.get("date")},
                )
            ]
        return [
            Item(
                kind="repo",
                external_id=record.external_id,
                title=repo.get("full_name"),
                url=repo.get("html_url"),
                text=repo.get("description"),
                authors=[repo["owner"]] if repo.get("owner") else [],
                published_at=parse_datetime(repo.get("created_at")),
                meta={**stats, "created_at": repo.get("created_at"), "license": repo.get("license"), "fork": repo.get("fork")},
            )
        ]


def _repo_fields(repo: dict[str, Any]) -> dict[str, Any]:
    return {
        "full_name": repo.get("full_name"),
        "owner": (repo.get("owner") or {}).get("login"),
        "description": repo.get("description"),
        "html_url": repo.get("html_url"),
        "created_at": repo.get("created_at"),
        "pushed_at": repo.get("pushed_at"),
        "stargazers_count": repo.get("stargazers_count"),
        "forks": repo.get("forks_count", repo.get("forks")),
        "open_issues": repo.get("open_issues_count"),
        "watchers": repo.get("subscribers_count", repo.get("watchers_count")),
        "language": repo.get("language"),
        "topics": repo.get("topics") or [],
        "license": (repo.get("license") or {}).get("spdx_id"),
        "fork": bool(repo.get("fork")),
        "archived": bool(repo.get("archived")),
    }
