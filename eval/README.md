# Reproduce the research evaluation

Use the commands here for the current script paths. The original protocol and recorded results retain their historical identifiers so their checksums remain verifiable.

The frozen sample now has a completed **AI-only pilot**, recorded separately in [results-ai.json](results-ai.json), [labels-ai.csv](labels-ai.csv) and [AI provenance](ai/provenance.json). Human ratings remain pending; [labels.csv](labels.csv) and [results.json](results.json) are untouched. AI judgments are a proxy, not human validation. Preparation and scoring require no application model API calls.

## AI-only pilot summary

AI reviewers rated 27/30 random accepted claims fully supported. Usefulness was 9/10 top versus 0/10 random for investment, and 10/10 versus 10/10 for the AI team. Useful-to-either-audience source items were 3/20 excluded (5 unclear; bounds 15–40%) and 5/10 unresolved (4 unclear; bounds 50–90%); complete-cohort rates remain null where judgments are unclear. These are small descriptive samples, not overall recall or production uplift. See the [detailed report](../docs/EVALUATION_REPORT.md) for attribution, novelty, action denominators and concrete failures.

To reproduce the separate AI result:

```bash
python3 scripts/eval-score.py --labels eval/labels-ai.csv --output eval/results-ai.json
```

The [fresh ten-item offline prompt check](holdout/README.md) is also complete: AI-rated support was 8/10 before and 10/10 after, with two preferences for the revision and eight ties. This tests claim repair in isolation, not production uplift.

## Human review

1. Read [the rubric](protocol.md), then open [the review packet](review-packet.md).
2. Fill [labels.csv](labels.csv), matching its opaque review IDs to the packet. Set `evaluator_type` to `human` and use one stable `evaluator_id` for your review. Never attribute AI-written labels to a human.
3. For each finding, rate support, attribution, date/number correctness, novelty, usefulness for each audience and the sensibility of each proposed action. For source-only items, fill only the two audience usefulness ratings. Add a short explanation for failures, low usefulness or uncertainty.
4. Read the full linked source whenever the excerpt is insufficient. Use `unclear` rather than guessing; `not_applicable` is available for action ratings when no action is supplied.
5. Save the complete CSV, then run the command below. Keep the original completed file unchanged if you later make corrections; use a new filename for a revised review.

There are **94 unique items: 64 findings and 30 source-only items**. The scorer reuses ratings where samples overlap. Do not open `private-selection.json` until your ratings are locked: it contains the sample groups, system scores and rank order. The packet hides these structured signals, but verbatim proposed actions can contain routing clues such as “add to the digest”; blinding is therefore partial.

## Score

From the repository root:

```bash
backend/.venv/bin/python scripts/eval-score.py \
  --labels eval/labels.csv --output eval/results.json
```

Python 3 with its standard library is sufficient; use `python3` in place of the local virtual environment if needed. No database or model API is needed for scoring.

Blank labels produce `awaiting_review` and null metrics. Incomplete, malformed or incompatible inputs do not produce quality scores. Completed `unclear` ratings remain visible and produce explicit bounds instead of being silently dropped. AI-only reviews must use a separate label file and output, for example `labels-ai.csv` and `results-ai.json`; they are a proxy, not human ground truth.

## After scoring

Use [the evaluation report](../docs/EVALUATION_REPORT.md) to record the results, concrete failure examples and limitations. Make one focused improvement only if the results demonstrate a consequential failure pattern. Any claim of improvement needs new outputs and a fresh, non-overlapping review sample; correcting the examples already examined is not a held-out evaluation.
