# FinRobot (AI4Finance-Foundation/FinRobot): code-level deep dive

## 1. Facts
- **Popularity and activity:** about 8.4k stars. Last commit 2026-10-24 ("classify FMP payment-required responses", #119).
- **Licence:** Apache-2.0 (`LICENSE` + `NOTICE`). "FinRobot" is a trademark (`TRADEMARK_POLICY.md`).
- **Language:** Python, plus a React/Tauri desktop.
- **Three generations in one repo:**
  - `finrobot_autogen/`: V0, AutoGen.
  - `finrobot_equity/`: V1, report generator.
  - `finrobot_desktop/`: **V2, the production system**. Its dependencies in `finrobot_desktop/pyproject.toml` are pydantic-ai>=1.70, FastAPI, aiosqlite, yfinance, **edgartools>=5.31.5**, rank-bm25, jinja2, keyring and ddgs.

## 2. Architecture map (V2, `finrobot_desktop/finrobot/`)
- **`engine/pipelines/`**
  - `step.py: PipelineStep`: name, agent, validator, executor, required_data, `deterministic`, `critical`, `derived_keys`.
  - `runner.py`: execute → store → validate → retry/degrade.
  - `equity_research.py`: the main pipeline. Its steps are `data_collection → catalyst_analysis → peer_analysis → financial_modeling → ownership_governance_analysis → technical_analysis → thesis → report`.
  - `_thesis_prompt.py`: builds the numeric whitelist.
  - `validators.py`
- **`engine/compute/operators/`**: 26 pure-Python operators.
  - Valuation: dcf, dcf_seed, ddm, lbo, wacc, multiples, sotp, monte_carlo, residual_income, valuation_aggregator, valuation_synthesis, and others.
  - Also catalyst, signal, report_drift, peer_screen and ownership.
  - Plus `operators/audit/` with 6 audit operators: `currency_caliber`, `ev_bridge`, `sector_sign`, `ttm_period`, `narrative_divergence`, `narrative_numeric_grounding`.
  - Total 32. Coordinators in `compute/coordinators/` (7) do I/O-shaped assembly. ADR-0005 rule: "operators: NO data-fetch I/O".
- **`engine/agents/factory.py`** creates the 5 role agents (`data, analysis, modeling, synthesis, report`) from `instructions/{role}_agent.md`. Every role uses the same model. Only `data` gets the tool (`query_financial_data`), and it routes PRICE/FINANCIALS through `data_layer.fetch_canonical` (provenance-stamped).
- **`engine/models/numeric_claim.py`**: `Finding(field_key, check, severity∈{info,review,blocked_field}, evidence)`, `NumericClaim(field_key, value, currency, period, source, as_of, findings)`, and `ArtifactAudit(artifact_status∈{publishable,caveated,unpublishable}, withhold_valuation)`.
- **`artifact/contract.py`**: whole-artifact `ContractClause(id, severity H|S, check)`. A violation of an H clause withholds the price target but keeps the directional verdict.
- **`artifact/` and `audit/`**: `sqlite_store.py`, `semantic_diff.py`, `audit/transcript.py`.
- **Debate:** `instructions/bull_agent.md`, `bear_agent.md`, `judge_agent.md` exist. **No Python in the open-source tree references them** (grep for `SideCase` / `evidence_ids` finds only the .md files). The debate wiring is either hosted-only or not yet shipped.

## 3. Reusable components

### A. Evidence-ID citation contract (bull/bear prompts)
- **Path:** `instructions/bull_agent.md`, `bear_agent.md`
- **Mechanics:** The agent gets a deterministic evidence set, where each item is `evidence_id / label / value / unit`. Every argument must attach ≥1 `evidence_id` from that set. The agent *may not write any number*; the render layer substitutes values. Arguments are capped at 5 with no minimum ("better 1 solid than 2 strained"). Valuation claims must state their load-bearing assumption.
- **Maps to:** extract `Insight` (verbatim evidence) → digests and deep-dive. Writers cite `evidence_id`/`quote_id`, and code renders the quote and number.
- **Adopt:** reimplement the idea in our prompts and schema. It is the strongest anti-hallucination pattern in the repo.
- **Effort:** S.

### B. Judge prompt
- **Path:** `judge_agent.md`
- **Mechanics:** It outputs `call ∈ {BUY,HOLD,SELL}`, `conviction ∈ [0,1]`, `swing_factor` (one sentence naming the *debatable load-bearing assumption*, not the conclusion) and `change_my_mind`. The judge cites no numbers and never abstains; uncertainty is expressed as low conviction. An argument-count imbalance must not tilt the call.
- **Maps to:** the deep-dive agent's "so what for ticker X" section.
- **Adopt:** reuse `swing_factor` and `change_my_mind`. They make great alert fields ("what would flip this").
- **Effort:** S.

### C. Report-drift detector
- **Path:** `operators/report_drift.py: collect_numeric_leaves`, `detect_report_drift`. Constants are in `models/reconcile_tolerances.py`.
- **Mechanics:** It collects every numeric leaf of the frozen structured snapshot. For each monetary token in the LLM prose, it computes the relative distance to the *nearest* leaf:
  - ≤1% means verified.
  - ≤10% means an approximation, which is surfaced for review.
  - Beyond that, the token is an orphan, i.e. a fabrication, and is redacted.
  - It never rewrites a value.
- **Maps to:** **verify** (the deterministic checks) and the digest post-check.
- **Adopt:** reimplement (~80 lines, Apache allows copying with NOTICE).
- **Effort:** S.

### D. Narrative numeric-grounding audit
- **Path:** `audit/narrative_numeric_grounding.py`
- **Mechanics:** It strips bare years (`(?:19|20)\d{2}`) and ordinals, then requires ≥1 digit in each narrative paragraph and in each catalyst/risk bullet. The result is a non-blocking warning. It pairs with the "NARRATIVE ARGUMENT RULE" whitelist in `_thesis_prompt.py` (lines ~288–316). The design: inject an instruction, then enforce it in code.
- **Maps to:** verify for `Insight.why_it_matters` and digest bullets.
- **Adopt:** reimplement.
- **Effort:** S.

### E. Finding / Audit gate model
- **Path:** `models/numeric_claim.py`, `audit/__init__.py: audit_company`, `audit_artifact`, `artifact/contract.py`
- **Mechanics:** The worst severity wins. Any finding → `caveated` (ship with a banner). A `blocked_field` → withhold only the dependent output. A "shadow mode" collects findings first, and gating happens at the pipeline layer.
- **Maps to:** the verify → route gate. Our alert ships `publishable | caveated | blocked`, and blocking is per field rather than all-or-nothing.
- **Adopt:** reimplement as Pydantic.
- **Effort:** S.

### F. Catalyst operators: dedup, source tier, conflict disclosure
- **Path:** `operators/catalyst.py`
- **Mechanics:**
  - **Source tier:** `sec.gov` → `primary`. A law-firm solicitation regex (`shareholder alert`, `if you purchased`, `LLP`+`invest`, …) → `low_authority`. Everything else is `standard`.
  - **Expected impact:** `impact_score × probability × sentiment_mult`.
  - **`_is_near_duplicate`:** same category, within the window, and any of: title-token Jaccard ≥ threshold, same domain on the same day, or same event-type bucket with a shared entity after the dominant company token is stripped.
  - **Merged-cluster checks:** detect numeric conflicts across a merged cluster (money regex with scale normalisation, 5% tolerance) and score variance (spread ≥2 on a 1–5 scale). Either one is disclosed in `reasoning` rather than hidden.
- **Maps to:** dedup/cluster, triage and score features (source-authority feature).
- **Adopt:** copy the regexes and the conflict-disclosure idea.
- **Effort:** S–M.

### G. Signal / hit-rate operator
- **Path:** `operators/signal.py: compute_signal`, `compute_hit_rate`
- **Mechanics:**
  - **hit:** within 10% of the *expected move*, or more than 50% of the expected move realised.
  - **failed:** −10% after ≥7 days, or past `target_date`.
  - **watching:** otherwise.
  - Also benchmark-relative returns versus the S&P (`ClosedReturn`).
- **Maps to:** score evaluation (alert hit-rate and post-alert drift versus QQQ).
- **Adopt:** idea.
- **Effort:** S.

### H. PipelineStep semantics
- **Path:** `pipelines/step.py`, `runner.py`
- **Mechanics:**
  - `deterministic=True`: a validation failure skips retries, since a re-run would produce identical bytes.
  - `critical=True`: a failure aborts the run.
  - `derived_keys`: sibling outputs are rolled back when validation fails.
  - Errors are classified so that auth/billing errors are not retried.
- **Maps to:** our job runtime and LangGraph nodes.
- **Adopt:** idea. Add the `deterministic`/`critical` flags to our step model.
- **Effort:** S.

### I. Report template
- **Path:** `report_agent.md`
- **Mechanics:** Executive summary → overview → financials → peers → valuation → thesis → risks → appendix. "Do NOT add new analysis". "Uncertainty must survive into the report — never smooth it away". A withheld target still states the directional call.
- **Maps to:** PM digest and deep dive.
- **Adopt:** copy the rules into our digest prompt.
- **Effort:** S.

### "Code-computed" provenance
This is mostly a UI convention. `desktop/src/components/ToolCard.tsx` renders a `Code-Computed` badge on tool cards, and the locale string reads "DCF Forecast (Code-Computed)". The backend guarantee comes from the canonical data contract (`fetch_canonical`) plus the reconcile and drift checks. **Adopt:** label every number in our alerts/digests as `computed` (from code, with a source id) or `quoted` (verbatim from a source), and never as LLM-originated.

## 4. Prompt and schema patterns worth copying
- **Whitelist block appended last** ("STRICT NUMERIC DISCIPLINE (violation = task failure)"). It names the only fields the model may cite and explicitly bans remembered training-data numbers.
- **One threshold for prompt and backstop.** `narrative_divergence.py` defines the threshold constants (BUY into a stock down 15%/yr, SELL into one up 30%/yr) once. The prompt builder and the backstop import the same constant, so they can never drift apart.
- **The judge must name the assumption, not restate the conclusion.**
- **Evidence id instead of number.** The renderer fills in values, so the model physically cannot misquote.

## 5. Pitfalls and anti-patterns
- **README/code gap.** The "3 debate agents" exist as prompts only in the OSS tree, so verify any claim against code.
- **One model for all roles** (`create_sub_agents`: "no per-role overrides"). There is no cheap/strong split and no cross-family judge.
- **Ad hoc constants everywhere** (10%, 15%, 30%, Jaccard thresholds), with comments citing "calibration corpus" that is not in the repo.
- **Comment-heavy bug archaeology** (BUG-059, BACKLOG A3…). The files are 500–2000 lines, which signals continuous patching around LLM failure modes rather than structural prevention. The evidence-id design (A) is the structural fix, and it appears to be newer.
- **Data sources:** yfinance and FMP (a paid key; there is a "payment-required" classification). Same fragility as ours.
- **SQLite artifact store**, so it is single-user desktop only.

## 6. Licence
Apache-2.0 is compatible with a public MIT/Apache repo. Copying code requires keeping the licence header and NOTICE attribution, and we must not use the "FinRobot" name or marks. Recommendation: reimplement A, C, D, E and F (each ≤150 lines) with an attribution comment rather than vendoring, because the operators are entangled with `FinancialData`/`CatalystEvent` models.
