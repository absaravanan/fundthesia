# RD-Agent (microsoft/RD-Agent): code-level deep dive

## 1. Facts
- About 15.4k stars. Last commit 2026-09-23 (release 1.0.0, #1286). Last push 2026-10-21.
- **Licence:** MIT (`LICENSE`, Copyright Microsoft). Python.
- **Main dependencies** (`requirements.txt`): litellm>=1.73, openai, pydantic-settings, pandas/numpy, pandarallel, langchain(-community), dill, fire/typer, loguru, tree-sitter, pymupdf/pypdf, azure-ai-formrecognizer. Qlib is run inside Docker (`rdagent/scenarios/qlib/docker`), not imported directly.

## 2. Architecture map
- `rdagent/core/`: the abstract R&D vocabulary.
  - `scenario.py: Scenario`: `background`, `get_source_data_desc`, `get_scenario_all_desc`, `get_runtime_environment`. The scenario is just text injected into every prompt.
  - `proposal.py`: `Hypothesis` (hypothesis, reason, concise_reason/observation/justification/knowledge), `ExperimentFeedback`/`HypothesisFeedback` (decision: bool, reason, observations, hypothesis_evaluation, new_hypothesis, acceptable, exception), and `Trace`. `Trace` holds `hist: list[(Experiment, Feedback)]`, `dag_parent: list[tuple[int,...]]` and `knowledge_base`. It also defines the ABCs `HypothesisGen`, `Hypothesis2Experiment`, `Experiment2Feedback`, `ExpGen`, `CheckpointSelector` and `SOTAexpSelector`.
  - `experiment.py`: `Task`, `Workspace`, `Experiment` (sub_tasks, based_experiments, result).
  - `knowledge_base.py`: a 30-line dill-pickled `__dict__` store.
  - `evolving_framework.py` / `evolving_agent.py`: CoSTEER, the inner "code until evaluators pass" loop.
- `rdagent/utils/workflow/loop.py: LoopBase` + `LoopMeta`. The metaclass collects the step methods of the class in definition order: `direct_exp_gen → coding → running → feedback → record`. `_run_step` dumps the full loop object with pickle after every step (`session_folder/{loop}/{step}_{name}`), so a run can resume from any step (`QuantRDLoop.load(path)`). Parallelism is capped by `RD_AGENT_SETTINGS.get_max_parallel()`.
- `rdagent/components/workflow/rd_loop.py: RDLoop`: wires the components from dotted class paths in `PROP_SETTING` (`import_class`). It also provides HITL hooks `_interact_hypo` / `_interact_feedback` that use multiprocessing queues.
- **Qlib scenario:**
  - `app/qlib_rd_loop/quant.py: QuantRDLoop` routes each step by `hypo.action ∈ {factor, model}`.
  - `scenarios/qlib/proposal/quant_proposal.py` chooses the action.
  - `scenarios/qlib/proposal/bandit.py` holds the bandit.
  - `scenarios/qlib/developer/factor_runner.py` dedups factors and runs the backtest in Docker.
  - `developer/feedback.py` asks the LLM for a verdict.
  - Prompts live in `scenarios/qlib/prompts.yaml`.

Control flow: `HypothesisGen.gen(trace)` → `Hypothesis2Experiment.convert` → coder (CoSTEER) → runner (Docker Qlib backtest → `exp.result` DataFrame) → `Experiment2Feedback.generate_feedback` → `trace.sync_dag_parent_and_hist((exp, fb))`. The next proposal renders the whole `trace.hist` into its prompt.

## 3. Reusable components

### A. Hypothesis / Feedback / Trace data model
- **Path:** `core/proposal.py`
- **Mechanics:** Each node is a pair (experiment, feedback). The feedback carries `decision` (whether it beats SOTA), `observations`, `hypothesis_evaluation` and `new_hypothesis`. `dag_parent` allows branching, where `()` means a new root and `(-1,)` means "latest". `get_sota_experiment` walks the ancestors back to the last `decision=True`.
- **Maps to:** our score calibration loop. The node becomes (signal hypothesis such as "8-K item 1.01 from a neocloud with lab counterparty → +CAR", feature spec, eval result, verdict).
- **Adopt:** reimplement as Pydantic models plus a Postgres table, `calibration_trials(id, parent_id, hypothesis jsonb, spec jsonb, metrics jsonb, decision bool, feedback jsonb)`. Do not copy the pickle persistence.
- **Effort:** S.

### B. Step-checkpointed loop
- **Path:** `utils/workflow/loop.py`
- **Mechanics:** A metaclass enumerates the step methods. Each step's output goes into `prev_out[step_name]`, and the whole object is dumped after each step.
- **Maps to:** we already have LangGraph with a Postgres checkpointer, which does the same thing better.
- **Adopt:** idea only. Write the calibration loop as a 4-node LangGraph graph (`propose → build_features → evaluate → judge`).
- **Effort:** S.

### C. Linear Thompson two-arm bandit
- **Path:** `scenarios/qlib/proposal/bandit.py: LinearThompsonTwoArm`, `EnvController`
- **Mechanics:**
  - The context vector is 8 metrics of the last experiment: IC, ICIR, RankIC, RankICIR, ARR, IR, −MDD, and Sharpe := ARR/−MDD.
  - The reward is a fixed weighted dot product, with weights `(0.1, 0.1, 0.05, 0.05, 0.25, 0.15, 0.1, 0.2)`.
  - Each arm has a Gaussian posterior with `prior_var=10` and `noise_var=0.5`. To choose an arm, it samples `w ~ N(mean, P⁻¹)` and picks the argmax of `w·x`.
  - `quant_proposal.py` also offers `action_selection ∈ {bandit, llm, random}`. The `llm` option uses the `action_gen` prompt.
- **Maps to:** score calibration. Use it to choose which family to explore next, e.g. "new feature" vs "re-weight the existing logistic model" vs "new event type".
- **Adopt:** copy about 40 lines (MIT). With only about 4 features and small n, a plain Beta-Bernoulli Thompson on "trial beat baseline" is simpler and more honest.
- **Effort:** S.

### D. SOTA-relative LLM feedback prompt
- **Path:** `prompts.yaml: factor_feedback_generation`, `developer/feedback.py: process_results`
- **Mechanics:** The code builds a "Current vs SOTA" string over only 3 metrics: IC, annualized excess return with cost, and max drawdown. The LLM returns JSON with keys `Observations`, `Feedback for Hypothesis`, `New Hypothesis`, `Reasoning` and `Replace Best Result` (yes/no → `convert2bool`).
- **Maps to:** a calibration-loop "analyst" that writes the next hypothesis.
- **Adopt:** reuse the JSON shape, but **compute `decision` in code**. Use a threshold on out-of-sample AUC/Brier/IC versus the baseline with a bootstrap CI. Let the LLM write only `observations` and `new_hypothesis`.
- **Effort:** S.

### E. Redundancy filter for new signals
- **Path:** `factor_runner.py: deduplicate_new_factors`
- **Mechanics:** It computes the cross-sectional correlation of each new column against each SOTA column per datetime, takes the mean over dates, then the max over SOTA columns. It drops new columns with max corr ≥ 0.99. If every new column is dropped, it raises `FactorEmptyError` ("change direction").
- **Maps to:** score-feature gating, so a new feature is not just a rename of an existing one.
- **Adopt:** reimplement (5 lines). For our tiny feature set, use a lower threshold such as 0.9.
- **Effort:** S.

### F. Factor sanity evaluators
- **Path:** `components/coder/factor_coder/eva_utils.py`
- **Mechanics:** A chain of deterministic checks on the factor output: `FactorInfEvaluator`, `FactorSingleColumnEvaluator`, `FactorDatetimeDailyEvaluator`, `FactorRowCountEvaluator`, `FactorIndexEvaluator`, `FactorMissingValuesEvaluator`, `FactorEqualValueRatioEvaluator`, `FactorCorrelationEvaluator`, then `FactorFinalDecisionEvaluator`.
- **Maps to:** checks to run on any feature column before it enters the logistic model: no inf, coverage, constant-ratio, index alignment.
- **Adopt:** reimplement the list of checks.
- **Effort:** S.

### G. Trace-to-prompt rendering
- **Path:** `prompts.yaml: hypothesis_and_feedback`, `last_hypothesis_and_feedback`, `sota_hypothesis_and_feedback`
- **Mechanics:** A Jinja loop over `trace.hist` renders, per trial, the hypothesis, the tasks, a 3-metric result row, the observation, the evaluation and the decision.
- **Maps to:** the calibration proposer's context.
- **Adopt:** copy the template shape. Truncate to the last k trials plus the SOTA trial, because the full history grows without bound.
- **Effort:** S.

### Qlib for our evaluator
RD-Agent only shells out to Qlib in Docker for daily cross-sectional IC and backtests. Our event study (CAR around discrete events for about 30 tickers) does not need Qlib. A pandas IC/CAR function is enough.

## 4. Prompt and schema patterns worth copying
- Hypothesis output JSON is `{hypothesis: "exact, testable … expected improvement in 2–3 sentences", reason: "≤2 sentences grounded in trace"}`. For the quant variant, prepend `action` with a closed enum.
- The feedback prompt states the accumulation logic explicitly ("factors that surpassed SOTA join the library; new factors are combined with it"). Telling the model the mechanics of the scoreboard is worth copying.
- The prompt flags unimplemented sub-tasks ("Only the hypothesis for implemented factors can be verified"). This prevents the LLM from crediting work that never ran.
- The user can edit both the hypothesis and the feedback through `_interact_hypo` / `_interact_feedback`. This maps to our HITL on proposed score changes.

## 5. Pitfalls and anti-patterns
- **The LLM decides SOTA.** `Replace Best Result` comes from the model, and the system prompt says "Any small improvement should be considered for inclusion as SOTA". This invites noise-chasing and overfitting to the test window. Use deterministic thresholds plus a held-out period.
- **No multiple-testing control.** Many loops against one fixed train/valid/test split (`FactorBasePropSetting`) means p-hacking by design.
- **Bandit oddities.**
  - The context and the reward are both derived from the same last-experiment metrics, so the reward credited to the previous arm is computed from that arm's own result.
  - The posterior update `mean = solve(P_new, P_new @ mean + r x/σ²)` uses the *updated* precision on the left term. The standard form uses `P_old @ mean`, so this is biased.
  - The bandit is in-memory on `QuantTrace.controller`, so its state survives only through the pickled session.
- **Pickle everywhere** (`dill`, the `KnowledgeBase` dump, the session dump). It is not queryable, it is fragile across versions (`evolving_version` checks), and it is unsafe to load from untrusted sources.
- **Unbounded history in the prompt.** `hypothesis_and_feedback` renders the full `trace.hist`, and the backtest row hardcodes "without_cost" metric names while the feedback uses "with_cost".
- **`hasattr`/`import_class` wiring.** It is flexible but hides missing components until runtime.

## 6. Licence
MIT. We can vendor or copy (bandit, dedup, prompt shapes) into a public MIT/Apache repo if we keep the copyright notice. In practice, reimplementing about 100 lines is cleaner than taking the dependency, which pulls in litellm, langchain, Docker and Azure.

## Reuse for "event → signal hypothesis" calibration
Copy the *shape*, not the code:
1. **Trial table.** Use component A as a Postgres table.
2. **Proposer.** The proposer (strong LLM) sees the last k trials, the SOTA trial and the feature catalogue. It emits `{hypothesis, reason, feature_spec}` with feature_spec restricted to a closed DSL over `Insight` fields.
3. **Deterministic evaluator.** It builds the feature, runs the sanity checks (F) and the redundancy filter (E), then fits the logistic model on a rolling window. It computes AUC/Brier/IC versus the baselines and the event-study CAR.
4. **Verdict.** `decision` comes from code (CI excludes 0 and beats SOTA). The LLM writes the observation and the next hypothesis (D).
5. **Optional arm selection.** A Beta-Thompson bandit (C) over hypothesis families.
6. **Run tracking.** Log each trial as an MLflow run.
