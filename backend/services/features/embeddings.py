"""Local embeddings (fastembed, bge-small, 384-d) for dedupe and novelty: offline replays cost $0.

``EMBED_BACKEND``: ``fastembed`` (cached local weights only) or ``hash`` — a
deterministic hashed bag-of-words projection used in tests and when no model is available. API
embeddings remain a configurable profile (``embed``) for packs that want them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from threading import RLock

import numpy as np

DIM = 384
MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
_TOKEN = re.compile(r"[a-z0-9]+")
_VECTORS: OrderedDict[tuple[str, str, str], bytes] = OrderedDict()
_VECTOR_LOCK = RLock()
_CACHE_ENCODER = None


def _cached_vectors(texts, selected, model, compute, *, encoder=None):
    """Reuse exact computation only; never mix encoders within a comparison cohort."""
    global _CACHE_ENCODER
    limit = max(0, min(16384, int(os.getenv("EMBED_CACHE_SIZE", "4096"))))
    keys = [(selected, model, text) for text in texts]
    found = {}
    with _VECTOR_LOCK:
        if selected == "fastembed" and _CACHE_ENCODER is not encoder:
            _VECTORS.clear()
            _CACHE_ENCODER = encoder
        while len(_VECTORS) > limit:
            _VECTORS.popitem(last=False)
        for key in keys:
            if key in _VECTORS:
                found[key] = _VECTORS[key]
                _VECTORS.move_to_end(key)
    missing = list(dict.fromkeys(key for key in keys if key not in found))
    if missing:
        values = tuple(checked_vector(v).tobytes() for v in compute([key[2] for key in missing]))
        if len(values) != len(missing):
            raise ValueError("embedding response is incomplete")
        fresh = dict(zip(missing, values))
        # Publish only a complete validated response. A failed miss must send the
        # whole caller cohort through the fallback, including previously cached hits.
        with _VECTOR_LOCK:
            if limit and (selected != "fastembed" or _CACHE_ENCODER is encoder):
                _VECTORS.update(fresh)
                while len(_VECTORS) > limit:
                    _VECTORS.popitem(last=False)
        found.update(fresh)
    # Immutable bytes prevent callers from making a cached array writable.
    return tuple(np.frombuffer(found[key], dtype=np.float32) for key in keys)


def _hash_embed(text: str) -> np.ndarray:
    v = np.zeros(DIM, dtype=np.float32)
    toks = _TOKEN.findall((text or "").lower())
    for t in toks + [a + "_" + b for a, b in zip(toks, toks[1:])]:
        h = int(hashlib.md5(t.encode()).hexdigest(), 16)
        v[h % DIM] += 1.0 if (h >> 9) & 1 else -1.0
    n = np.linalg.norm(v)
    return v / n if n else v


@lru_cache(maxsize=1)
def _fastembed():
    from fastembed import TextEmbedding  # type: ignore

    return TextEmbedding(model_name=MODEL, local_files_only=True,
                         threads=max(1, min(8, int(os.getenv("EMBED_THREADS", "2")))))


def backend() -> str:
    return os.getenv("EMBED_BACKEND", "fastembed")


@dataclass(frozen=True)
class EmbeddingBatch:
    vectors: tuple
    model: str | None
    backend: str | None
    fallback_reason: str | None = None

    def metadata(self):
        return {"model": self.model, "backend": self.backend, "dimension": DIM if self.vectors else 0,
                "fallback_reason": self.fallback_reason}


def checked_vector(value):
    raw = np.asarray(value)
    if raw.dtype.kind not in "fiu":
        raise ValueError("embedding vector must contain real numeric values")
    vector = np.array(raw, dtype=np.float32, copy=True)
    if vector.shape != (DIM,) or not np.isfinite(vector).all():
        raise ValueError("embedding vector has an invalid dimension or nonfinite values")
    vector.flags.writeable = False
    return vector


def vector_digest(value):
    return hashlib.sha256(json.dumps(checked_vector(value).tolist(), separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def embed_batch(texts: Iterable[str]) -> EmbeddingBatch:
    texts = list(texts)
    if any(not isinstance(text, str) for text in texts):
        raise ValueError("embedding inputs must be text")
    if not texts:
        return EmbeddingBatch((), None, None)
    selected = backend()
    if selected not in ("fastembed", "hash"):
        raise ValueError("unknown embedding backend")
    fallback = None
    if selected == "fastembed":
        try:
            batch_size = max(1, min(128, int(os.getenv("EMBED_BATCH_SIZE", "16"))))
            encoder = _fastembed()
            vectors = _cached_vectors(texts, "fastembed", MODEL,
                lambda missing: encoder.embed(missing, batch_size=batch_size), encoder=encoder)
            return EmbeddingBatch(vectors, MODEL, "fastembed")
        except Exception as exc:  # noqa: BLE001 - one fallback backend for the entire comparison cohort
            fallback = type(exc).__name__
    return EmbeddingBatch(_cached_vectors(texts, "hash", "hash-384",
        lambda missing: (_hash_embed(text) for text in missing)), "hash-384", "hash", fallback)


def embed(texts: Iterable[str]) -> list[np.ndarray]:
    """Compatibility helper; comparisons should use one explicit embed_batch cohort."""
    return list(embed_batch(texts).vectors)


def model_name() -> str:
    """Configured model, never an observation of which fallback produced a vector."""
    selected = backend()
    if selected not in ("fastembed", "hash"):
        raise ValueError("unknown embedding backend")
    return MODEL if selected == "fastembed" else "hash-384"


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    a, b = checked_vector(a), checked_vector(b)
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    return float(np.clip(np.dot(a, b) / (na * nb), -1.0, 1.0)) if na and nb else 0.0


def novelty(vec: np.ndarray, history: list[np.ndarray]) -> float | None:
    """1 - max cosine to prior items (0 = seen before, 1 = new)."""
    if not history:
        return None
    return round(1.0 - max(0.0, max(cosine(vec, h) for h in history)), 4)
