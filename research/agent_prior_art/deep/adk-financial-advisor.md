# google/adk-recipes — contrib/python/financial-advisor

## 1. Facts
- **Repo:** ~10.6k stars. **Last commit:** 2026-11-11 (repo and this folder). **Licence:** Apache-2.0 (LICENSE file + per-file headers). **Language:** Python. There are ports in TS, Go, Java and Kotlin under `contrib/*/financial-advisor`.
- **Deps** (`pyproject.toml`): `google-adk[gcp,otel-gcp]>=1.0`, `google-cloud-aiplatform[adk,agent-engines]`, `google-genai`, `a2a-sdk[http-server]`, `pydantic`, `gcsfs`. The model comes from env `MODEL_NAME`.

## 2. Architecture map (`contrib/python/financial-advisor/`)
- `app/agent.py`: `financial_coordinator = LlmAgent(instruction=FINANCIAL_COORDINATOR_PROMPT, output_key="financial_coordinator_output", tools=[AgentTool(data_analyst), AgentTool(trading_analyst), AgentTool(execution_analyst), AgentTool(risk_analyst)])`. Wrapped in `App(root_agent=…)`.
- `app/sub_agents/<name>/{agent.py,prompt.py}`. Each sub-agent sets `output_key` to write its final text into session state:
  - `data_analyst` → `market_data_analysis_output` (only tool: `google_search`)
  - `trading_analyst` → `proposed_trading_strategies_output`
  - `execution_analyst` → `execution_plan_output`
  - `risk_analyst` → `final_risk_assessment_output`
- `app/fast_api_app.py`, `app_utils/a2a.py`: FastAPI + A2A serving. `deployment/deploy.py` targets Agent Engine.
- `eval/test_integration.py` + `eval/data/{financial-advisor.test.json, test_config.json}`.
- **Control flow:** a conversational, linear 4-step script driven by the coordinator prompt (ask ticker → data → ask risk attitude and horizon → strategies → execution → risk). The sub-agents are invoked as tools, not via transfer.

## 3. Reusable components

### A. Data-analyst prompt: a freshness-bounded research report (best piece)
- **File:** `app/sub_agents/data_analyst/prompt.py`.
- **Mechanics:**
  - Typed inputs: `provided_ticker` (mandatory, "must not prompt the user"), `max_data_age_days` (default 7), `target_results_count` (default 10).
  - Process: iterative varied searches across focus areas (SEC filings 8-K/10-Q/10-K/Form 4, news, analyst actions, risks and opportunities, material events). Older items are excluded unless critical, and then age-noted. **"Source exclusivity: base the analysis solely on collected results."**
  - Fixed output sections:
    1. Exec summary (3–5 bullets)
    2. SEC/regulatory (or an explicit "none found")
    3. News + price context + sentiment with justification
    4. Analyst commentary (or "none")
    5. Risks / Opportunities
    6. References, each with `Title, URL, Source, Author, Date Published, Brief Relevance`
  - The header carries `Report Date`, `Information Freshness Target` and `Number of Unique Primary Sources`.
- **Our stage:** deep-dive agent template and the per-lab section of the weekly digest. The explicit "if none found, say so" per section is a good anti-hallucination device.
- **Adopt:** copy the structure into our deep-dive prompt and make `max_data_age_days` and the target count our parameters. Enforce "Date Published" in code against our story timestamps. **Effort: S.**

### B. `output_key` state passing between agent-tools
- Each sub-agent's final output lands in `session.state[output_key]`. The coordinator prompt then references "(from state key)".
- **Our stage:** LangGraph state channels already do this better: typed state fields, not prompt-referenced keys. **Adopt:** idea only. **Effort: n/a.**

### C. ADK eval-set format + `AgentEvaluator`
- **Test file schema** (`*.test.json`):
  ```
  {eval_set_id, name, description, creation_timestamp,
   eval_cases: [{eval_id, session_input, creation_timestamp,
     conversation: [{invocation_id, user_content:{role, parts:[{text}]},
       final_response:{parts:[{text}]},
       intermediate_data:{tool_uses:[{name,args}], intermediate_responses:[]}}]}]}
  ```
- **Criteria** (`test_config.json`): `{"tool_trajectory_avg_score": 1.0, "response_match_score": 0.7}`. That means an exact match of the expected tool call sequence (name + args) averaged per invocation, and ROUGE-style overlap ≥ 0.7 with the reference final response.
- **Runner:** `await AgentEvaluator.evaluate("app", "<eval/data dir>", num_runs=5)` under pytest-asyncio. It runs each case 5 times and asserts the averages meet the thresholds.
- **Our stage:** eval harness for the agents (digest, deep-dive, register agent), specifically **trajectory checks**. For example, the register agent must call `resolve_identity` before `create_person`, and the deep dive must call `get_story_evidence` before writing.
- **Adopt:** reimplement the two metrics in pytest + MLflow:
  - `trajectory_exact`: ordered match of tool names (+ key args) from the LangGraph trace.
  - `response_match`: ROUGE-L or embedding similarity.
  - Keep `num_runs` > 1 to measure variance.
  - Store cases in the same JSON shape (it is a reasonable de-facto format).
  - **Effort: S–M.**

### D. Disclaimer as a separate module
- `disclaimer.go/ts`, `LegalDisclaimer.kt`. A fixed compliance text that must be shown, which also appears in the eval expected response. For us this is a footer in PM digests ("not investment advice"). **Effort: S.**

## 4. Prompt patterns worth copying
- **Explicit I/O contract per sub-agent prompt:** `Agent Role`, `Tool Usage: exclusively X`, `Inputs (name: type, mandatory/optional, default)`, `Mandatory Process`, `Expected Final Output (structure)`. This is a clean template for our agent prompts.
- **Trading analyst** requires ≥5 strategies, each with `strategy_name, description_rationale, alignment_with_user_profile, key_market_indicators_to_watch, potential_entry_conditions, potential_exit_conditions_or_targets, primary_risks_specific_to_this_strategy`. The "indicators to watch" and "exit conditions" fields map onto the thesis "wrong if" and the catalyst watchlist.
- **Coordinator:** "at each step tell the user which subagent is being called and what input is required", which is useful UX for our analyst chat when it delegates to the deep dive.

## 5. Pitfalls
- **The eval is nearly vacuous.** The single case `intro_only` has 2 turns ("Hello…", "Yes please.") with `tool_uses: []`. It only tests that the canned intro and disclaimer are reproduced. `tool_trajectory_avg_score: 1.0` trivially passes when no tools are expected. **No test exercises analysis quality or citations.**
- **State keys are referenced only in prose.** The sub-agent prompts contain no `{market_data_analysis_output}` templating, so the coordinator LLM must copy state into the tool-call text. Data can be lost or paraphrased between steps.
- `response_match_score` (lexical overlap) penalises valid paraphrases and rewards boilerplate. Here it mostly measures the disclaimer.
- No structured outputs anywhere. Every sub-agent returns markdown, so nothing is machine-checkable.
- Freshness (`max_data_age_days`) is only requested in the prompt. No code checks the dates.
- The trading analyst gives personalised strategies (entry and exit) to end users, which is regulated-advice territory that only a disclaimer covers. Our system should stay at "signals + exposure", not "trade this".

## 6. Licence
Apache-2.0 is compatible. You may copy the prompts and eval JSON shape with attribution, keep the header, and note changes.
