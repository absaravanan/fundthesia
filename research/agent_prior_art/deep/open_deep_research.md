# open_deep_research: code-level deep dive (2026-11-13)

## 1. Facts
- **Repo:** langchain-ai/open_deep_research. About 12.7k stars. Last commit 2026-08-10, a dependabot bump. The real development stopped around Aug 2025, so the repo is effectively frozen.
- **Licence:** MIT (LICENSE file checked).
- **Language:** Python.
- **Main dependencies:**
  - `langgraph>=0.5.4`, `langchain-*` provider packages, `langchain-mcp-adapters`;
  - search: tavily, exa, linkup, duckduckgo, arxiv, azure-search;
  - `langsmith` for evals.
- **Size:** the core is about 1.4k lines in three files:
  - `src/open_deep_research/deep_researcher.py` (718)
  - `prompts.py` (367)
  - `utils.py` (925)
- **Other code:** `src/legacy/` holds the older plan-and-execute and multi-agent variants. `src/security/auth.py` is LangGraph Platform auth.

## 2. Architecture map
```
deep_researcher (StateGraph AgentState)                       deep_researcher.py:700-719
  clarify_with_user ──Command──► write_research_brief ──► research_supervisor ──► final_report_generation ──► END
        └─(need_clarification)──► END (question returned as AIMessage)

research_supervisor = supervisor_subgraph (SupervisorState)
  supervisor (LLM bound to ConductResearch, ResearchComplete, think_tool) ⇄ supervisor_tools
     supervisor_tools: asyncio.gather(researcher_subgraph.ainvoke(topic) × ≤max_concurrent_research_units)

researcher_subgraph (ResearcherState, output=ResearcherOutputState)
  researcher (LLM + search tools + MCP tools + think_tool) ⇄ researcher_tools ──► compress_research ──► END
```
- **State** (`state.py`):
  - `AgentState` holds `supervisor_messages`, `research_brief`, `notes` and `raw_notes`.
  - `override_reducer` appends by default, but replaces the value when it is given `{"type":"override","value":...}`. This is how the graph resets message lists between phases.
- **Configuration** (`configuration.py`, a Pydantic `Configuration.from_runnable_config`). Defaults:
  - `max_concurrent_research_units=5`
  - `max_researcher_iterations=6`
  - `max_react_tool_calls=10`
  - `max_content_length=50000`
  - separate models for summarization (gpt-4.1-mini), research, compression and final report
- One `configurable_model = init_chat_model(configurable_fields=("model","max_tokens","api_key"))` is reused, with `.with_config()` per role.

## 3. Components worth reusing

### A. Supervisor with parallel researcher sub-graphs (`supervisor`, `supervisor_tools`, `researcher_subgraph`)
- **Tools.** The supervisor sees three tools: `ConductResearch(research_topic: str)`, `ResearchComplete()` and `think_tool(reflection)`. The first two are Pydantic models used as tools.
- **Fan-out.** `supervisor_tools` caps fan-out at `max_concurrent_research_units`. Calls over the cap get an error `ToolMessage` back, not silent dropping:
  ```python
  allowed = calls[:cfg.max_concurrent_research_units]
  overflow = calls[cfg.max_concurrent_research_units:]
  tasks = [researcher_subgraph.ainvoke({"researcher_messages":[HumanMessage(c["args"]["research_topic"])], ...}, config) for c in allowed]
  results = await asyncio.gather(*tasks)
  ```
- **Exit conditions:** iterations exceed the cap, there are no tool calls, or `ResearchComplete` is called.
- **Isolation.** Each researcher gets only its topic, never the sibling context.
- **Maps to:** the deep-dive agent. The supervisor splits "what did lab X ship and what does it mean for ticker Y" into topics such as model release, hiring signals and compute deals, and runs them in parallel.
- **Adopt:** reimplement on LangGraph 1.0 with our Postgres checkpointer. The graph shape is about 150 lines. Prefer `Send` or a subgraph per topic so each researcher is checkpointed; ODR calls `ainvoke` inside a node, which loses per-researcher checkpoints. **M.**

### B. Clarification step (`clarify_with_user`)
- **What it is.**
  - Structured output `ClarifyWithUser{need_clarification, question, verification}`.
  - The prompt says to ask only when acronyms or terms are unknown, and to almost never ask a second time.
  - It can be switched off with `allow_clarification`.
- **Mechanism.** It does **not** use `interrupt()`. It ends the graph and returns the question as an `AIMessage`, and the next user turn restarts from `START`.
- **Maps to:** the analyst chat and the deep-dive trigger from the UI.
- **Adopt:** reimplement with `interrupt()` and our HITL inbox, so the run resumes from the checkpoint. **S.**

### C. Research brief (`write_research_brief`)
- **What it is.**
  - The messages are rewritten into one first-person `ResearchQuestion.research_brief`.
  - Rules: include every user preference; mark unstated dimensions as open-ended instead of inventing them; prefer primary sources.
  - The brief becomes the supervisor's `HumanMessage`. `supervisor_messages` is reset with the override reducer.
- **Maps to:** the deep-dive input. Our version should fill the brief from the register: the lab, its people, the exposure map (lab to ticker) and the thesis IDs T1–T16. It should not come from chat alone.
- **Adopt:** copy the prompt structure. **S.**

### D. Two-level compression
- **Level 1, per page** (`utils.summarize_webpage`, `summarize_webpage_prompt`):
  - each search hit (up to 50k chars) is summarized by a cheap model into `Summary{summary, key_excerpts}`, targeting 25–30% of the original length, with up to 5 verbatim excerpts;
  - there is a 60 s `asyncio.wait_for`, and on timeout or error the raw content is returned.
- **Level 2, per researcher** (`compress_research`):
  - when a researcher finishes, a compression model rewrites its whole message history into findings;
  - the prompt says to keep everything verbatim, cite inline, and end with a `### Sources` list numbered `[1] Title: URL` without gaps;
  - on a token-limit error it drops messages up to the last AI message and retries (3 attempts).
  - `raw_notes` (the concatenated tool and AI message text) is carried separately. Only the evaluator uses it.
- **Maps to:**
  - Level 1 is our triage/extract on long documents. `key_excerpts` resembles our verbatim evidence, but ODR never checks it.
  - Level 2 is the hand-off from a deep-dive researcher to the writer.
- **Adopt:** copy the prompts. For Level 2, keep the structured `Insight` IDs instead of free text. **S.**

### E. Final report with citations (`final_report_generation`)
- **What it is.** One call over `research_brief`, the messages and the joined `notes`.
- **Fallback.** On a token-limit error, findings are truncated to `model_token_limit*4` characters, then cut by 10% on each retry.
- **Citations.** The rules repeat the numbered scheme: each URL gets one number and there is a `### Sources` list. Nothing renumbers or validates the citations after the model writes them.
- **Maps to:** the PM digest and the deep-dive memo.
- **Adopt:** idea only. We need citation IDs that resolve to stored evidence rows. **S.**

### F. Evaluation harness (`tests/run_evaluate.py`, `tests/evaluators.py`, `tests/pairwise_evaluation.py`, `tests/extract_langsmith_data.py`)
- **Benchmark.** Deep Research Bench: 100 PhD-level tasks, 50 English and 50 Chinese. The leaderboard metric is RACE, a Gemini judge that compares each report to expert reference reports. ODR scores:

  | Run | RACE |
  |---|---|
  | GPT-5 | 0.4943 |
  | defaults (gpt-4.1) | 0.4309 at **$45.98** and 58M tokens for 100 tasks |
  | Claude Sonnet 4 | about $187 |

- **Workflow.**
  1. `client.aevaluate(target, data="Deep Research Bench")` runs every task as a LangSmith experiment, with all config logged as metadata.
  2. `extract_langsmith_data.py` dumps the JSONL that DRB's own harness scores.
- **Internal evaluators** (structured-output judges, normalised to 0–1):
  - `OverallQualityScore`: six 1–5 dimensions (research_depth, source_quality, analytical_rigor, practical_value, balance_and_objectivity, writing_quality);
  - relevance, structure, correctness against a reference;
  - **groundedness**: the judge lists `claims[{claim, grounded: bool}]` against `raw_notes`, and the score is grounded/total;
  - completeness.

  The judge prompt uses Anthropic `cache_control` with a 1 h TTL on the long context.
- **Pairwise check.** A head-to-head with Claude Opus and thinking; the judge returns `preferred_answer`.
- **Maps to:** our §8 evaluation of digests and deep dives. The claim-level groundedness score is exactly a metric we should report.
- **Adopt:** copy the evaluator schemas and run them through MLflow instead of LangSmith. **S–M.**

## 4. Prompt and schema patterns worth copying
- **Supervisor prompt** (`lead_researcher_prompt`). Sections:
  - `<Hard Limits>`: bias towards a single agent; stop when you can answer confidently; stop after N calls;
  - `<Scaling Rules>`: lists need one agent; comparisons need one agent per entity;
  - "sub-agents can't see other agents' work", so every topic must be standalone;
  - no acronyms in topics.
- **Researcher prompt.** Budgets of 2–3 searches for simple questions and up to 5 for complex ones, plus "stop immediately when" criteria.
- **`think_tool`.** A no-op tool that echoes the reflection back. It forces an explicit gap analysis between tool calls. It is cheap and works across providers.
- **Schemas:**
  - `ClarifyWithUser`, `ResearchQuestion`, `ConductResearch` (whose description asks for at least a paragraph), `Summary{summary,key_excerpts}`;
  - `GroundednessClaim{claim, grounded}`.

## 5. Pitfalls and anti-patterns
- **Errors are swallowed in the supervisor.** It reads `if is_token_limit_exceeded(e, ...) or True:`, so *any* researcher exception silently ends the research phase.
- **Failures are passed on as text.** A failed compression returns the string "Error synthesizing research report: Maximum retries exceeded", which the supervisor then treats as findings.
- **Truncation by characters.** The final-report fallback cuts findings at a character offset. It drops whole sources from the end and keeps no record of what was lost.
- **No validation that citations resolve.** Numbering is done by the LLM in two places (compression, then the final report), so the numbers from different researchers collide and are renumbered by an LLM again.
- **No checkpointing inside researchers**, because subgraphs are invoked with `ainvoke` inside a node. A crash loses all parallel work.
- **Clarification ends the run** instead of using `interrupt()`.
- **Model token limits are a hard-coded map** in `utils.get_model_token_limit`. New models fail on the first truncation path.
- **Cost.** About $0.46 per DRB task with gpt-4.1 and much more with Sonnet. Running this ad hoc would use up our €100 quickly. Cap the units (`max_concurrent_research_units` ≤3, `max_researcher_iterations` ≤3) and use a cheap summarizer.

## 6. Licence compatibility
MIT. Code and prompts can be copied freely with the copyright notice. The repo is built on LangGraph, so the graph code ports almost directly to ather's LangGraph 1.0 (`Command(goto=...)` and subgraphs are unchanged in 1.0).
