# Evaluation report

Status: **AI-only pilot scored; human validation pending**. Recorded 29 November 2026. These are judgments of the frozen sample by AI reviewers, not human ground truth, overall recall, or evidence of production improvement.

## Scope and frozen system

The pilot evaluates the retained model-owned historical research cohort over 30 August–27 November 2026, using the original 28 November capture cutoff. It evaluates stored outputs; it does not rerun the pipeline or change research data. The [freeze manifest](../eval/frozen.json) binds code, model profiles, active configuration, immutable sources and the exact protocol/scorer. The running demo uses clean runtime `5b9fcde`; the evaluation baseline is `7d60748`. Imported read-only sampler modules and any working-tree differences are recorded rather than assumed identical to the runtime.

The [protocol](../eval/protocol.md) specifies deterministic seed 20261129 and these seven samples:

| Sample | Number | Intended result |
|---|---:|---|
| Random accepted findings | 30 | Factual support, attribution, dates/numbers and novelty |
| Random excluded/background source items | 20 | Useful developments missed by intake |
| Random unresolved source items | 10 | Useful developments left unresolved, separately from rejection |
| Investment top-ranked findings | 10 | Precision@10 and action sensibility |
| Investment random eligible findings | 10 | Comparison with the top-ranked group |
| AI-team top-ranked findings | 10 | Precision@10 and action sensibility |
| AI-team random eligible findings | 10 | Comparison with the top-ranked group |

The 100 sample memberships resolve to 94 unique review items: 64 findings and 30 source-only items. Overlapping items reuse the same review rather than receiving inconsistent labels. Top-ranked means the application's stored model ordering **within the declared eligible historical cohort**, not the global live feed or a new ranking invented for evaluation.

## Review method

The [review packet](../eval/review-packet.md) shows claims, exact evidence passages, full retained source links, entities and the actual stored next actions. [Labels](../eval/labels.csv) remain blank. Structured priority, scores, rationales and selection membership are withheld from the packet. Verbatim actions can still disclose routing cues; this is partial blinding, not a fully blinded experiment.

The user authorized a separate AI-only pilot. Three fresh-context Codex review agents rated disjoint shards, with one judgment per item under evaluator ID `codex-ai-pilot-v1`. The exact model snapshot was not exposed. They used the unchanged rubric, retained sources and proposed actions; no application model API calls were made. These agents are not independent human raters, and may share model biases. [Method and locked label hashes](../eval/ai/provenance.json), [AI labels](../eval/labels-ai.csv). Human labels remain untouched and no inter-rater agreement is claimed.

## AI-only pilot results

[Machine-readable results](../eval/results-ai.json) were computed from the locked AI labels. Human [results](../eval/results.json) remain `awaiting_review` with null metrics. “Useful” means a rating of at least 2 on the frozen 0–3 rubric. Bounds below show the possible rate over the full cohort when unclear ratings are unresolved; they are **not statistical confidence intervals**.

| Random accepted findings: n=30 | AI judgments | Complete-cohort result |
|---|---|---|
| Fully supported claim | 27 supported, 3 partly, 0 unsupported, 0 unclear | 27/30 = 90% |
| Correct attribution | 29 yes, 0 no, 1 unclear | Rate unavailable; 96.7–100% bounds; resolved 29/29 |
| Dates/numbers correct | 30 yes, 0 no, 0 unclear | 30/30 = 100% |
| New development rather than repetition | 2 yes, 0 no, 28 unclear | Rate unavailable; 6.7–100% bounds; resolved 2/2 is not evidence of reliable novelty |

The dates/numbers result applies only to the random 30, not every reviewed finding. Three partly supported claims fail the fully-supported criterion even though none was rated wholly unsupported.

| Audience | Useful top 10 | Useful random eligible 10 | Descriptive difference | Sensible actions: top / random |
|---|---:|---:|---:|---|
| Investment | 9/10 (90%) | 0/10 (0%) | +90 percentage points; ratio undefined because baseline is zero | Top: 8 yes, 2 unclear, bounds 80–100%; random: 10/10 yes |
| AI team | 10/10 (100%) | 10/10 (100%) | 0 percentage points; ratio 1.0 | Top and random: 10/10 yes each |

All four action cohorts have zero not-applicable ratings. Investment top-action resolved agreement is 8/8, but the complete-cohort rate remains null because two ratings are unclear. No top/random overlap occurred within either audience; overlap elsewhere reduces the full packet to 94 unique items. AI-team top ranking showed no advantage over random at this binary usefulness threshold. A sensible action can accompany background material and does not itself establish a useful investment signal.

| Source-only group | Useful to either audience | Not useful | Unclear | Full-cohort bounds | Resolved-only rate |
|---|---:|---:|---:|---:|---:|
| Terminal intake exclusions/background: n=20 | 3 | 12 | 5 | 15–40% | 3/15 = 20% |
| Attempted unresolved: n=10 | 5 | 1 | 4 | 50–90% | 5/6 = 83.3% |

Both complete-cohort missed-useful rates are null until uncertainty is resolved. These groups must not be pooled: unresolved work is not a model rejection. The three useful excluded items were useful to the AI team; no investment-useful exclusion was established. Five unresolved items were AI-team-useful and one was investment-useful, with overlap counted once in the either-audience result. These observations identify possible lost opportunities within sampled inputs, **not overall recall**.

Small samples, overlapping strata, partial blinding and AI-proxy judgment limit interpretation. No significance, investment-return, production-precision or uplift claim follows from these figures.

## Checks completed during preparation

Independent preparation checks passed for all 94 review items, 128 retained sources and 374 exact quotations, including source hashes, publication/capture boundaries, actual stored actions, seeded sample membership and the clean application’s ranking order. [Integrity receipt](../eval/integrity-checks.json). These are integrity checks, not factual-support or usefulness ratings. The [scorer verification receipt](../eval/scorer-verification.json) checks arithmetic and refusal of malformed inputs using synthetic labels. Synthetic cases are software checks and are not research-quality results.

Preparation found and corrected three evaluation defects before review: stored assessment next actions were initially omitted; shuffled review order initially displaced cohort selection order; and verbatim action wording made a claim of complete routing blindness inaccurate. These are evaluation preparation fixes, not evidence that the research pipeline's precision improved.

The final [independent audit](../eval/ai/final-audit.json) passed 123 arithmetic, schema, baseline and holdout checks. Both AI result files reproduced byte-for-byte from a clean Git archive without a database or model calls; human labels/results stayed unchanged. [Reproduction receipt](../eval/ai/reproduction.json). These verify reproducibility, not AI judgment correctness.

## Three concrete failure examples

These examples are AI-review findings grounded in the retained packet, not newly established external facts. They span the 64 reviewed findings and are not all members of the random 30 support denominator.

1. **R0005 — benchmark qualification omitted.** The CausGround claim gives VirtualHome/RoboCasa success improvements but omits the source's qualification that these are *adapted* benchmarks. The numerical values match; the AI reviewer rated the whole claim partly supported because standard-benchmark comparability is overstated. [Retained source](../eval/sources/549d3fff-e59c-4998-852d-8006573eb444.md), [review notes](../eval/ai/review-1.md).
2. **R0077 — announced rollout presented as completed.** The retained October 7 announcement says Free/Go expansion starts tomorrow; the claim describes those tiers as having followed the next day. The packet supports a planned schedule, not evidence that it completed. The reviewer rated support partly and timing unclear; this does not establish that the rollout failed or the assertion is false in the world. [Retained announcement](../eval/sources/10185595-83a3-4aa8-a3d3-5c0042c98286.md), [review notes](../eval/ai/review-3.md).
3. **R0025 — contradictory execution guidance.** The source distinguishes the CLI `--max-time` option from the GitHub Action's `max-time-hours` input. The stored assessment action mixes the Action upgrade with `max-time`, while the reader action correctly uses hours. The core release claim was rated supported, but the AI-team action was rated not sensible because the combined guidance conflicts. [Retained Action release](../eval/sources/ece51887-eba7-4fde-8af7-31a45a6e7ecd.md), [CLI release](../eval/sources/7caeeef2-d4f0-4c28-a3d1-d20921a85391.md), [review notes](../eval/ai/review-1.md).

## Focused improvement and holdout

The pilot exposed a conflicting instruction in `semantic_claim_repair` version 2: it told the model to move qualifications into limitations. Version 3 now keeps claim-critical benchmark scope, tested populations, comparison baselines, ranges, uncertainty and rollout status **inside the factual claim**. It drops secondary assertions to meet length limits. This is one prompt change; scoring, routing and semantic decisions remain LLM-owned. It addresses claim repair, not the separate action inconsistency in R0025 or every extraction path.

A [fresh offline paired check](../eval/holdout/README.md) used seed 20261130 to select 10 accepted findings from 1,769 eligible original-cohort findings, excluding all original review findings, sources and shared stories. Inputs and protocol were frozen before generation. Two fresh-context Codex agents applied the old and new prompts separately to identical claim/citation inputs. A third fresh-context AI agent reviewed shuffled A/B candidates against the full retained sources without seeing version identities. The exact model snapshot is unavailable; this is not a production-provider replay.

| Fresh offline sample: n=10 per prompt | Version 2 | Version 3 |
|---|---:|---:|
| Fully supported claims | 8/10 | 10/10 |
| Essential qualifications preserved | 8/10 | 10/10 |
| Useful factual core preserved | 10/10 | 10/10 |
| Abstentions | 0/10 | 0/10 |

The blind judge preferred version 3 twice, version 2 zero times, and tied eight pairs. H0005 retained the **MineDojo-300** benchmark scope; H0007 retained the condition governing rollout reuse. [Raw blind labels](../eval/holdout/judge-labels.json), [reproducible results and hashes](../eval/holdout/results.json). The original 94-item labels were not changed or reused as a test set.

These are descriptive AI judgments from one generation per arm and one judge, not a statistically established gain. **The fixed shuffle happened to place version 3 in position A for all ten pairs.** The packet stayed unchanged after review; prompt identity was hidden, but position bias is confounded with version. This further limits any causal interpretation. The check used a generic review request on accepted findings; production repairs only claims flagged by its support judge and uses structured reviewer feedback. Shared AI biases, small sample size and the different runtime prevent a production-uplift claim. The version 3 prompt is changed locally in the repository; the demo database and historical outputs remain unchanged. No application model API calls or additional provider spending were needed.

The authorized AI-only pilot and focused offline check are complete. The next validation step is human review of the preserved packet and a production-provider replay on a new holdout. Before claiming stronger end-to-end quality, also supply prior-event context for novelty, recover missing source bodies, inspect useful excluded/unresolved items and resolve contradictory next actions.

This pilot does not validate contributor importance, investment returns, actual BIT Capital holdings or portfolio-impact accuracy, complete source coverage, live detection speed, or production reliability. Retrospectively captured sources can contain later edits; judgments concern the retained evidence, not proof of what was available in real time. See [review and scoring instructions](../eval/README.md) for separate human review.
