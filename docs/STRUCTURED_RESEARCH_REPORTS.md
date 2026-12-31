# Structured research reports

Research reports can use an LLM-authored structured document instead of unrestricted Markdown. Each statement separates cited source premises, a conditional interpretation, an analyst-proposed test and a hypothetical falsifier. The renderer preserves those distinctions; it does not choose relevance, infer an investment view or manufacture a recommendation.

A statement's premises each name their own evidence IDs. The report reviewer receives those exact components, source quotes, section heading and report/source chronology. It checks the writer's classification rather than assuming that a field label makes its contents valid. A proposed procedure need not have been performed by a source author, but any factual premise embedded in that proposal still needs support. Numerical expressions, source access, citations and actor attribution remain gated.

The gateway's original raw-response digest and parsed-document digest bind the typed document to the observed writer call. The prose must equal the deterministic rendering of that document. The reviewer input binds this rendering, the declared components and each cited source. Successful products retain the structured document and original writer/reviewer call identities in their verification record. Changing the document, rendered text or raw response breaks that provenance. Earlier products keep their original bodies and attestations.

## Configuration

Frontier's `research_decisions` configuration exposes:

| Setting | Purpose |
|---|---|
| `report_structured` | Enable the typed document path. |
| `report_structured_prompt` | Writer prompt, initially `semantic_report_structured`. |
| `report_profile` | Writer model profile, independently configurable from other pipeline stages. |
| `report_review_profile` | Dedicated reviewer profile, separate from fund assessment profiles. |
| `report_selection_decisions` | Which existing model routes may enter the report: `alert`, `digest`, and optionally `investigate`. |
| `report_repair_attempts` | Bounded number of revisions after full validation. |

Investigation candidates remain investigations. Including them in a report does not change their route, turn them into alerts or establish an investment recommendation. Their inclusion lets a report explain a supported uncertainty and propose the next research action. Prior model audience takes, inferred exposure and suggested falsifiers are excluded from the factual writer brief.

The separate `report_review` and `report_writer` profiles use `anthropic/claude-sonnet-5.5`, low reasoning effort and an explicit output limit. It does not change `judge_a`, the fund reviewer, or existing fund-assessment fingerprints. Model names are configurable. The current dedicated profiles use the same family in separate calls, not independent assurance; changing families alone would not prove correctness. Actual resolved models and usage are recorded.

`report_source_only` retains the prior facts-only correction path. Legacy non-LLM packs retain their existing behavior. Both English and German component labels are supported. Invalid section names, ambiguous duplicate rendered statements, unknown citations and unavailable provenance remain failures rather than implicit fallbacks.
