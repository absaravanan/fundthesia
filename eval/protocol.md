# Frozen evaluation protocol

This is a small, blinded pilot of the existing system, not a measurement of overall market recall or evidence that every historical output is correct. Freeze this protocol and the sample before entering labels. Human review is pending; blank labels mean **awaiting review**, with no measured quality metrics. AI judgments, if separately obtained, must never be presented as human evaluation.

## Freeze and selection

- Seed: **20261129**.
- Code revision: record the exact full Git SHA in `frozen.json` before sampling. The protocol was drafted against revision `7d60748`; the manifest's full SHA is authoritative.
- Historical publication window: **2026-08-30 inclusive to 2026-11-28 exclusive**, with immutable capture cutoff **2026-11-28T11:10:55.257468Z**. Later-captured content is retrospective evidence, not proof of historical live detection.
- Bind the packet to the selected finding/source IDs, their frozen source text, URLs, hashes and citations. Preserve selection provenance separately in `private-selection.json`.
- Select exactly 30 accepted findings at random; 20 terminal intake exclusions; 10 unresolved source items; and, for each audience, the actual model-ranked top 10 plus 10 randomly selected eligible findings. Do not substitute source order, a handpicked showcase or a new heuristic score for stored model ranking. Document the ranking cutoff, namespace, eligibility population and deterministic tie handling.
- Random eligible comparisons may overlap the top 10. Keep the random draw unbiased, disclose the overlap, and reuse one judgment for the same item/audience. Deduplicate review items across all strata while preserving membership in the private selection manifest.
- Present opaque review IDs in shuffled order, complete supporting source context and citations, claims/entities and proposed actions. Hide structured model scores, rationales, routing decisions, strata, and top/random membership from the reviewer. Verbatim proposed-action text may itself contain routing cues (for example, “add to investment digest”); this is residual blinding leakage, disclosed rather than rewritten. Treat this as a partially blinded pilot, not perfect blinding. Provide both audience definitions, without identifying membership. Read-only reviewer access to the private selection manifest should be withheld until ratings are locked.

## Rating instructions

Use `supported`, `partly`, `unsupported`, or `unclear` for support. Use `yes`, `no`, or `unclear` for attribution, details and novelty; usefulness uses `0`–`3` or `unclear`. Explain failures, partial support, low usefulness and unclear judgments in notes. Never guess from a headline when evidence is incomplete. All findings receive the same questions, so the form does not reveal sample membership. Source-only items receive audience usefulness questions and notes only.

**Support:** `supported` means the whole claim is supported, including material qualifiers, scope and causal wording; `partly` means some but not all material assertions are supported; `unsupported` means the main assertion is not grounded. Insufficient or ambiguous evidence is `unclear`.

**Attribution:** Are named actors/entities and relationships correctly grounded? Misidentification or reversed relationships is `no`. Where no actor assertion requires checking, mark `yes` only after checking and note this case.

**Details correct:** Are dates and numbers accurate, with their units, periods and subjects? A material error is `no`; ambiguity is `unclear`. If the claim has no such details, mark `yes` and note the absence.

**Novelty:** Is this a new development rather than a duplicate or already-known background within the supplied historical context? Use `unclear` when prior-history context is insufficient; first capture alone does not establish novelty.

**Usefulness, separately for investment and AI-team audiences:**

| Score | Meaning |
|---|---|
| 0 | Irrelevant, misleading, already obsolete for the stated cutoff, or no usable development. |
| 1 | Relevant background, but insufficiently specific or consequential to act on. |
| 2 | Useful, specific development that warrants a concrete follow-up, monitoring change or investigation. |
| 3 | Highly useful development with a clear decision consequence and well-grounded follow-up. |

Investment usefulness concerns a supported investment thesis, exposure, risk or decision question; no invented portfolio position is permitted. AI-team usefulness concerns adoption, experimentation, technique, capability, implementation or operational risk. Judge at the packet's stated cutoff, not with hindsight. For excluded/unresolved source items, judge whether the supplied source contains a useful development for either audience; do not infer that all such developments should become alerts.

**Action sensible, separately for each audience:** `yes` = the proposed action is concrete, feasible and follows from the supported development; `no` = it is misleading, generic or impractical; `not_applicable` = no proposed action or no applicable action judgment; `unclear` = evidence/context is insufficient. Do not invent an action for a finding. Not-applicable cases are excluded with an explicit count and denominator, never scored as failures. Do not reward unsupported factual assumptions embedded inside a proposed test.

Record evaluator type (`human` or `ai`) and a stable evaluator ID. Do not combine types or multiple evaluators in one scoring file. Any AI review must state its model and method in its separate provenance file. A single human review is a pilot, not inter-rater reliability or a representative population estimate.

## Scoring, denominators and interpretation

The stdlib scorer validates manifest membership, unique IDs, expected cohort sizes and label values before scoring. A wholly blank label template returns `awaiting_review` and null metrics. Missing rows, duplicate rows, partial required ratings, inconsistent evaluator provenance or invalid labels prevent scoring. `unclear` is a completed rating, but never silently converted to a success or failure.

- **30 accepted extraction findings:** fully supported fraction and attribution accuracy, separately; also report partial/unsupported counts, details correctness and novelty. Report successes, failures, unclear and total; no overall quality claim from these two metrics alone.
- **Top 10 per audience:** precision@10 is the fraction rated usefulness ≥2. Report sensible-action rates excluding explicit not-applicable cases, and usefulness score distributions.
- **Random eligible 10 per audience:** the same metrics. Report top/random overlap. Ranking lift is both top-minus-random percentage-point difference and top/random ratio. A zero random rate makes ratio undefined, with an explicit reason, even when top is positive. These are small descriptive comparisons, not significance or causal estimates.
- **20 excluded and 10 unresolved:** report missed-useful fractions separately, with usefulness ≥2 in either audience as the positive criterion. Never pool the denominators or call this overall recall. The unresolved group is not equivalent to model rejection.
- With unclear judgments, report a resolved-only descriptive rate and bounds over the full cohort; the primary complete-cohort rate is null until every label for that metric is resolved. A known useful rating in either audience establishes a missed-useful positive even if the other audience is unclear. Otherwise unresolved audience usefulness remains unclear.
- Report all counts and denominators. Empty populations or incomplete samples do not become zero-quality or zero-miss results. These samples may overlap and their errors are not independent.

## Improvement and holdout

Lock ratings and preserve the original report before inspecting aggregate results. Group observed failures by concrete mechanism (for example, unsupported actor, scope omission, bad citation selection, stale timing, or irrelevant routing). Make a narrowly justified improvement only after a demonstrated pattern; keep all semantic decisions LLM-owned and preserve evidence gates. Then freeze a fresh, non-overlapping holdout and new code/prompt revision before judging the change. Re-running the same corrected examples verifies a repair, not improved general quality. No improvement or validation result is claimed while human labels are pending.

## Run

`python3 scripts/assignment-eval-score.py --frozen eval/frozen.json --selection eval/private-selection.json --labels eval/labels.csv --output eval/results.json`

Keep the private selection manifest and configuration inventory away from the reviewer until labels are locked. The scorer verifies their frozen-file binding and reproduces seeded selection from the retained eligible populations.
