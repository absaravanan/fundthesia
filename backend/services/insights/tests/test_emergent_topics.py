"""Emergent topic detection: synthetic embeddings, no network, no paid LLM calls."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

from db.data_models import ItemEmbedding
from db.insight_models import Product
from db.platform_models import Connection, SourceItem
from services.features import embeddings
from services.insights.products import emergent_topics, trends
from tests.helpers import seed_profiles

UTC = timezone.utc
T = datetime(2026, 11, 2, 12, tzinfo=UTC)  # a Monday
DIM = embeddings.DIM
_n = {"i": 0}


def _vec(axis: int, seed: int) -> list[float]:
    """A unit vector near basis axis ``axis`` (cosine to its axis ≈ 0.99, to other axes ≈ 0)."""
    rng = np.random.default_rng(seed)
    v = np.zeros(DIM, np.float32)
    v[axis] = 1.0
    v += rng.normal(0, 0.005, DIM).astype(np.float32)
    return (v / np.linalg.norm(v)).tolist()


def _item(db, at, axis, entities, title, model="test-model"):
    if db.get(Connection, "c_emt") is None:
        db.add(Connection(connection_id="c_emt", connector_type="rss", category="source", name="emt", slug="emt",
                          status="healthy", last_success_at=T, consecutive_failures=0))
        db.flush()
    _n["i"] += 1
    i = _n["i"]
    it = SourceItem(item_id=f"emt_{i}", connection_id="c_emt", connector_type="rss", stream="s", external_id=f"e{i}",
                    kind="article", title=title, text=title, url=f"https://news.example/{i}", published_at=at,
                    first_seen_at=at, fetched_at=at, available_at=at, entities=entities, content_hash=f"h{i}")
    db.add(it)
    db.flush()
    db.add(ItemEmbedding(item_id=it.item_id, model=f"embedding:v2:{model}:{i:064d}", vector=_vec(axis, i)))
    db.flush()
    return it


def _seed(db):
    """Axis 0: steady background topic. Axis 1: new this week across two labs. Axis 2: spike from one lab only."""
    for w in range(1, 13):
        _item(db, T - timedelta(weeks=w, days=2), 0, ["lab:a"], f"Quarterly compute update week {w}")
    for k, lab in enumerate(["lab:a", "lab:b", "lab:a", "lab:b"]):
        _item(db, T - timedelta(days=1 + k), 1, [lab, "person:p1"] if k == 0 else [lab],
              f"Test-time training improves reasoning {k}")
    _item(db, T - timedelta(days=1), 0, ["lab:a"], "Quarterly compute update this week")
    for k in range(4):
        _item(db, T - timedelta(days=1 + k), 2, ["lab:c"], f"Lab C hiring event {k}")
    _item(db, T + timedelta(days=1), 1, ["lab:c"], "Test-time training after the cutoff")  # not visible as of T


def test_cluster_is_greedy_and_deterministic():
    members = [emergent_topics.Member(f"i{k}", "t", None, T, [], 0) for k in range(4)]
    vecs = np.array([_vec(0, 1), _vec(5, 2), _vec(0, 3), _vec(5, 4)], np.float32)
    a = emergent_topics.cluster(members, vecs, threshold=0.9)
    b = emergent_topics.cluster(members, vecs, threshold=0.9)
    assert [[m.item_id for m in c.members] for c in a] == [["i0", "i2"], ["i1", "i3"]]
    assert [[m.item_id for m in c.members] for c in a] == [[m.item_id for m in c.members] for c in b]


def test_fallback_label_uses_frequent_title_words():
    assert emergent_topics.fallback_label(["Test-time training at scale", "Scaling test-time training"]) == "test-time training scale"
    assert emergent_topics.fallback_label([]) == "Unlabelled topic"


def test_detect_flags_only_new_multi_lab_cluster_without_llm(db):
    _seed(db)
    out = emergent_topics.detect(db, T)  # conftest default: LLM_MODE=cache_only → no-op labelling
    assert out["title"] == "Emergent topics" and "labs and people we track" in out["note"]
    assert out["embedding_model"] == "test-model" and out["clusters"] == 3
    assert len(out["topics"]) == 1
    topic = out["topics"][0]
    assert topic["labs"] == ["lab:a", "lab:b"] and topic["people"] == ["person:p1"]
    assert topic["weekly"][-1] == 4 and sum(topic["weekly"][:-1]) == 0 and topic["z"] >= 2
    assert topic["label_source"] == "title_words" and topic["label"] == "improves reasoning test-time"
    assert topic["summary"] is None and topic["is_ai_technical"] is None
    assert len(topic["citations"]) == 4 and all(c["url"].startswith("https://news.example/") for c in topic["citations"])
    assert "Test-time training after the cutoff" not in {c["title"] for c in topic["citations"]}
    assert emergent_topics.detect(db, T) == out  # deterministic


def test_detect_labels_with_one_cheap_call_per_flagged_cluster(db, fake_llm):
    seed_profiles(db)
    _seed(db)
    fake_llm.script = lambda req: {"label": "test-time training", "one_line_summary": "Training at inference time.",
                                   "is_ai_technical": True}
    out = emergent_topics.detect(db, T)
    assert len(fake_llm.calls) == 1
    prompt = "\n".join(str(m.get("content")) for m in fake_llm.calls[0].messages)
    assert "Test-time training improves reasoning 0" in prompt and "Lab C hiring" not in prompt
    topic = out["topics"][0]
    assert topic["label"] == "test-time training" and topic["label_source"] == "llm"
    assert topic["is_ai_technical"] is True and topic["summary"] == "Training at inference time."


def test_detect_falls_back_when_llm_abstains(db, fake_llm):
    seed_profiles(db)
    _seed(db)
    fake_llm.script = lambda req: "not json"
    topic = emergent_topics.detect(db, T)["topics"][0]
    assert topic["label_source"] == "title_words"


def test_trend_radar_product_carries_emergent_topics_section(db):
    _seed(db)
    res = trends.run(db, T)
    assert res["emergent"] == 1
    prod = db.get(Product, res["product_id"])
    section = prod.sections["emergent_topics"]
    assert section["title"] == "Emergent topics" and section["topics"][0]["citations"]
    assert "fired" in prod.sections and "grid" in prod.sections  # existing radar sections unchanged
    assert "Emergent topics" in prod.body


def test_detect_without_embeddings_is_empty(db):
    out = emergent_topics.detect(db, T)
    assert out["topics"] == [] and out["items_considered"] == 0 and out["embedding_model"] is None
