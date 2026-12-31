from datetime import datetime, timezone

from infra.connectors.base import MemorySnapshots
from infra.connectors.sources.job_board import JobBoardConnector, normalize_postings
from infra.connectors.testing import collect, make_connector, mock_transport

GH = "https://boards-api.greenhouse.io/v1/boards/lab/jobs"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board/other"
LEVER = "https://api.lever.co/v0/postings/third"
DAY1 = datetime(2026, 11, 11, 6, tzinfo=timezone.utc)
DAY2 = datetime(2026, 11, 12, 6, tzinfo=timezone.utc)

CONFIG = {"boards": [{"provider": "greenhouse", "board": "lab", "label": "Lab"}]}


def gh(ids: list[int]) -> dict:
    return {
        "jobs": [
            {
                "id": i,
                "title": f"Research Engineer {i}",
                "absolute_url": f"https://job-boards.greenhouse.io/lab/jobs/{i}",
                "location": {"name": "San Francisco, CA"},
                "updated_at": "2026-11-01T10:00:00-04:00",
                "departments": [{"name": "Research"}],
            }
            for i in ids
        ]
    }


async def test_job_board_baseline_then_diff():
    snaps = MemorySnapshots()
    conn = make_connector(JobBoardConnector, CONFIG, transport=mock_transport({GH: gh([1, 2])}), snapshots=snaps, now=DAY1)
    batches, items, cursor = await collect(conn, "postings")
    assert [i.kind for i in items] == ["job_posted", "job_posted"]
    assert all(i.meta["baseline"] for i in items)
    assert items[0].external_id == "greenhouse:lab:1:posted"
    assert items[0].meta["open_roles"] == 2
    assert cursor["boards"]["greenhouse:lab"]["open_roles"] == 2
    assert set(snaps.data[("postings", "greenhouse:lab")]) == {"1", "2"}

    conn2 = make_connector(JobBoardConnector, CONFIG, transport=mock_transport({GH: gh([2, 3, 4])}), snapshots=snaps, now=DAY2)
    _, items2, cursor2 = await collect(conn2, "postings", cursor=cursor)
    ids = sorted(i.external_id for i in items2)
    assert ids == ["greenhouse:lab:1:removed:2026-11-12", "greenhouse:lab:3:posted", "greenhouse:lab:4:posted"]
    assert not any(i.meta["baseline"] for i in items2)
    removed = next(i for i in items2 if i.kind == "job_removed")
    assert removed.meta["open_roles"] == 3 and removed.meta["previous_open_roles"] == 2
    assert removed.published_at == DAY2
    assert cursor2["boards"]["greenhouse:lab"]["open_roles"] == 3

    # Unchanged board: no records, snapshot still refreshed.
    conn3 = make_connector(JobBoardConnector, CONFIG, transport=mock_transport({GH: gh([2, 3, 4])}), snapshots=snaps, now=DAY2)
    batches3, items3, _ = await collect(conn3, "postings", cursor=cursor2)
    assert items3 == [] and len(batches3[0].snapshots) == 1


async def test_job_board_normalize_meta():
    conn = make_connector(JobBoardConnector, CONFIG, transport=mock_transport({GH: gh([7])}), now=DAY1)
    _, items, _ = await collect(conn, "postings")
    item = items[0]
    assert item.title == "Lab: Research Engineer 7 (posted)"
    assert item.url == "https://job-boards.greenhouse.io/lab/jobs/7"
    assert item.published_at == datetime(2026, 11, 1, 14, tzinfo=timezone.utc)
    for key in ("provider", "board", "label", "department", "team", "location", "open_roles"):
        assert key in item.meta
    assert item.meta["provider"] == "greenhouse" and item.meta["department"] == "Research"
    assert item.meta["location"] == "San Francisco, CA"


async def test_job_board_all_providers():
    ashby = {
        "jobs": [
            {
                "id": "a-1",
                "title": "Member of Technical Staff",
                "jobUrl": "https://jobs.ashbyhq.com/other/a-1",
                "location": "London",
                "department": "Engineering",
                "team": "Inference",
                "publishedAt": "2026-11-05T12:00:00.000+00:00",
                "employmentType": "FullTime",
            }
        ]
    }
    lever = [
        {
            "id": "l-1",
            "text": "Product Manager",
            "hostedUrl": "https://jobs.lever.co/third/l-1",
            "categories": {"location": "Paris", "team": "Product", "department": "Product"},
            "createdAt": 1762300800000,
        }
    ]
    config = {
        "boards": [
            {"provider": "ashby", "board": "other", "label": "Other"},
            {"provider": "lever", "board": "third", "label": "Third"},
        ]
    }
    conn = make_connector(JobBoardConnector, config, transport=mock_transport({ASHBY: ashby, LEVER: lever}), now=DAY1)
    batches, items, _ = await collect(conn, "postings")
    assert len(batches) == 2
    a, l = items
    assert a.external_id == "ashby:other:a-1:posted" and a.meta["team"] == "Inference" and a.meta["location"] == "London"
    assert l.external_id == "lever:third:l-1:posted" and l.meta["department"] == "Product"
    assert l.published_at == datetime(2025, 11, 5, tzinfo=timezone.utc)


def test_normalize_postings_common_shape():
    keys = {"id", "title", "url", "location", "department", "team", "posted_at"}
    assert keys <= set(normalize_postings("greenhouse", gh([1]))[0])
