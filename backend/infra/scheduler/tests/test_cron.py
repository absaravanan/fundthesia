from datetime import datetime, timedelta, timezone

import pytest

from infra.scheduler.cron import CronError, fires_between, next_fire, normalize_cron, plan_fires

UTC = timezone.utc


def dt(*args):
    return datetime(*args, tzinfo=UTC)


def test_normalize_presets_and_invalid():
    assert normalize_cron("@hourly") == "0 * * * *"
    with pytest.raises(CronError):
        normalize_cron("not a cron")


def test_next_fire_respects_timezone_and_dst():
    # 09:00 Berlin is 08:00 UTC in winter, 07:00 UTC in summer.
    assert next_fire("0 9 * * *", "Europe/Berlin", dt(2026, 11, 12, 0, 0)) == dt(2026, 11, 12, 8, 0)
    assert next_fire("0 9 * * *", "Europe/Berlin", dt(2026, 7, 1, 0, 0)) == dt(2026, 7, 1, 7, 0)


def test_fires_between_is_half_open_and_capped():
    fires = fires_between("*/15 * * * *", "UTC", dt(2026, 1, 1, 0, 0), dt(2026, 1, 1, 1, 0))
    assert fires[0] == dt(2026, 1, 1, 0, 15) and fires[-1] == dt(2026, 1, 1, 1, 0)
    capped = fires_between("* * * * *", "UTC", dt(2026, 1, 1), dt(2026, 1, 2), limit=10)
    assert len(capped) == 10 and capped[-1] == dt(2026, 1, 2)


def test_plan_on_time_fire():
    plan = plan_fires(
        cron="0 * * * *", tz="UTC", catchup="skip",
        last_fire_at=dt(2026, 1, 1, 9, 0), anchor=dt(2026, 1, 1), now=dt(2026, 1, 1, 10, 0, 30),
    )
    assert plan.fires == [(dt(2026, 1, 1, 10, 0), "cron")]
    assert plan.next_run_at == dt(2026, 1, 1, 11, 0)


def test_plan_catchup_policies_after_outage():
    kwargs = dict(cron="0 * * * *", tz="UTC", last_fire_at=dt(2026, 1, 1, 5, 0),
                  anchor=dt(2026, 1, 1), now=dt(2026, 1, 1, 9, 30))
    skip = plan_fires(catchup="skip", **kwargs)
    assert skip.fires == [] and len(skip.skipped) == 4
    once = plan_fires(catchup="once", **kwargs)
    assert once.fires == [(dt(2026, 1, 1, 9, 0), "catchup")]
    allp = plan_fires(catchup="all", **kwargs)
    assert [f for f, _ in allp.fires] == [dt(2026, 1, 1, h, 0) for h in (6, 7, 8, 9)]
    assert all(t == "catchup" for _, t in allp.fires)
    assert allp.last_fire_at == dt(2026, 1, 1, 9, 0)


def test_new_schedule_does_not_fire_for_the_past():
    plan = plan_fires(cron="0 * * * *", tz="UTC", catchup="all", last_fire_at=None,
                      anchor=dt(2026, 1, 1, 9, 10), now=dt(2026, 1, 1, 9, 20))
    assert plan.fires == [] and plan.next_run_at == dt(2026, 1, 1, 10, 0)


def test_no_double_fire_on_repeated_tick():
    first = plan_fires(cron="*/5 * * * *", tz="UTC", catchup="once", last_fire_at=None,
                       anchor=dt(2026, 1, 1, 0, 0), now=dt(2026, 1, 1, 0, 5, 10))
    assert len(first.fires) == 1
    second = plan_fires(cron="*/5 * * * *", tz="UTC", catchup="once", last_fire_at=first.last_fire_at,
                        anchor=dt(2026, 1, 1, 0, 0), now=dt(2026, 1, 1, 0, 5, 50))
    assert second.fires == []
    assert first.next_run_at - first.last_fire_at == timedelta(minutes=5)
