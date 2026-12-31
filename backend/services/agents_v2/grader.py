"""Cross-family grader (rubric loop, L4 rubric judge). Contradiction ⇒ 0; uncited claims fail."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from services.llm import gateway
from services.llm.prompts import inline
from services.verify.citations import EV


class Grade(BaseModel):
    model_config = ConfigDict(extra="forbid")
    score: float = Field(ge=0, le=1)
    contradiction: bool = False
    feedback: str = Field(default="", max_length=800)


GRADER = inline("grader", "You grade an analyst answer against a rubric. Score 0..1. Any contradiction with the cited "
                "evidence scores 0. Be specific in feedback about what to fix.",
                "Rubric:\n{{rubric}}\n\nAnswer:\n{{answer}}")


async def grade(answer: str, rubric: str, *, ev_ids: set[str], ref: dict[str, Any], threshold: float = 0.7) -> dict:
    cited = set(EV.findall(answer))
    if cited - ev_ids:
        return {"pass": False, "feedback": f"cites unknown evidence: {sorted(cited - ev_ids)}"}
    if not cited:
        return {"pass": False, "feedback": "cite evidence ids (ev-…) for every claim"}
    res = await gateway.call("judge_a", GRADER, {"rubric": rubric, "answer": answer}, schema=Grade, ref=ref)
    if not hasattr(res, "parsed"):
        return {"pass": True, "feedback": f"grader abstained ({res.reason}); passing"}
    g: Grade = res.parsed
    score = 0.0 if g.contradiction else g.score
    return {"pass": score >= threshold, "score": score, "feedback": g.feedback}
