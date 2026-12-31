"""Cron maths for Scheduler v2 (pure functions, timezone-aware).

Fire times are computed in the schedule's timezone (so "0 9 * * *" means
09:00 local, DST included) and stored as aware UTC datetimes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

CATCHUP_POLICIES = ("skip", "once", "all")
# A fire counts as "on time" when the tick sees it within this window.
ON_TIME_GRACE = timedelta(minutes=5)
MAX_CATCHUP_FIRES = 100

PRESETS = {
    "@every_15m": "*/15 * * * *",
    "@every_30m": "*/30 * * * *",
    "@hourly": "0 * * * *",
    "@every_6h": "0 */6 * * *",
    "@daily": "0 0 * * *",
    "@weekly": "0 0 * * 1",
    "@monthly": "0 0 1 * *",
}


class CronError(ValueError):
    pass


def resolve_tz(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise CronError(f"Unknown timezone '{name}'") from exc


def normalize_cron(expr: str) -> str:
    expr = (expr or "").strip()
    expr = PRESETS.get(expr, expr)
    if not croniter.is_valid(expr):
        raise CronError(f"Invalid cron expression '{expr}'")
    if len(expr.split()) not in (5, 6):
        raise CronError("Cron must have 5 fields (minute hour day month weekday) or 6 with seconds")
    return expr


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def next_fire(expr: str, tz: str | None, after: datetime) -> datetime:
    """First fire strictly after ``after`` (aware UTC result)."""
    zone = resolve_tz(tz)
    local = _aware(after).astimezone(zone)
    it = croniter(normalize_cron(expr), local)
    return it.get_next(datetime).astimezone(timezone.utc)


def fires_between(
    expr: str, tz: str | None, start: datetime, end: datetime, limit: int = MAX_CATCHUP_FIRES
) -> list[datetime]:
    """Fire times in (start, end], oldest first, at most ``limit`` (the newest kept)."""
    zone = resolve_tz(tz)
    it = croniter(normalize_cron(expr), _aware(start).astimezone(zone))
    end = _aware(end)
    out: list[datetime] = []
    while True:
        fire = it.get_next(datetime).astimezone(timezone.utc)
        if fire > end:
            break
        out.append(fire)
        if len(out) > limit:
            out.pop(0)
    return out


def describe_upcoming(expr: str, tz: str | None, now: datetime, count: int = 5) -> list[datetime]:
    out: list[datetime] = []
    cur = now
    for _ in range(count):
        cur = next_fire(expr, tz, cur)
        out.append(cur)
    return out


@dataclass
class FirePlan:
    fires: list[tuple[datetime, str]]  # (scheduled_for, trigger: cron | catchup)
    skipped: list[datetime]
    last_fire_at: datetime | None
    next_run_at: datetime


def plan_fires(
    *,
    cron: str,
    tz: str | None,
    catchup: str,
    last_fire_at: datetime | None,
    anchor: datetime,
    now: datetime,
) -> FirePlan:
    """Decide which fire times to enqueue at a tick.

    ``last_fire_at`` is the newest fire already handled; for a new schedule
    pass ``anchor`` (its creation or resume time) instead, so a schedule
    never fires for times before it existed.
    """
    if catchup not in CATCHUP_POLICIES:
        raise CronError(f"catchup must be one of {CATCHUP_POLICIES}")
    now = _aware(now)
    start = _aware(last_fire_at or anchor)
    due = fires_between(cron, tz, start, now)
    nxt = next_fire(cron, tz, now)
    if not due:
        return FirePlan([], [], last_fire_at, nxt)

    latest = due[-1]
    on_time = [f for f in due if now - f <= ON_TIME_GRACE]
    missed = [f for f in due if now - f > ON_TIME_GRACE]

    if catchup == "all":
        fires = [(f, "catchup") for f in missed] + [(f, "cron") for f in on_time]
        skipped: list[datetime] = []
    elif catchup == "once":
        trigger = "cron" if latest in on_time else "catchup"
        fires = [(latest, trigger)]
        skipped = due[:-1]
    else:  # skip
        fires = [(f, "cron") for f in on_time[-1:]]
        skipped = [f for f in due if (f, "cron") not in fires]
    return FirePlan(fires, skipped, latest, nxt)
