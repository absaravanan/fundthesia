# Captured-source investigation agent

The `insights.analyse` workflow step now runs a bounded tool-using investigation before synthesis when `research_decisions.investigation_enabled` is true. Each turn is a typed LLM action through the existing workflow gateway. The model chooses what to investigate, which tool to use, and whether the result warrants further synthesis. It can return no new finding.

The available tools are:

- `search_sources`: embedding retrieval from a bounded pool of sources attached to eligible findings and retained observations in the same workspace and research namespace. Retrieval selects candidates; it does not decide relevance.
- `read_source`: read a bounded passage of an immutable source version, with character offsets and publication/capture chronology.
- `read_evidence`: read an existing eligible source quote from the supplied dossier.
- `capture_quote`: store an exact substring of a source passage already read, retaining the original source ID, offsets, model-action receipt, and immutable source provenance.
- `finish`: choose a typed disposition of `synthesize`, `no_finding`, or `needs_evidence`, and explain the result or remaining evidence gap. A no-finding decision ends processing without new claims; missing evidence remains pending. The subsequent synthesis call still has to produce typed, cited claims and pass the existing integrity, assessment, support-review, and publication gates.

There are no network, messaging, portfolio-write, or arbitrary execution tools. Live reads are restricted to source versions captured by the run cutoff. Historical and retrospective reads use the existing immutable snapshot selector, including the retrospective capture cutoff. Later-captured retrospective content is explicitly labelled; it does not establish historical live detection. Changed source content cannot be captured as though it were the passage the agent read. Existing workspace/owner scoping and evidence ownership remain in effect.

The pack exposes the investigation prompt and model profile, enabled flag, round count, source candidate limit, search result limit, passage length, quote count, and USD budget. Default limits are six rounds, 60 candidate sources, six search results, 8,000 characters per read, six captured quotes, and $0.05 for the investigation. The enclosing workflow budget also applies. The local budget narrows the existing active budget and preserves its spend accounting. Budget refusal, unavailable embeddings/models, unresolved source versions, and unfinished investigations remain pending; there is no heuristic research fallback.

Each action records its typed arguments, model call receipt, result digest, and source/evidence references in the step detail. The final synthesis receipt binds the enlarged dossier and investigation observations. Source text remains untrusted; observations and relevance opinions are not new factual authority. The system only accepts additional factual citations through exact source-bound quotes.
