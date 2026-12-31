"""Pre-filter (code, before any LLM): keyword DSL + BM25 against the pack's seed texts + entity match.

Pack config ``rules/prefilter.json``::

    {"id": "prefilter", "table": {...unused...},
     "keywords": {"must_any": ["model", "compute", ...], "boost": {"S-1": 3, "GW": 2}, "block": ["webinar"]},
     "min_score": 1.5, "require_entity": true, "seed_texts": ["thesis text …"]}

A story passes when it involves a registered entity (or ``require_entity`` is false) and its keyword +
BM25 score clears ``min_score``. Every drop is a ``suppression_log`` row.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from rank_bm25 import BM25Okapi

_TOK = re.compile(r"[a-z0-9][a-z0-9\-\.]*")


def tokens(text: str) -> list[str]:
    return _TOK.findall((text or "").lower())


@dataclass
class PrefilterResult:
    keep: bool
    score: float
    reason: str
    detail: dict[str, Any]


class Prefilter:
    def __init__(self, cfg: dict[str, Any]):
        kw = cfg.get("keywords") or {}
        self.must_any = [k.lower() for k in kw.get("must_any", [])]
        self.boost = {k.lower(): float(v) for k, v in (kw.get("boost") or {}).items()}
        self.block = [k.lower() for k in kw.get("block", [])]
        self.min_score = float(cfg.get("min_score", 1.0))
        self.require_entity = bool(cfg.get("require_entity", True))
        seeds = [tokens(t) for t in cfg.get("seed_texts", []) if t]
        self.bm25 = BM25Okapi(seeds) if seeds else None

    def score(self, text: str, entities: list[str]) -> PrefilterResult:
        low = (text or "").lower()
        toks = tokens(text)
        if any(b in low for b in self.block):
            return PrefilterResult(False, 0.0, "blocked keyword", {"block": [b for b in self.block if b in low]})
        if self.require_entity and not entities:
            return PrefilterResult(False, 0.0, "no registered entity", {})
        kw_hits = [k for k in self.must_any if k in low]
        s = 1.0 * min(len(kw_hits), 4) + sum(v for k, v in self.boost.items() if k in low)
        bm = 0.0
        if self.bm25 is not None and toks:
            scores = self.bm25.get_scores(toks)
            bm = float(max(scores)) / max(len(toks) ** 0.5, 1.0)
        s += bm
        s += 0.5 * min(len(entities), 3)
        keep = s >= self.min_score
        return PrefilterResult(keep, round(s, 3), "ok" if keep else f"score {s:.2f} < {self.min_score}",
                               {"keywords": kw_hits[:10], "bm25": round(bm, 3), "entities": entities[:5]})
