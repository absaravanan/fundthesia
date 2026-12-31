from datetime import datetime, timezone

import httpx

from infra.connectors.sources.huggingface import HuggingFaceConnector
from infra.connectors.testing import collect, make_connector, mock_transport

NOW = datetime(2026, 11, 12, 9, 0, tzinfo=timezone.utc)

MODELS = [
    {
        "_id": "a2",
        "id": "deepseek-ai/DeepSeek-V4",
        "modelId": "deepseek-ai/DeepSeek-V4",
        "author": "deepseek-ai",
        "createdAt": "2026-11-11T08:00:00.000Z",
        "lastModified": "2026-11-11T09:00:00.000Z",
        "downloads": 1200,
        "likes": 340,
        "pipeline_tag": "text-generation",
        "library_name": "transformers",
        "tags": ["transformers", "safetensors", "license:mit"],
        "private": False,
    },
    {
        "_id": "a1",
        "id": "deepseek-ai/DeepSeek-R2",
        "author": "deepseek-ai",
        "createdAt": "2026-10-01T08:00:00.000Z",
        "downloads": 90000,
        "likes": 2000,
        "pipeline_tag": "text-generation",
        "tags": ["transformers"],
    },
]

DATASETS = [{"id": "deepseek-ai/math-set", "author": "deepseek-ai", "createdAt": "2026-11-10T00:00:00.000Z", "downloads": 5, "likes": 1, "tags": []}]


def papers(day: str) -> list:
    if day == "2026-11-12":
        return [
            {
                "paper": {
                    "id": "2611.00003",
                    "title": "Paper three",
                    "summary": "We study things.",
                    "authors": [{"_id": "x", "name": "Ada Lovelace", "hidden": False}, {"name": "Alan Turing"}],
                    "publishedAt": "2026-11-11T18:00:00.000Z",
                    "upvotes": 42,
                    "ai_keywords": ["scaling"],
                },
                "publishedAt": "2026-11-12T05:00:00.000Z",
                "title": "Paper three",
                "numComments": 3,
            }
        ]
    return [
        {
            "paper": {"id": "2611.00002", "title": "Paper two", "summary": "S", "authors": [], "publishedAt": "2026-11-10T18:00:00.000Z", "upvotes": 7},
            "numComments": 0,
        },
        # Featured on both days: must not be emitted twice.
        {"paper": {"id": "2611.00003", "title": "Paper three", "authors": [], "upvotes": 40}, "numComments": 1},
    ]


def routes(requests: list):
    def models(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=MODELS)

    def daily(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=papers(request.url.params["date"]))

    return {
        "https://huggingface.co/api/models": models,
        "https://huggingface.co/api/datasets": DATASETS,
        "https://huggingface.co/api/daily_papers": daily,
    }


CONFIG = {"authors": ["deepseek-ai"], "limit_per_author": 10}


async def test_hf_models_read_normalize_and_incremental():
    reqs: list = []
    conn = make_connector(HuggingFaceConnector, CONFIG, secrets={"token": "hf_test"}, transport=mock_transport(routes(reqs)), now=NOW)
    _, items, cursor = await collect(conn, "models")

    p = reqs[0].url.params
    assert p["author"] == "deepseek-ai" and p["sort"] == "createdAt" and p["direction"] == "-1" and p["limit"] == "10"
    assert reqs[0].headers["authorization"] == "Bearer hf_test"

    assert [i.external_id for i in items] == ["deepseek-ai/DeepSeek-V4", "deepseek-ai/DeepSeek-R2"]
    m = items[0]
    assert m.kind == "model" and m.url == "https://huggingface.co/deepseek-ai/DeepSeek-V4"
    assert m.meta["downloads"] == 1200 and m.meta["likes"] == 340 and m.meta["pipeline_tag"] == "text-generation"
    assert m.published_at.year == 2026 and m.authors == ["deepseek-ai"]
    assert cursor["authors"]["deepseek-ai"]["last_created"].startswith("2026-11-11T08:00")

    conn = make_connector(HuggingFaceConnector, CONFIG, transport=mock_transport(routes([])), now=NOW)
    _, items2, _ = await collect(conn, "models", cursor=cursor)
    assert items2 == []


async def test_hf_datasets_and_spaces_toggles():
    conn = make_connector(HuggingFaceConnector, CONFIG, transport=mock_transport(routes([])), now=NOW)
    _, items, _ = await collect(conn, "datasets")
    assert [(i.kind, i.url) for i in items] == [("dataset", "https://huggingface.co/datasets/deepseek-ai/math-set")]

    conn = make_connector(HuggingFaceConnector, {**CONFIG, "include_datasets": False}, transport=mock_transport(routes([])), now=NOW)
    batches, items, _ = await collect(conn, "datasets")
    assert batches == [] and items == []

    conn = make_connector(HuggingFaceConnector, CONFIG, transport=mock_transport(routes([])), now=NOW)
    batches, _, _ = await collect(conn, "spaces")  # include_spaces defaults to false
    assert batches == []


async def test_hf_daily_papers_read_normalize_and_incremental():
    reqs: list = []
    conn = make_connector(HuggingFaceConnector, {**CONFIG, "include_daily_papers": True},
                          transport=mock_transport(routes(reqs)), now=NOW)
    _, items, cursor = await collect(conn, "daily_papers")

    assert [r.url.params["date"] for r in reqs] == ["2026-11-12", "2026-11-11"]
    assert [i.external_id for i in items] == ["2611.00003", "2611.00002"]  # no duplicate across days
    p = items[0]
    assert p.kind == "paper" and p.title == "Paper three" and p.text == "We study things."
    assert p.authors == ["Ada Lovelace", "Alan Turing"]
    assert p.url == "https://huggingface.co/papers/2611.00003"
    assert p.published_at == datetime(2026, 11, 11, 18, 0, tzinfo=timezone.utc)
    assert p.meta["arxiv_id"] == "2611.00003" and p.meta["arxiv_url"] == "https://arxiv.org/abs/2611.00003"
    assert p.meta["upvotes"] == 42 and p.meta["num_comments"] == 3 and p.meta["keywords"] == ["scaling"]

    conn = make_connector(HuggingFaceConnector, CONFIG, transport=mock_transport(routes([])), now=NOW)
    _, items2, _ = await collect(conn, "daily_papers", cursor=cursor)
    assert items2 == []


async def test_hf_daily_papers_disabled():
    conn = make_connector(HuggingFaceConnector, {**CONFIG, "include_daily_papers": False}, transport=mock_transport({}), now=NOW)
    batches, _, _ = await collect(conn, "daily_papers")
    assert batches == []


async def test_hf_daily_papers_default_on_only_without_authors():
    """Daily Papers is one global list: an author-scoped connection skips it unless explicitly enabled."""
    reqs: list = []
    scoped = make_connector(HuggingFaceConnector, CONFIG, transport=mock_transport(routes(reqs)), now=NOW)
    _, items, _ = await collect(scoped, "daily_papers")
    assert items == [] and reqs == []
    unscoped = make_connector(HuggingFaceConnector, {}, transport=mock_transport(routes(reqs)), now=NOW)
    _, items, _ = await collect(unscoped, "daily_papers")
    assert items and reqs
