# virattt/dexter — code-level deep dive

## 1. Facts
- **Stars:** ~27.8k. **Last commit:** 2026-09-23 (bump `@langchain/anthropic` 1.5.11). **Language:** TypeScript (Bun runtime).
- **Licence:** README says "MIT License" but there is **no LICENSE file**, and `package.json` has no `license` field. Treat it as MIT-intended but unverified. Copying code is legally weak, so prefer reimplementing the ideas.
- **Deps:** LangChain JS (`@langchain/core`, anthropic/openai/google-genai/ollama, exa, tavily), `langsmith`, `zod`, `better-sqlite3` (memory index, FTS5), `croner`, `playwright`, `@mozilla/readability`+`turndown` (fetch), `baileys` (WhatsApp gateway), `pi-tui`.
- **Data:** Financial Datasets API (`src/tools/finance/api.ts`).

## 2. Architecture map
- `src/agent/agent.ts` `Agent.run()`: async-generator ReAct loop. **The README's "plan / execute / self-validate" no longer exists as separate phases.** The current code is: call model → if no tool calls, final answer → else execute tools → compact → repeat. `DEFAULT_MAX_ITERATIONS = 10`.
- `src/agent/scratchpad.ts`: append-only JSONL per query + soft tool limits.
- `src/agent/microcompact.ts`, `compact.ts`, `utils/tokens.ts`, `utils/tool-result-storage.ts`, `utils/tool-result-budget.ts`: context management.
- `src/agent/tool-executor.ts`: partitions tool calls into concurrent batches by `concurrencySafe`, plus a permission/approval engine (`src/permissions/`).
- `src/tools/registry.ts`: `RegisteredTool {name, tool, description (rich, with when-to/when-not-to), compactDescription, concurrencySafe}`.
- `src/tools/finance/get-financials.ts`: **LLM-routed meta-tool**. An inner LLM call with the finance sub-tools bound picks the endpoints, which run in parallel with timeouts, and the results are merged with `sourceUrls`.
- `src/tools/subagent/`: `spawn_subagent` with types `general-purpose|research|analysis`. Each has a worker prompt, a read-only tool allow-list and `maxIterations: 8`. Depth is 1 (`SUBAGENT_DISALLOWED_TOOLS` includes `spawn_subagent`).
- `src/memory/`: markdown memory files indexed in SQLite (chunks + FTS5 + embedding cache). Hybrid search, MMR, temporal decay.
- `src/cron/`: job store, schedule, executor, heartbeat suppression → WhatsApp delivery via `src/gateway/`.
- `src/evals/`: LangSmith dataset + rubric LLM judge.
- `src/skills/`: `SKILL.md` (gray-matter front-matter) for `dcf`, `write-memo`, `x-research`, loaded via the `skill` tool.

## 3. Reusable components

### A. Atomic-rubric LLM judge (best piece)
- **File:** `src/evals/evaluator.ts` (`buildJudgePrompt`, `scoreJudgeOutput`), dataset `src/evals/dataset/finance_agent.csv` (236 rows: `Question, Answer, Question Type, Expert time, Rubric`).
- **Mechanics:**
  - Each example carries a rubric list `[{operator: "correctness"|"contradiction", criteria}]`.
  - The judge returns zod `{correctness:[{id,passed,rationale}], contradictions:[…], comment}`.
  - Scoring: `score = 0 if any contradiction passed else passed_correctness / n_correctness`.
  - A missing id counts as failed ("Judge did not return this criterion").
  - Judge rules: accept equivalent units and rounding; do not penalise extra context; return every id exactly once.
- **Sampling:** `src/evals/sampling.ts` `selectStratifiedSample`: a seeded shuffle per `Question Type`, one per type first, then fill from the rest. Run names encode `datasetHash`, sample size and seed (`run.ts`), so runs are reproducible.
- **Our stage:** eval of extract (Insight vs gold facts) and digests. The "contradiction ⇒ 0" rule matches our "verified or dropped" stance. A cross-family judge model fits.
- **Adopt:** reimplement in Python with Pydantic + MLflow `evaluate` (custom metric) instead of LangSmith. **Effort: S.**

### B. Soft loop detection in the scratchpad
- **File:** `src/agent/scratchpad.ts` `canCallTool`, `findSimilarQuery`, `formatToolUsageForPrompt`.
- **Mechanics:**
  - `maxCallsPerTool = 3` and `similarityThreshold = 0.7`.
  - Similarity is the Jaccard of lowercase word sets, keeping only words longer than 2 chars.
  - Never blocks. It returns warnings ("very similar to a previous call… consider (3) acknowledging the data limitation") that are injected as a `HumanMessage` after each turn.
  - Every `init`, `tool_result` and `thinking` entry is appended to `.dexter/scratchpad/<ts>_<md5(query)[:12]>.jsonl`.
- **Our stage:** deep-dive agent and analyst chat (LangGraph). A pre-model hook adds a usage summary. The JSONL is also our audit trail per run (MLflow artifact).
- **Adopt:** reimplement (~60 lines). **Effort: S.**

### C. Three-layer context control
- **Layer 1, per-result cap:** `MAX_TOOL_RESULT_CHARS = 50_000`. Oversized results are persisted to disk and replaced by a `PREVIEW_CHARS = 2_000` preview plus the file path. Per-turn total is capped at `MAX_TURN_RESULT_CHARS = 200_000`.
- **Layer 2, microcompact:** when there are more than 8 compactable ToolMessages (`COUNT_TRIGGER_THRESHOLD = 8`) or more than 80k tokens, older results are replaced with `[Old tool result content cleared]`, keeping the last 4. Older reasoning is also stripped (`stripOldThinking(messages, 2)`).
- **Layer 3, full compaction** (`compact.ts`): at `CONTEXT_THRESHOLD = 100_000`, a fast model summarises into 9 sections: query/intent, key concepts, data retrieved, errors/retries, analysis progress, **Numerical Data (all numbers)**, pending data needs, current state, next steps. The model must answer as text only (`<analysis>` then `<summary>`). It stops after 3 consecutive failures, and skips when there are fewer than 3 tool results.
- **Overflow:** a context-overflow error keeps the last 3 rounds, with up to 2 retries.
- **Our stage:** deep-dive agent and chat. LangGraph has `trim_messages` and summarisation nodes, but the 9-section prompt and the "keep all numbers" rule are worth copying as a prompt. **Effort: M.**

### D. Pre-compaction memory flush
- **File:** `src/memory/flush.ts`.
- **Mechanics:** before compaction, ask the model for durable facts as bullets. The sentinel `NO_MEMORY_TO_FLUSH` means skip. The result is appended to the daily `YYYY-MM-DD.md` memory.
- **Retrieval:** `search.ts` does hybrid vector 0.7 / FTS 0.3, falling back to full weight on whichever path ran. Then MMR (`lambda 0.7`), then temporal decay `exp(-ln2/30d · age)`, with evergreen files exempt (`temporal-decay.ts`, ported from Openclaw, MIT).
- **Our stage:** analyst chat memory (PM preferences, dismissed alerts). The decay+MMR reranker is also directly usable for story retrieval in the deep dive. **Effort: S** (rerank), **M** (memory).

### E. Cron + heartbeat suppression (alert noise control)
- **Files:** `src/cron/types.ts`, `executor.ts`, `src/gateway/heartbeat/suppression.ts`.
- **Mechanics:**
  - `CronSchedule = at | every | cron(expr, tz)`, plus `ActiveHours {start,end,tz,daysOfWeek}`.
  - `fulfillment: keep | once | ask` (`once` auto-disables after the first real alert).
  - The prompt appendix requires exactly `HEARTBEAT_OK` if the condition is not met.
  - Suppression reasons: `ok-token | empty | duplicate (same text within 24h) | no-action` (regexes such as `no action needed`, `nothing to report`, `everything looks fine`).
  - Error backoff: 30s → 1m → 5m → 15m → 60m. A one-shot gets 3 retries. Jobs are disabled after 3 schedule errors.
- **Our stage:** route/alert and digests. Procrastinate already schedules, so copy the **sentinel + suppression + 24h duplicate + active-hours** layer for the "nothing material" digest and the watch-condition alerts in chat ("tell me when OpenAI posts a Dev Day date"). **Effort: S.**

### F. LLM-routed meta-tool + tool registry metadata
- `get_financials`: one natural-language tool hides about 10 endpoints. The router prompt sets the ticker map, date inference ("last quarter → report_period_gte 3 months ago") and "smallest limit that answers".
- **Our stage:** MCP-out server and chat tools. Expose `search_stories(query)` that routes internally, so the outer agent's tool list stays small. The `concurrencySafe` flag per tool is a good pattern. **Effort: M.**

### G. Skills worth reading
- **`write-memo`:** variant view, falsifiable bullets (`**[Claim]** — [evidence number]. *Wrong if [observable falsifier].*`), Bear/Base/Bull table with probability and an asymmetry check (flag if upside/downside < 2x), a steelmanned bear ("if the bear reads weaker than bull, rewrite"), 3–5 kill/confirm KPIs, and a **mandatory self-critique pass** before rendering.
  - **Maps to:** the deep-dive output template and the thesis "wrong if" field.
- **`dcf`:** Gordon terminal value at 2.5%, a 3×3 sensitivity table (WACC ±1% × g 2.0/2.5/3.0), and a sanity cross-check against FCF/share × 15–25. It is less relevant to us (labs are private).

## 4. Prompt patterns to copy
- Compaction "Numerical Data — do not omit any numbers" section.
- Sentinel tokens (`HEARTBEAT_OK`, `NO_MEMORY_TO_FLUSH`) plus a code-side fuzzy check for "dismissive" phrasing. This is cheaper than a second LLM call.
- The subagent `WORKER_PREAMBLE`: "your final message is returned verbatim… state findings, not a description of what you did."
- Soft-limit warnings that suggest the exit ("acknowledge the data limitation") instead of a hard stop.

## 5. Pitfalls
- README claims (planning, self-validation) have drifted from the code. Verify features before citing them.
- Loop detection is only advisory. With `maxIterations = 10`, a stuck model ends with the generic "Reached maximum iterations" and no partial answer.
- Jaccard on words longer than 2 chars treats "NVDA Q3 revenue" and "NVDA Q4 revenue" as near-duplicates (the Q3/Q4 tokens are dropped).
- Suppression state is in memory, so the 24h duplicate guard resets on restart. The `NO_ACTION_PATTERNS` regex can suppress a real alert that says "no significant change in guidance…".
- The memory flush prompt targets personal-finance PII (accounts, 401k). That is a privacy smell for an enterprise.
- Hardcoded `DEFAULT_MODEL='gpt-5.6-sol'`, and the cache and memory are local files under `.dexter/`. It is single-user, not multi-tenant.
- The eval uses only final-answer rubrics, with no trajectory or cost metrics.

## 6. Licence
MIT is stated in the README only, with no LICENSE file. **Reimplement the ideas** (all the components above are small). If copying verbatim, ask upstream or cite the README licence and keep attribution. `temporal-decay.ts`/`mmr.ts` are ported from Openclaw (MIT).
