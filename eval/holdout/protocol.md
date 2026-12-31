# Fresh AI-only prompt check

Declared before holdout outputs are generated. This is a small offline Codex experiment, not a production-provider replay or human validation.

Select ten accepted findings using seed 20261130 from the original eligible population, excluding every primary-review finding and source (and shared story where available). Freeze inputs before generation. Do not select only known failures.

Two fresh-context Codex agents apply the old and new claim-repair prompts separately to identical findings, verbatim citation passages and the same generic review request: "Check factual support and scope against the supplied passages; repair only as needed." No external research. Save one JSON object per item with claim, investment_take, ai_team_take and limitations; empty claims are abstentions.

A third fresh-context AI reviewer receives sources and shuffled opaque candidate pairs, without prompt versions, ranking or primary labels. Rate each claim as supported, partly, unsupported or unclear; essential_qualifiers_preserved as yes/no/unclear; record abstentions, actionability loss and brief evidence. Do not reward deleting all useful content. Report counts and paired wins/ties/losses; no significance or population-uplift claim. Preserve every input, raw output, label, pairing key and hash. One sample and one generation per arm; no tuning after seeing holdout labels.

The only change is retaining claim-critical qualifications inline instead of moving all qualifications to limitations. No scoring/routing rules change. The repository prompt is updated locally; existing demo results are not regenerated. Exact Codex model snapshot is unavailable and these judgments may share model biases. A null result is reported as such.
