"""Emergent topic detection: topics no fixed theme list has (review §8, addition #2).

The trend radar (``trends.py``) counts insights per *configured* theme. This module instead clusters the
ingested items themselves by meaning, using the stored ``item_embeddings``, so a new subject (e.g. "test-time
training") can surface before anyone adds it as a theme.

Steps, all deterministic code except the optional label:

1. Items with ``available_at`` in the last ``weeks`` weekly windows (default 13; the last window is the
   "current week", the others the trailing baseline) that have a stored embedding.
2. Greedy cosine-threshold clustering in a fixed order (``available_at``, ``item_id``): each item joins the most
   similar existing cluster centroid at or above ``threshold``, else starts a new cluster. No randomness.
3. Per cluster: weekly item counts, ``trend_z`` of the latest week against the trailing baseline, and the
   distinct labs and people (item ``entities`` with ``lab:`` / ``person:`` ids) in the latest week.
4. A cluster is flagged when z ≥ ``z_min``, it has ≥ ``min_latest`` items this week and ≥ ``min_labs`` distinct
   labs this week.
5. Flagged clusters get one cheap LLM call each (``triage`` profile, prompt ``topic_label``) to name them from
   up to ten member titles. When the LLM mode is not ``live`` (cache-only replays, previews, tests) labelling is
   a no-op and the label falls back to the most frequent title words.

"Trending" here means trending among the labs and people we track (the sources we ingest), not on X or the web
in general. Counts reflect our coverage, so a jump can also mean a new source was connected.

As-of correct: only items with ``available_at <= as_of`` are used; no wall clock.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from db.data_models import ItemEmbedding
from db.platform_models import SourceItem
from services.features import operators as op

SECTION_TITLE = "Emergent topics"
SECTION_NOTE = ("Topics found by clustering collected items by meaning, not from the configured theme list. "
                "Trending means trending among the labs and people we track, not on X or the web in general.")
PROMPT_PATH = Path(__file__).resolve().parents[3] / "packs" / "frontier" / "prompts" / "topic_label.md"
PRODUCER = "code:emergent_topics"

WEEKS = 13
THRESHOLD = 0.8  # cosine; bge-small puts unrelated English text around 0.5–0.7
MAX_ITEMS = 5000
MAX_TITLES = 10
MAX_CITATIONS = 10
LAB, PERSON = "lab:", "person:"

_WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-]+")
_STOP = frozenset("""a an and are as at be by for from has have how in into is it its new of on or our the their this
to via we what when why will with without your you vs using use based towards toward about after over under more
than not can just now all one two three us via announces announcing introducing introduces launch launches
""".split())


class TopicLabel(BaseModel):
    model_config = ConfigDict(extra="ignore")
    label: str = Field(min_length=1, max_length=80)
    one_line_summary: str = Field(default="", max_length=300)
    is_ai_technical: bool = False


@dataclass
class Member:
    item_id: str
    title: str
    url: str | None
    available_at: datetime
    entities: list[str]
    week: int


@dataclass
class Cluster:
    centroid: np.ndarray
    total: np.ndarray
    members: list[Member] = field(default_factory=list)


# ---- data ----------------------------------------------------------------------------------------------


def _model_of(key: str) -> str:
    """``embedding:v2:<model>:<sha>`` → ``<model>`` (one model per cohort; never mix fallback vectors)."""
    parts = key.split(":")
    return parts[2] if len(parts) >= 4 and parts[0] == "embedding" else key


def load_vectors(db: Session, as_of: datetime, *, weeks: int = WEEKS, max_items: int = MAX_ITEMS
                 ) -> tuple[list[tuple[datetime, datetime]], list[Member], np.ndarray, str | None]:
    """Items in the window that have an embedding from the best-covered embedding model."""
    windows = op.weekly_windows(as_of, weeks)
    items = db.execute(select(SourceItem).where(SourceItem.available_at > windows[0][0],
                                                SourceItem.available_at <= as_of)
                       .order_by(SourceItem.available_at.desc(), SourceItem.item_id).limit(max_items)).scalars().all()
    if not items:
        return windows, [], np.zeros((0, 0), np.float32), None
    by_id = {it.item_id: it for it in items}
    # Embeddings are a pure function of item content, so their own created_at does not gate replays.
    rows = db.execute(select(ItemEmbedding).where(ItemEmbedding.item_id.in_(list(by_id)))).scalars().all()
    per_model: dict[str, dict[str, ItemEmbedding]] = {}
    for row in sorted(rows, key=lambda r: (r.created_at, r.model)):
        per_model.setdefault(_model_of(row.model), {})[row.item_id] = row  # latest row per item wins
    if not per_model:
        return windows, [], np.zeros((0, 0), np.float32), None
    model = sorted(per_model, key=lambda m: (-len(per_model[m]), m))[0]
    chosen = per_model[model]
    members, vecs, seen_urls = [], [], set()
    for it in sorted((by_id[i] for i in chosen), key=lambda it: (it.available_at, it.item_id)):
        url = it.canonical_url or it.url
        if url and url in seen_urls:  # the same page from two connectors counts once
            continue
        if url:
            seen_urls.add(url)
        v = np.asarray(chosen[it.item_id].vector, dtype=np.float32)
        n = float(np.linalg.norm(v))
        if not n or not np.isfinite(v).all():
            continue
        wi = next(i for i, (lo, hi) in enumerate(windows) if lo < it.available_at <= hi)
        members.append(Member(it.item_id, (it.title or "").strip(), url, it.available_at, list(it.entities or []), wi))
        vecs.append(v / n)
    return windows, members, (np.vstack(vecs) if vecs else np.zeros((0, 0), np.float32)), model


# ---- clustering ----------------------------------------------------------------------------------------


def cluster(members: list[Member], vectors: np.ndarray, *, threshold: float = THRESHOLD) -> list[Cluster]:
    """Greedy leader clustering over unit vectors in the given (deterministic) order."""
    clusters: list[Cluster] = []
    cents = np.zeros((0, vectors.shape[1] if vectors.size else 0), np.float32)
    for m, v in zip(members, vectors):
        best = -1
        if len(clusters):
            sims = cents @ v
            j = int(np.argmax(sims))  # first maximum: ties go to the older cluster
            if float(sims[j]) >= threshold:
                best = j
        if best < 0:
            clusters.append(Cluster(centroid=v.copy(), total=v.astype(np.float64).copy(), members=[m]))
            cents = np.vstack([cents, v[None, :]]) if cents.size else v[None, :].copy()
        else:
            c = clusters[best]
            c.members.append(m)
            c.total += v
            n = float(np.linalg.norm(c.total))
            c.centroid = (c.total / n).astype(np.float32) if n else c.centroid
            cents[best] = c.centroid
    return clusters


def score(c: Cluster, n_weeks: int) -> dict[str, Any]:
    weekly = [0] * n_weeks
    for m in c.members:
        weekly[m.week] += 1
    latest = [m for m in c.members if m.week == n_weeks - 1]
    labs = sorted({e for m in latest for e in m.entities if e.startswith(LAB)})
    people = sorted({e for m in latest for e in m.entities if e.startswith(PERSON)})
    return {"weekly": weekly, "z": op.trend_z(weekly), "latest_count": weekly[-1], "labs": labs, "people": people}


# ---- labelling -----------------------------------------------------------------------------------------


def fallback_label(titles: list[str], k: int = 3) -> str:
    """Most frequent non-stopword title words (ties alphabetical): a deterministic, free label."""
    counts: Counter = Counter()
    for t in titles:
        counts.update(set(w.lower() for w in _WORD.findall(t) if w.lower() not in _STOP and len(w) > 2))
    words = [w for w, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:k]]
    return " ".join(words) if words else "Unlabelled topic"


def load_prompt():
    import yaml

    from services.llm.prompts import parse

    _, front, text = PROMPT_PATH.read_text().split("---", 2)
    return parse({"front": yaml.safe_load(front), "text": text.strip()})


def llm_enabled() -> bool:
    from services.llm import gateway

    return gateway.mode() == "live"


async def _label_one(titles: list[str], *, run_id: str | None) -> TopicLabel | None:
    from services.llm import gateway

    res = await gateway.call("triage", load_prompt(), {"titles": "\n".join(f"- {t}" for t in titles)},
                             schema=TopicLabel, ref={"workflow": "signals.weekly", "run_id": run_id,
                                                     "step": "topic_label"})
    return res.parsed if res and isinstance(res.parsed, TopicLabel) else None


async def _label_all(batches: list[list[str]], *, run_id: str | None) -> list[TopicLabel | None]:
    out = []
    for titles in batches:  # sequential: a handful of cheap calls; keeps budget accounting simple
        try:
            out.append(await _label_one(titles, run_id=run_id))
        except Exception:  # noqa: BLE001 - a label is optional; the topic still reports with its fallback
            out.append(None)
    return out


def label_topics(batches: list[list[str]], *, run_id: str | None = None) -> list[TopicLabel | None]:
    """One cheap LLM call per flagged cluster; ``None`` per cluster when the LLM is not live or abstains."""
    if not batches or not llm_enabled():
        return [None] * len(batches)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_label_all(batches, run_id=run_id))
    return [None] * len(batches)  # called from inside an event loop: never block it; fall back to title words


# ---- entry point ---------------------------------------------------------------------------------------


def _titles(members: list[Member], n_weeks: int) -> list[str]:
    """Up to MAX_TITLES distinct titles, latest week first, newest first."""
    ordered = sorted(members, key=lambda m: (m.week != n_weeks - 1, -m.available_at.timestamp(), m.item_id))
    return list(dict.fromkeys(m.title for m in ordered if m.title))[:MAX_TITLES]


def detect(db: Session, as_of: datetime, *, weeks: int = WEEKS, threshold: float = THRESHOLD, z_min: float = 2.0,
           min_labs: int = 2, min_latest: int = 3, label: bool = True, run_id: str | None = None,
           limit: int = 10) -> dict[str, Any]:
    """Flagged emergent topics as of ``as_of``.

    "Trending" means trending among the labs and people we track, within the items we ingest."""
    windows, members, vectors, model = load_vectors(db, as_of, weeks=weeks)
    clusters = cluster(members, vectors, threshold=threshold) if members else []
    n = len(windows)
    flagged = []
    for c in clusters:
        s = score(c, n)
        if s["z"] is not None and s["z"] >= z_min and s["latest_count"] >= min_latest and len(s["labs"]) >= min_labs:
            flagged.append((c, s))
    flagged.sort(key=lambda cs: (-cs[1]["z"], -cs[1]["latest_count"], cs[0].members[0].item_id))
    flagged = flagged[:limit]
    batches = [_titles(c.members, n) for c, _ in flagged]
    labels = label_topics(batches, run_id=run_id) if label else [None] * len(batches)
    topics = []
    for (c, s), titles, lab in zip(flagged, batches, labels):
        latest = sorted((m for m in c.members if m.week == n - 1),
                        key=lambda m: (-m.available_at.timestamp(), m.item_id))
        topics.append({
            "topic_id": "emt_" + hashlib.sha256(c.members[0].item_id.encode()).hexdigest()[:12],
            "label": lab.label if lab else fallback_label(titles),
            "summary": lab.one_line_summary if lab else None,
            "is_ai_technical": lab.is_ai_technical if lab else None,
            "label_source": "llm" if lab else "title_words",
            "z": s["z"], "weekly": s["weekly"], "latest_count": s["latest_count"], "total": len(c.members),
            "labs": s["labs"], "people": s["people"],
            "citations": [{"item_id": m.item_id, "title": m.title, "url": m.url,
                           "available_at": m.available_at.isoformat()} for m in latest[:MAX_CITATIONS]],
        })
    return {"title": SECTION_TITLE, "note": SECTION_NOTE, "producer": PRODUCER,
            "weeks": [hi.date().isoformat() for _, hi in windows], "embedding_model": model,
            "items_considered": len(members), "clusters": len(clusters),
            "params": {"threshold": threshold, "z_min": z_min, "min_labs": min_labs, "min_latest": min_latest},
            "topics": topics}
