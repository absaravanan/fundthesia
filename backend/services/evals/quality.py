"""L3 trajectories and L4 groundedness / pairwise judging; probes (blind mode, source dropout)."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from services.verify.citations import EV
from services.verify.quotes import is_verbatim


def groundedness(text: str, evidence: dict[str, str]) -> dict[str, Any]:
    """Share of sentences whose cited ev- ids exist in the pack (contradiction checks are the judge's job)."""
    sents = [s for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]
    grounded = [s for s in sents if EV.findall(s) and all(e in evidence for e in EV.findall(s))]
    return {"sentences": len(sents), "grounded": len(grounded),
            "score": round(len(grounded) / len(sents), 4) if sents else 0.0}


def quote_support(claims: Sequence[tuple[str, str]], sources: dict[str, str]) -> float:
    ok = [is_verbatim(q, sources.get(src, "")) for q, src in claims]
    return round(sum(ok) / len(ok), 4) if ok else 1.0


def trajectory_ok(tool_calls: list[str], *, required: Sequence[str], forbidden: Sequence[str] = ()) -> dict[str, Any]:
    missing = [t for t in required if t not in tool_calls]
    bad = [t for t in tool_calls if t in forbidden]
    return {"ok": not missing and not bad, "missing": missing, "forbidden_used": bad, "calls": len(tool_calls)}


async def pairwise(judge: Callable[[str, str], Any], a: str, b: str) -> dict[str, Any]:
    """Judge both orders; a win counts only if consistent (position-bias control)."""
    first = await judge(a, b)
    second = await judge(b, a)
    consistent = (first == "A" and second == "B") or (first == "B" and second == "A")
    winner = ("a" if first == "A" else "b") if consistent else "tie"
    return {"first": first, "second": second, "consistent": consistent, "winner": winner}


def blind(text: str, names: Sequence[str]) -> str:
    """Blind-mode probe: mask entity names; a tier that changes with names hidden depended on brand, not facts."""
    for n in sorted(names, key=len, reverse=True):
        text = re.sub(re.escape(n), "[ENTITY]", text, flags=re.IGNORECASE)
    return text


def source_dropout(items: list[dict[str, Any]], drop_source: str) -> list[dict[str, Any]]:
    return [i for i in items if i.get("source") != drop_source]


# ---- L4: rubric judge, claim groundedness, pairwise through the gateway ---------------------------------------

_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def rubric_score(text: str, correct: Sequence[str], contradiction: Sequence[str] = ()) -> dict[str, Any]:
    """Atomic rubric (RC38, Dexter): any contradiction criterion matched ⇒ 0; else the share of ``correct`` criteria
    met. Criteria are case-insensitive regular expressions (deterministic grader); ``llm_rubric`` is the judge path."""
    t = text or ""
    hit_contra = [c for c in contradiction if re.search(c, t, re.IGNORECASE)]
    met = [c for c in correct if re.search(c, t, re.IGNORECASE)]
    score = 0.0 if hit_contra else (round(len(met) / len(correct), 4) if correct else 1.0)
    return {"score": score, "met": met, "contradictions": hit_contra}


def claim_groundedness(claim: str, quotes: Sequence[str], sources: Sequence[str]) -> float:
    """Claim-level groundedness (RC39) checkable in code: the supporting quotes are verbatim in the sources, and every
    number in the claim appears in a verbatim quote. 1.0 grounded, 0.5 quotes ok but an unsupported number, 0 none."""
    ok_quotes = [q for q in quotes if any(is_verbatim(q, s) for s in sources)]
    if not ok_quotes:
        return 0.0
    nums = set(_NUM.findall(claim or ""))
    supported = set(_NUM.findall(" ".join(ok_quotes))) | set(_NUM.findall(" ".join(sources)))
    return 1.0 if nums <= supported else 0.5


def _judge_prompt(kind: str):
    from services.llm.prompts import inline

    if kind == "pairwise":
        return inline("eval_pairwise", "You compare two answers for a portfolio manager. Prefer the one that is more "
                      "accurate, better grounded in its citations and more decision-useful. Reply with JSON "
                      '{"winner": "A"|"B"}.', "Question: {{question}}\n\nA:\n{{a}}\n\nB:\n{{b}}")
    return inline("eval_rubric", "You grade an answer against atomic criteria. A criterion in `contradiction` that "
                  "the answer asserts makes the score 0. Reply with JSON {\"met\": [indices of correct criteria met], "
                  "\"contradicted\": [indices of contradiction criteria asserted]}.",
                  "Answer:\n{{answer}}\n\nCorrect criteria:\n{{correct}}\n\nContradiction criteria:\n{{contradiction}}")


async def llm_pairwise_judge(question: str, *, profile: str = "judge_a") -> Callable[[str, str], Any]:
    """A judge callable for :func:`pairwise`, served by the gateway (cache_only in CI)."""
    from services.llm import gateway

    async def judge(a: str, b: str) -> str:
        res = await gateway.call(profile, _judge_prompt("pairwise"), {"question": question, "a": a, "b": b},
                                 ref={"workflow": "eval", "step": "pairwise"})
        if not res:
            return "abstain"
        try:
            return str(gateway.parse_json(res.content).get("winner", "abstain")).upper()
        except Exception:  # noqa: BLE001 - malformed judge output counts as an abstention
            return "abstain"

    return judge


async def llm_rubric(answer: str, correct: Sequence[str], contradiction: Sequence[str] = (), *,
                     profile: str = "judge_a") -> dict[str, Any]:
    from services.llm import gateway

    res = await gateway.call(profile, _judge_prompt("rubric"), {"answer": answer, "correct": list(correct),
                                                               "contradiction": list(contradiction)},
                             ref={"workflow": "eval", "step": "rubric"})
    if not res:
        return {"score": None, "abstain": getattr(res, "reason", "abstain")}
    try:
        out = gateway.parse_json(res.content)
    except Exception:  # noqa: BLE001
        return {"score": None, "abstain": "unparseable"}
    met, contra = out.get("met") or [], out.get("contradicted") or []
    return {"score": 0.0 if contra else round(len(met) / len(correct), 4) if correct else 1.0, "met": met,
            "contradictions": contra}
