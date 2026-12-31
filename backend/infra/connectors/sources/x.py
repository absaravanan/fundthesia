"""X (Twitter) API v2: watched-account timelines with a hard monthly read budget.

X is the most expensive source (pay-per-use, billed per post read), so the
connector is built around budget control:

* live sync: a user seen for the first time gets one ``max_results=5`` page
  and from then on only ``since_id`` deltas
* explicit fixed-window historical runs paginate account timelines or permitted full-archive search,
  with isolated resume cursors and shared paid-read accounting
* reads are counted per calendar month in the cursor; a request that could
  push the month over ``monthly_read_cap`` raises ``BudgetExceeded`` after the
  batches already read have been yielded
* user ids are cached in the cursor; bios are re-read weekly and a changed
  name/description becomes a ``profile_change`` item (talent-move signal)
* with a backfill window (``since``) a first read asks only for posts after
  ``since`` (``start_time``), drops anything older, and reports
  ``window_covered: false`` when one page did not reach back to ``since``
* optional narrow search (off unless ``queries`` is set): one
  ``/2/tweets/search/recent`` page per query per run (last 7 days only), counted
  against the same monthly read cap as timelines
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from typing import Any

from infra.connectors.base import (
    BudgetExceeded,
    Category,
    ChangeBatch,
    CheckResult,
    ConnectorSpec,
    Item,
    NotConfigured,
    RateLimit,
    RawRecord,
    SourceConnector,
    StreamSpec,
    WindowCoverage,
    as_list,
    parse_datetime,
    stable_hash,
)
from infra.connectors.registry import register

logger = logging.getLogger(__name__)

API = "https://api.x.com/2"
USER_FIELDS = "description,public_metrics,name"
TWEET_FIELDS = "created_at,public_metrics,entities,referenced_tweets,conversation_id"
FIRST_RUN_MAX_RESULTS = 5  # X's minimum page size; establishes since_id without backfill
PROFILE_REFRESH = timedelta(days=7)
LOOKUP_CHUNK = 100  # /2/users/by accepts up to 100 usernames
SEARCH_WINDOW = timedelta(days=7)  # recent search covers the last 7 days only
SEARCH_EDGE = timedelta(minutes=1)  # start_time must be strictly inside that window


def _x_time(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _queries(value: Any) -> list[dict[str, str]]:
    """``[{name, query}]`` (a bare string is its own name), deduplicated by query text."""
    if isinstance(value, str):
        value = value.splitlines()
    out: dict[str, dict[str, str]] = {}
    for q in as_list(value):
        if isinstance(q, dict):
            text = str(q.get("query") or "").strip()
            name = str(q.get("name") or text).strip()
        else:
            text = name = str(q or "").strip()
        if text and text not in out:
            out[text] = {"name": name or text, "query": text}
    return list(out.values())


def _clean_username(value: str) -> str:
    return value.strip().lstrip("@").lower()


@register
class XConnector(SourceConnector):
    spec = ConnectorSpec(
        type="x",
        name="X (Twitter) API v2",
        category=Category.SOURCE,
        description=(
            "Timelines of watched X accounts via the paid API v2. Incremental by since_id; explicit bounded history, "
            "hard monthly read cap. Weekly bio refresh emits profile changes. Optional narrow recent search "
            "(off unless queries are set) shares the same read cap."
        ),
        config_schema={
            "type": "object",
            "required": ["bearer_token", "usernames"],
            "properties": {
                "bearer_token": {
                    "type": "string",
                    "title": "Bearer token",
                    "description": "App-only bearer token from the X developer portal (pay-per-use project).",
                    "secret": True,
                },
                "usernames": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Usernames",
                    "description": "Accounts to watch, without @ (around 20). Every post read is billed.",
                    "default": [],
                },
                "exclude": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["replies", "retweets"]},
                    "title": "Exclude",
                    "description": "Timeline types to skip. Excluding replies and retweets saves reads.",
                    "default": ["replies", "retweets"],
                },
                "max_results": {
                    "type": "integer",
                    "minimum": 5,
                    "maximum": 100,
                    "title": "Max posts per request",
                    "description": "Page size per user per run (5-100). Also the budget reserved per request.",
                    "default": 10,
                },
                "monthly_read_cap": {
                    "type": "integer",
                    "minimum": 0,
                    "title": "Monthly read cap (posts)",
                    "description": "Hard cap on posts + user lookups read per calendar month (UTC). Sync stops when hit.",
                    "default": 5000,
                },
                "cost_per_read_usd": {
                    "type": "number",
                    "minimum": 0,
                    "title": "Cost per read (USD)",
                    "description": "Used only to estimate spend in the cursor. Unverified; check your X billing page.",
                    "default": 0.005,
                },
                "queries": {
                    "type": "array",
                    "title": "Narrow searches (opt-in, billed)",
                    "description": (
                        "Off when empty. Each query runs one /2/tweets/search/recent page per sync (last 7 days only), "
                        "e.g. an exact model ID to check how far it has spread. Every post (and expanded author) "
                        "returned is billed and counts against the monthly read cap."
                    ),
                    "items": {
                        "type": "object",
                        "required": ["query"],
                        "properties": {
                            "name": {"type": "string", "title": "Name"},
                            "query": {"type": "string", "title": "X search query"},
                        },
                    },
                    "default": [],
                },
                "search_max_results": {
                    "type": "integer",
                    "minimum": 10,
                    "maximum": 100,
                    "title": "Max posts per search",
                    "description": "Page size per query per run (10-100). Twice this is reserved against the cap (posts + authors).",
                    "default": 10,
                },
                "backfill": {
                    "type": "boolean",

                    "title": "Backfill",
                    "description": (
                        "Historical collection is enabled by the fixed-window historical command. Normal live sync remains incremental."
                    ),
                    "default": False,
                },
                "history_mode": {"type": "string", "enum": ["timeline", "archive"], "default": "timeline",
                    "description": "Timeline history or full-archive search (requires endpoint access)."},
                "history_max_pages": {"type": "integer", "minimum": 1, "maximum": 100, "default": 10},
                "history_page_size": {"type": "integer", "minimum": 10, "maximum": 100, "default": 10},
            },
        },
        streams=(
            StreamSpec(
                name="timelines",
                description="Posts from watched accounts, profile changes and opt-in narrow searches",
                cursor_field="since_id",
                item_kind="tweet",
            ),
        ),
        auth="bearer",
        cursor="since_id",
        default_cron="0 */2 * * *",
        rate_limit=RateLimit(1, 1, "A", "Per-endpoint 15-min windows apply; budget, not rate, is the binding limit"),
        cost="paid",
        docs_url="https://docs.x.com/x-api/introduction",
        status="beta",
        supports_backfill=True,
        icon="x",
    )

    # -- helpers ----------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        token = self.secrets.get("bearer_token") or ""
        if not token:
            raise NotConfigured("X bearer_token is not set", field="bearer_token")
        return {"Authorization": f"Bearer {token}"}

    def _cap(self) -> int:
        return int(self.config.get("monthly_read_cap", 5000))

    def _usage(self, cursor: dict[str, Any]) -> dict[str, Any]:
        month = self.ctx.now.strftime("%Y-%m")
        usage = dict(cursor.get("usage") or {})
        if usage.get("month") != month:
            usage = {"month": month, "reads": 0}
        return usage

    def _reserve(self, usage: dict[str, Any], n: int) -> None:
        cap = self._cap()
        if int(usage.get("reads", 0)) + n > cap:
            raise BudgetExceeded(
                f"X monthly read cap reached: {usage.get('reads', 0)} + {n} > {cap} for {usage.get('month')}"
            )

    def _spend(self, usage: dict[str, Any], n: int) -> None:
        usage["reads"] = int(usage.get("reads", 0)) + n
        usage["est_cost_usd"] = round(usage["reads"] * float(self.config.get("cost_per_read_usd", 0.005)), 4)

    async def _lookup(self, usernames: list[str], usage: dict[str, Any]) -> list[dict[str, Any]]:
        users: list[dict[str, Any]] = []
        for i in range(0, len(usernames), LOOKUP_CHUNK):
            chunk = usernames[i : i + LOOKUP_CHUNK]
            self._reserve(usage, len(chunk))
            body = await self.ctx.http.get_json(
                f"{API}/users/by",
                params={"usernames": ",".join(chunk), "user.fields": USER_FIELDS},
                headers=self._headers(),
            )
            data = (body or {}).get("data") or []
            self._spend(usage, len(data))
            for err in (body or {}).get("errors") or []:
                logger.warning("X user lookup: %s", err.get("detail") or err)
            users.extend(data)
        return users

    # -- lifecycle --------------------------------------------------------
    async def check(self) -> CheckResult:
        """Resolve one username only, so a connection test costs a single read."""
        names = [_clean_username(u) for u in as_list(self.config.get("usernames")) if u.strip()]
        if not names:
            return CheckResult(ok=False, message="No usernames configured")
        body = await self.ctx.http.get_json(
            f"{API}/users/by", params={"usernames": names[0], "user.fields": USER_FIELDS}, headers=self._headers()
        )
        data = (body or {}).get("data") or []
        if not data:
            return CheckResult(ok=False, message=f"User @{names[0]} not found", details=body or {})
        return CheckResult(ok=True, message=f"Resolved @{data[0].get('username')}", details={"reads": 1})

    async def list_changes(
        self, stream: str, *, since: datetime | None, cursor: dict[str, Any]
    ) -> AsyncIterator[ChangeBatch]:
        if self.ctx.historical_scope:
            async for batch in self._history(stream, since=since, cursor=cursor):
                yield batch
            return
        usernames = [_clean_username(u) for u in as_list(self.config.get("usernames")) if str(u).strip()]
        users: dict[str, Any] = {k: dict(v) for k, v in (cursor.get("user_ids") or {}).items()}
        since_ids: dict[str, Any] = dict(cursor.get("since_ids") or {})
        usage = self._usage(cursor)
        now = self.ctx.now
        max_results = max(5, min(100, int(self.config.get("max_results") or 10)))
        exclude = ",".join(as_list(self.config.get("exclude", ["replies", "retweets"])))
        search_since: dict[str, Any] = dict(cursor.get("search_since_ids") or {})
        cov = WindowCoverage(since)

        def state() -> dict[str, Any]:
            out = {"user_ids": users, "since_ids": since_ids, "usage": dict(usage)}
            if search_since:
                out["search_since_ids"] = search_since
            return out

        # 1. Resolve new usernames and refresh stale bios (weekly).
        stale = []
        for name in usernames:
            cached = users.get(name)
            refreshed = parse_datetime(cached.get("refreshed_at")) if cached else None
            if not cached or not refreshed or now - refreshed >= PROFILE_REFRESH:
                stale.append(name)
        if stale:
            profile_records: list[RawRecord] = []
            for user in await self._lookup(stale, usage):
                name = _clean_username(user.get("username") or "")
                old = users.get(name)
                if old and (old.get("description") != user.get("description") or old.get("name") != user.get("name")):
                    change_key = stable_hash([user.get("name"), user.get("description")])[:16]
                    profile_records.append(
                        RawRecord(
                            stream=stream,
                            external_id=f"profile:{user['id']}:{change_key}",
                            payload={
                                "type": "profile_change",
                                "user_id": user["id"],
                                "username": user.get("username"),
                                "old": {"name": old.get("name"), "description": old.get("description")},
                                "new": {"name": user.get("name"), "description": user.get("description")},
                                "public_metrics": user.get("public_metrics") or {},
                                "detected_at": now.isoformat(),
                            },
                        )
                    )
                users[name] = {
                    "id": user["id"],
                    "username": user.get("username"),
                    "name": user.get("name"),
                    "description": user.get("description"),
                    "refreshed_at": now.isoformat(),
                }
            yield ChangeBatch(records=profile_records, cursor=state(), stats=cov.stats())

        # 2. Timelines: since_id deltas, first run is 5 posts and no backfill.
        for name in usernames:
            user = users.get(name)
            if not user:
                continue  # unknown / suspended account; lookup already logged it
            since_id = since_ids.get(user["id"])
            page_size = max_results if since_id else FIRST_RUN_MAX_RESULTS
            self._reserve(usage, page_size)
            params: dict[str, Any] = {"max_results": page_size, "tweet.fields": TWEET_FIELDS}
            if exclude:
                params["exclude"] = exclude
            if since_id:
                params["since_id"] = since_id
            elif since is not None:
                params["start_time"] = _x_time(since)  # do not pay for posts before the window
            body = await self.ctx.http.get_json(
                f"{API}/users/{user['id']}/tweets", params=params, headers=self._headers()
            )
            data = (body or {}).get("data") or []
            meta = (body or {}).get("meta") or {}
            self._spend(usage, len(data))
            if since_id and meta.get("next_token"):
                # More new posts than one page; we keep the budget and accept the gap.
                logger.info("X @%s: more than %s new posts since %s, older ones skipped", name, page_size, since_id)
            more = bool(meta.get("next_token")) or len(data) >= page_size
            cov.observe(f"@{name}", (parse_datetime(t.get("created_at")) for t in data), more=more)
            records = [
                RawRecord(
                    stream=stream,
                    external_id=str(t["id"]),
                    payload={"type": "tweet", **t, "username": user.get("username") or name, "user_id": user["id"]},
                )
                for t in data
                if t.get("id") and cov.in_window(parse_datetime(t.get("created_at")))
            ]
            newest = meta.get("newest_id") or (max((int(t["id"]) for t in data), default=None) if data else None)
            if newest and (not since_id or int(newest) > int(since_id)):
                since_ids[user["id"]] = str(newest)
            yield ChangeBatch(records=records, cursor=state(), stats=cov.stats())

        # 3. Opt-in narrow search: one capped page per query, same budget as timelines.
        queries = _queries(self.config.get("queries"))
        if not queries:
            return
        search_size = max(10, min(100, int(self.config.get("search_max_results") or 10)))
        earliest = now - SEARCH_WINDOW + SEARCH_EDGE
        for q in queries:
            key = stable_hash(q["query"])[:16]
            prior = search_since.get(key) or {}
            since_id = prior.get("since_id")
            set_at = parse_datetime(prior.get("at"))
            if since_id and (set_at is None or set_at < earliest):
                since_id = None  # an id older than the 7-day search window is rejected; restart from the edge
            # Posts plus their expanded authors may both be billed: reserve for both.
            self._reserve(usage, search_size * 2)
            params = {
                "query": q["query"],
                "max_results": search_size,
                "tweet.fields": TWEET_FIELDS + ",author_id",
                "expansions": "author_id",
                "user.fields": "username",
            }
            if since_id:
                params["since_id"] = since_id
            elif since is not None:
                params["start_time"] = _x_time(max(since, earliest))
                if since < earliest:
                    cov.mark_uncovered(f"search:{q['name']}")  # recent search cannot reach past 7 days
            body = await self.ctx.http.get_json(f"{API}/tweets/search/recent", params=params, headers=self._headers())
            data = (body or {}).get("data") or []
            meta = (body or {}).get("meta") or {}
            authors = {str(u.get("id")): u for u in ((body or {}).get("includes") or {}).get("users") or []}
            self._spend(usage, len(data) + len(authors))
            cov.observe(
                f"search:{q['name']}",
                (parse_datetime(t.get("created_at")) for t in data),
                more=bool(meta.get("next_token")),
            )
            records = []
            for t in data:
                if not t.get("id") or not cov.in_window(parse_datetime(t.get("created_at"))):
                    continue
                author = authors.get(str(t.get("author_id"))) or {}
                records.append(
                    RawRecord(
                        stream=stream,
                        external_id=str(t["id"]),
                        payload={
                            "type": "tweet",
                            **t,
                            "username": author.get("username"),
                            "user_id": t.get("author_id"),
                            "search": {"name": q["name"], "query": q["query"]},
                        },
                    )
                )
            newest = meta.get("newest_id") or (max((int(t["id"]) for t in data if t.get("id")), default=None))
            if newest and (not since_id or int(newest) > int(since_id)):
                search_since[key] = {"name": q["name"], "since_id": str(newest), "at": now.isoformat()}
            yield ChangeBatch(records=records, cursor=state(), stats=cov.stats())

    async def _history(self, stream: str, *, since: datetime | None, cursor: dict[str, Any]) -> AsyncIterator[ChangeBatch]:
        """Bounded historical pagination. Runtime persists this in a separate dataset cursor.

        Profiles are lookup context captured now, never reconstructed historical profile-change signals.
        Timeline exhaustion can still be API-limited; full archive mode is explicit, never an automatic paid fallback.
        """
        end = self.ctx.window_end
        if since is None or end is None:
            raise ValueError("X history needs fixed start and end")
        names = list(dict.fromkeys(_clean_username(str(u)) for u in as_list(self.config.get("usernames")) if str(u).strip()))
        users = dict(cursor.get("user_ids") or {})
        history = {k: dict(v) for k, v in (cursor.get("history") or {}).items()}
        usage = self._usage(cursor)
        mode = self.config.get("history_mode", "timeline")
        page_size = max(10, min(100, int(self.config.get("history_page_size") or 10)))
        max_pages = max(1, min(100, int(self.config.get("history_max_pages") or 10)))

        def state():
            return {"user_ids": users, "history": history, "usage": dict(usage),
                    "window": {"start": _x_time(since), "end": _x_time(end)}, "mode": mode}

        def stats():
            incomplete = [name for name in names if not history.get(name, {}).get("complete")]
            if _queries(self.config.get("queries")):
                incomplete.append("configured_search_queries_require_separate_archive_collection")
            if not names:
                incomplete.append("no_timeline_subjects")
            oldest = [r["oldest"] for r in history.values() if r.get("oldest")]
            return {"window_since": since.isoformat(), "window_end": end.isoformat(),
                    "window_covered": not incomplete, "window_uncovered": incomplete,
                    "subjects": history, "oldest_seen_at": min(oldest) if oldest else None,
                    "history_mode": mode, "coverage_limit": "Configured account posts only; timeline API retention can limit history; public deletions are unavailable.",
                    "history_resumable": any(r.get("next_token") for r in history.values())}

        missing = [n for n in names if n not in users]
        if missing:
            for user in await self._lookup(missing, usage):
                users[_clean_username(user["username"])] = {"id": user["id"], "username": user["username"]}
            for name in missing:
                if name not in users:
                    history[name] = {"complete": False, "reason": "account_unavailable"}
            yield ChangeBatch(records=[], cursor=state(), stats=stats())
        for name in names:
            if name not in users:
                continue
            old = history.get(name, {})
            if old.get("complete") or old.get("reason") == "timeline_api_limit":
                continue
            for page in range(max_pages):
                self._reserve(usage, page_size)
                params = {"max_results": page_size, "start_time": _x_time(since), "end_time": _x_time(end),
                          "tweet.fields": TWEET_FIELDS + ",author_id"}
                if mode == "archive":
                    excluded = as_list(self.config.get("exclude", ["replies", "retweets"]))
                    params["query"] = " ".join([f"from:{name}", *("-is:reply" for x in excluded if x == "replies"),
                                                  *("-is:retweet" for x in excluded if x == "retweets")])
                    endpoint = f"{API}/tweets/search/all"
                    token_key = "next_token"
                else:
                    endpoint = f"{API}/users/{users[name]['id']}/tweets"
                    token_key = "pagination_token"
                    excluded = ",".join(as_list(self.config.get("exclude", ["replies", "retweets"])))
                    if excluded:
                        params["exclude"] = excluded
                if old.get("next_token"):
                    params[token_key] = old["next_token"]
                body = await self.ctx.http.get_json(endpoint, params=params, headers=self._headers())
                data, meta = (body or {}).get("data") or [], (body or {}).get("meta") or {}
                self._spend(usage, len(data))
                token = meta.get("next_token")
                dates = [t["created_at"] for t in data if t.get("created_at")]
                if old.get("oldest"):
                    dates.append(old["oldest"])
                count = int(old.get("count", 0)) + len(data)
                limited = mode == "timeline" and not token and count >= 3200
                errors = (body or {}).get("errors") or []
                old = {"next_token": token, "count": count, "pages": int(old.get("pages", 0)) + 1,
                       "oldest": min(dates) if dates else None, "complete": not token and not limited and not errors,
                       "errors": [{k: str(e[k])[:300] for k in ("title", "detail", "type") if k in e} for e in errors],
                       "reason": "timeline_api_limit" if limited else "response_errors" if errors else
                                 "page_cap" if token and page == max_pages - 1 else "more_pages" if token else "exhausted"}
                history[name] = old
                records = [RawRecord(stream=stream, external_id=str(t["id"]), payload={"type": "tweet", **t,
                            "username": name, "user_id": users[name]["id"], "historical": True})
                           for t in data if t.get("id")]
                yield ChangeBatch(records=records, cursor=state(), stats=stats())
                if not token or errors:
                    break
        # Completed resume with zero additional reads still reports known coverage.
        yield ChangeBatch(records=[], cursor=state(), stats=stats())

    def normalize(self, record: RawRecord) -> list[Item]:
        p = record.payload
        if p.get("type") == "profile_change":
            new, old = p.get("new") or {}, p.get("old") or {}
            return [
                Item(
                    kind="profile_change",
                    external_id=record.external_id,
                    title=f"@{p.get('username')} updated their profile",
                    url=f"https://x.com/{p.get('username')}",
                    text=new.get("description"),
                    authors=[p.get("username")] if p.get("username") else [],
                    published_at=parse_datetime(p.get("detected_at")),
                    meta={
                        "username": p.get("username"),
                        "user_id": p.get("user_id"),
                        "old": old,
                        "new": new,
                        "public_metrics": p.get("public_metrics") or {},
                    },
                )
            ]
        username = p.get("username")
        search = p.get("search") or {}
        return [
            Item(
                kind="tweet",
                external_id=record.external_id,
                title=None,
                url=f"https://x.com/{username or 'i/web'}/status/{p.get('id')}",
                text=p.get("text"),
                authors=[username] if username else [],
                published_at=parse_datetime(p.get("created_at")),
                meta={
                    "username": username,
                    "user_id": p.get("user_id"),
                    "public_metrics": p.get("public_metrics") or {},
                    "conversation_id": p.get("conversation_id"),
                    "referenced_tweets": p.get("referenced_tweets") or [],
                    "urls": [u.get("expanded_url") for u in (p.get("entities") or {}).get("urls", []) if u.get("expanded_url")],
                    **({"search_query": search.get("query"), "search_name": search.get("name")} if search else {}),
                },
            )
        ]
