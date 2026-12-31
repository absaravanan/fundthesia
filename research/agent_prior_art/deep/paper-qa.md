# paper-qa (PaperQA2): code-level deep dive (2026-11-13)

## 1. Facts
- **Repo:** Future-House/paper-qa. About 9.6k stars. Last commit 2026-10-25 (PyPI trusted publishing). Pushed 2026-11-09.
- **Licence:** Apache-2.0 (LICENSE file checked).
- **Language:** Python.
- **Main dependencies:**
  - `litellm` (via `fhlmi`), `fhaviary` (the agent environment framework), `tantivy` (full-text index), `pybtex`, `tiktoken`, `pydantic-settings`, `numpy`;
  - PDF readers ship as separate packages: pypdf, pymupdf, docling, nemotron.
- **Size of core files:**
  - `src/paperqa/docs.py` (721)
  - `core.py` (400)
  - `prompts.py` (241)
  - `settings.py` (1267)
  - `types.py` (1383)
  - `agents/*` (about 2.2k)

## 2. Architecture map
```
Docs (docs.py)  ── aadd/aadd_texts: parse → chunk (5000 chars, 250 overlap) → embed → texts_index (NumpyVectorStore)
   ├─ retrieve_texts(query,k)        MMR search, fetch_k = 2k                       docs.py:456
   ├─ aget_evidence(session)         retrieve evidence_k=10 → map_fxn_summary ×N    docs.py:492
   │      core._map_fxn_summary      per chunk: summary LLM → Context{context, score 0-10, id=pqac-xxxxxxxx}
   └─ aquery(session)                Settings.context_serializer → qa_prompt → answer → citation post-processing
Agent layer (agents/)
   PaperQAEnvironment (env.py)  aviary Environment; tools from agents/tools.py:
      paper_search (tantivy index, agents/search.py) · gather_evidence · gen_answer · complete(has_successful_answer) · reset
   run_agent (main.py): agent_type = ToolSelector LLM | ldp agent | "fake" (deterministic order)
Metadata clients (clients/): crossref, semantic_scholar, openalex, unpaywall, retractions, journal_quality
```
- `PQASession` holds the question, contexts, raw and formatted answer, token counts and cost.
- `EnvironmentState.status` is fed back to the agent after every tool call. It is a string such as "Paper Count=… | Relevant Papers=… | Current Evidence=… | Current Cost=$…".

## 3. Components worth reusing

### A. Scored evidence summaries, the "RCS" step (`core._map_fxn_summary`, `prompts.summary_json_system_prompt`)
- **What it does.** Each retrieved chunk is summarized *with respect to the question* by the cheap `summary_llm`, which must return JSON `{"summary": "...", "relevance_score": 0-10}`. The system prompt says that an irrelevant chunk gets an empty summary and a score of 0.
- **Non-JSON mode.** It asks for "Not applicable" or a summary followed by an integer 1–10 on the last line, which `extract_score` parses.
- **Filtering.** Contexts with `score > 0` are kept, deduplicated by hash. `map_fxn_summary` retries once and appends the prior failure message to the prompt ("In a prior attempt, we failed with…"); after that it returns `None`.
- **Context IDs.** `Context.id = "pqac-" + 8-char hash(question + context[:500])`. These are stable, content-addressed citation keys.
- **Cleaning.** Before the summary goes to the answer LLM, citations that collide with the grounded keys are stripped from it (`strip_citations`).
- **Maps to:**
  - **extract**: an `Insight` candidate per story chunk, with a relevance score per thesis or watch topic;
  - **deep dive**: the evidence-gathering tool.
- **Adopt:** reimplement (it is a small function) with our `Insight` schema plus `relevance_score`. Run it through the batched cheap triage model. **S.**

### B. Context serializer with cutoff and top-k (`settings.Settings.context_serializer`)
- **What it does.**
  1. Sort contexts by `(-score, name)`.
  2. Take `answer_max_sources=5`.
  3. Drop anything below `evidence_relevance_score_cutoff=1`.
  4. Format each as `"{id}: {summary}\nFrom {citation}"` and append `Valid Keys: id1, id2…`.
- **Grouping.** It can group contexts under their sub-question with `group_contexts_by_question`, which is useful when a supervisor fans out.
- **Maps to:** the digest writer input, so the LLM sees only the top-scored, verified insights with their IDs.
- **Adopt:** copy the logic. **S.**

### C. Refusal when evidence is insufficient
- **What it does.** Refusal happens at three levels:
  1. **Deterministic.** If the serialized context is empty (no contexts survived the cutoff), `aquery` returns `"I cannot answer this question due to insufficient information."` *without calling the LLM*.
  2. **Prompted.** `qa_prompt` instructs the model to reply with `CANNOT_ANSWER_PHRASE` when the context is insufficient.
  3. **Agent level.** `complete(has_successful_answer: bool)` makes the agent declare itself certain or unsure. With `max_answer_attempts`, exceeding the cap ends the run with `has_successful_answer=None`.
- **Maps to:**
  - verify and route: an empty context after verification means no alert and no memo section, decided by code;
  - the deep dive should set an `unsure` flag that the UI shows.
- **Adopt:** copy the pattern. **S.**

### D. Citation key post-processing (`types.PQASession.populate_formatted_answers_and_bib_from_raw_answer`, `utils.get_citation_ids`)
- **What it does.**
  1. Find all parentheticals with a stack-based matcher.
  2. Pull out `pqac-[a-zA-Z0-9]{8}` keys with a regex.
  3. Map each key to its doc name and deduplicate in order.
  4. Rewrite the parenthetical to readable names.
  5. Build a numbered bibliography of only the *cited* contexts.
  6. **Strip any key not among the provided contexts.** These are hallucinated citations.
- **Prompt support.** `CITATION_KEY_CONSTRAINTS` lists valid forms such as `(pqac-a, pqac-b)` and invalid ones such as "and", ";" or "Author et al.". `EXAMPLE_CITATION` is removed from the output if the model echoes it.
- **Maps to:** the digest and memo writers. Every claim cites an `ins-xxxxxxxx` key, and code resolves keys to stored evidence and drops unknown ones. This is our deterministic citation check.
- **Adopt:** copy and adapt. It is about 60 lines in total. **S.**

### E. Agent tools with status feedback (`agents/tools.py`)
- **Tools:**
  - `paper_search(query, min_year, max_year)` keeps an offset per `(query, year)`, so repeating a call pages further. The docstring allows at most two repeats.
  - `gather_evidence(question)` swaps in the sub-question, runs `aget_evidence`, and returns "Added N pieces of evidence" plus the top `agent_evidence_n` summaries and the status.
  - `gen_answer`.
  - `complete`.
- **Guidance in docstrings.** The tool docstrings encode the policy, for example "aim for at least five pieces of evidence from multiple sources before" answering.
- **Deterministic mode.** `run_fake_agent` is a fixed pipeline with no agent: 3 LLM-proposed searches, then gather, then answer, then complete. This matches our rule that code orchestrates and the LLM reads.
- **Maps to:** the deep-dive agent's toolset, where search maps to our insight base and connectors. The status line, including cost, is a good budget signal.
- **Adopt:** reimplement as LangGraph tools. **M.**

### F. Document metadata and quality enrichment (`clients/`)
- **What it does.** Crossref, Semantic Scholar and OpenAlex supply DOI, citation count and venue. Retraction Watch data is downloaded from Crossref Labs, and a journal-quality CSV is applied. All of this goes into `formatted_citation`.
- **Maps to:** arXiv/paper ingest for the AI-team audience: whether a paper has citations or a venue, and whether it was retracted.
- **Adopt:** idea. Use OpenAlex and Semantic Scholar directly in our arXiv connector. **S.**

### G. Indexing (`agents/search.py`)
- **What it does.**
  - A tantivy full-text index over the paper directory: a schema of stored text fields, a file hash used to skip unchanged files, failed documents marked, and pickled or zlib-compressed `Docs` stored per file.
  - Inside `Docs`, embeddings are searched with MMR (`texts_index_mmr_lambda`).
- **Our equivalent.** We use Postgres (tsvector plus pgvector), so this is idea-only.

## 4. Prompt and schema patterns worth copying
- **Summary prompt.** "Do not directly answer the question, instead summarize to give evidence", together with "report specific numbers, equations, or direct quotes (marked with quotation marks)" and a length budget ("about 100 words"). The quotation-mark rule is what lets our verify step string-match quotes.
- **`answer_iteration_prompt_template`.** When re-answering, the model may use only keys that are present in the *current* context, even if a prior answer cited others.
- **`select_paper_prompt`.** "Return a list of keys… Return 'None' if no papers are applicable." This makes a cheap list-filter call.
- **Schema:** `Context{id, context, question, text→doc, score, **extras}`. Extras from the JSON, such as `used_images`, flow through into the serializer format string.
- **Eval prompt (LitQA).** Questions are multiple choice. The "insufficient information" option and the precision/accuracy split come from aviary.litqa and the PaperQA2 paper; this repo has only the templates. The grader prompt maps the free-text answer to a single letter, or to '0' if it is blank or ambiguous. This lets the metrics separate precision (correct out of answered) from accuracy (correct out of all), so refusal is rewarded rather than punished.

## 5. Pitfalls and anti-patterns
- **The `post` prompt doubles the answer.** In `aquery`, `answer_text = post.text`, then `answer_text = f"{answer_text}\n\n{post.text}"`. This is a real bug.
- **`gather_evidence` mutates shared state.** It swaps `state.session.question`, and its own TODO notes that this makes parallel calls unsafe.
- **Default scoring when there is no summary LLM.** The score defaults to 5 ("the only default I could come up with"), so the cutoff no longer filters anything.
- **The summary LLM runs on every retrieved chunk.** With `evidence_k=10` per sub-question this is N calls, which is fine for papers but expensive at our ingest volume. Use it only after triage.
- **Heavy settings surface.** Pydantic settings run over 1.2k lines, with named JSON configs (`fast.json`, `high_quality.json`, and tier rate-limit files), so behaviour depends on which config is loaded.
- **litellm dependency.** A release-pin comment says one litellm version was compromised. Pin exactly.

## 6. Licence compatibility
Apache-2.0. The citation post-processor, serializer and prompts can be copied with attribution and a modification notice. LitQA2 data lives in a separate repo (LAB-Bench, aviary-paper-data); check that licence before reuse. We need only the method.
