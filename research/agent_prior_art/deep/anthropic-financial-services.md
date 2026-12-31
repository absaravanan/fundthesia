# anthropics/financial-services — code-level deep dive

## 1. Facts
- **Stars:** ~41.3k. **Last commit:** 2026-11-12 ("Msft 365 install fixes #403"). **Licence:** Apache-2.0 (LICENSE file). **Language:** Markdown skills + Python/bash glue.
- **Deps:** none at runtime. `scripts/` uses `anthropic`, `jsonschema`, `pyyaml`, `jq`, `curl`. Managed Agents beta header `managed-agents-2026-04-01`; skills upload `skills-2025-10-02`.
- About 363 files. Mostly prompt/skill content, plus about 800 LOC of scripts.

## 2. Architecture map
- `plugins/vertical-plugins/<vertical>/skills/*/SKILL.md` is the **single source** of skills (equity-research, financial-analysis, private-equity, investment-banking, fund-admin, operations). `.mcp.json` per vertical.
- `plugins/agent-plugins/<slug>/agents/<slug>.md` is the canonical system prompt. Its `skills/` folder holds copies synced by `scripts/sync-agent-skills.py`. `check.py` fails on drift.
- `managed-agent-cookbooks/<slug>/agent.yaml` (orchestrator) + `subagents/*.yaml` (depth-1 leaves) + `steering-examples.json` + README (security tier table).
- `scripts/deploy-managed-agent.sh`: yaml→JSON via jq. Expands `{from_plugin}` into one upload per `skills/*/`, POSTs `/v1/skills`, creates `callable_agents` first and references them by `{type:agent,id,version}`. **Strips `output_schema`** (`del(.output_schema)`) before POST `/v1/agents`.
- `scripts/validate.py`: harness-side `jsonschema.validate(output, schema)`. Its docstring says the CMA API does not enforce structured output, so the harness must.
- `scripts/orchestrate.py`: reference cross-agent handoff loop.

**Control flow (earnings-reviewer):** the orchestrator (read/grep/glob plus FactSet/Daloopa MCP) calls `transcript-reader` (untrusted, read/grep only, schema JSON) and `model-updater` (trusted MCP, returns a variance table), then `note-writer` (the only one with Write, no connectors, "never open transcript files directly"). Files go to `./out/`.

## 3. Reusable components

### A. Three-tier untrusted-reader isolation (most valuable)
- **Files:** `managed-agent-cookbooks/market-researcher/subagents/sector-reader.yaml`, `earnings-reviewer/subagents/transcript-reader.yaml`.
- **Mechanics:** the only agent that touches untrusted text has no network, no write and no connectors. It must return length-capped, regex-constrained JSON. Excerpt:
  ```yaml
  output_schema:
    required: [sector, facts]; additionalProperties: false
    facts: {maxItems: 100, items: {required: [claim, source],
      claim:  {maxLength: 256, pattern: "^[A-Za-z0-9 .,%$()_/&:-]+$"},
      source: {maxLength: 128, pattern: "^[A-Za-z0-9 .,_/:-]+$"}}}
  ```
  The character-class allowlist means an injected `{`, `"`, `<` or newline cannot pass through to the orchestrator.
- **Our stage:** extract `Insight` (the strong LLM reads blogs, X and arXiv, all untrusted) → verify.
- **Adopt:** reimplement as the Pydantic `Insight` model with `max_length` and `pattern` constraints, validated in code (not trusted to the provider). The extractor gets no tools. Only the digest writer can write. **Caveat:** the regex forbids quotes and non-ASCII, which kills our verbatim-evidence field. Keep `evidence_quote` free-form but verify it as an exact substring of the source (deterministic), and length-cap it. **Effort: S.**

### B. Handoff router with allowlist + payload schema
- **File:** `scripts/orchestrate.py` (`ALLOWED_TARGETS`, `HANDOFF_PAYLOAD_SCHEMA`, `extract_handoff`).
- **Mechanics:** regex-scans streamed text for `{"type":"handoff_request",...}`, hard-allowlists `target_agent`, and validates payload `{event ≤2000 chars, context_ref pattern}`, then calls `sessions.steer(agent_id, input=event)`. The docstring itself warns that a document could carry a literal handoff blob, and says "prefer a dedicated tool call or typed SSE event".
- **Our stage:** deep-dive agent ← alert router (e.g. an alert spawns a deep dive), analyst chat → deep dive.
- **Adopt:** idea only. Implement it as a typed tool `request_deep_dive(target: Literal[...], event: str, context_ref: constr)` enqueued as a Procrastinate job, never parsed from text. **Effort: S.**

### C. Skill-as-markdown with one source, two wrappers, and a drift check
- **Files:** `scripts/sync-agent-skills.py`, `scripts/check.py`.
- **Mechanics:** skills are edited in one place and copied into bundles. A CI lint verifies that every `system.file`, `skills.path` and `callable_agents.manifest` resolves and that no copies have drifted.
- **Our stage:** agent prompts (digest, deep-dive, register agent).
- **Adopt:** reimplement the pattern: keep prompts in `prompts/*.md` with a pytest that resolves references. **Effort: S.**

### D. QC script: `extract_numbers.py`
- **File:** `plugins/vertical-plugins/financial-analysis/skills/ib-check-deck/scripts/extract_numbers.py` (305 LOC, stdlib only).
- **Mechanics:**
  - Regex `currency? number unit?` with units `%|bps|x|trillion|billion|million|thousand|[TBMK]n?|mm`.
  - Skips years 1900–2099 that have no unit, and 1-digit bare numbers.
  - `normalize_number` applies multipliers.
  - `detect_category` uses keyword rules over a ±50-char window (revenue, ebitda, margin, growth, multiple, valuation).
  - `find_inconsistencies` groups numbers per category by a 5% relative tolerance. The largest group counts as "expected" and other groups are flagged (`high` for revenue, EBITDA and valuation).
- **Our stage:** verify. A deterministic numeric check that every number in a digest or deep dive appears in the cited evidence (within tolerance), and that the same metric is consistent across digest sections.
- **Adopt:** copy the regex and normalisation (Apache-2.0, keep the header/NOTICE) and fix the bugs listed in §5. Replace "largest group wins" with "must match a source number". **Effort: S.**

### E. `audit-xls` / `ib-check-deck` as checklists
- Table-driven QC rubrics (formula errors, hardcodes, BS balance, cash tie-out; deck: number consistency, data-narrative alignment, register, visuals). There is no code.
- **Our stage:** verify/judge rubric for deep-dive output ("data-narrative alignment" = does the claim match the chart or number). **Adopt:** idea. **Effort: S.**

### F. `.mcp.json` connectors
- `financial-analysis/.mcp.json` lists HTTP MCP endpoints: daloopa, morningstar, sp-global (Kensho), factset, moodys, mtnewswire, aiera, lseg, pitchbook, chronograph, egnyte, box. All are commercial and need credentials.
- **Our stage:** ingest. Out of scope for €100. Mention them only as "plug-in paid feeds via MCP registry". **Effort: n/a.**

## 4. Prompt/schema formats to copy (concrete)

**Thesis-tracker** (`equity-research/skills/thesis-tracker/SKILL.md`). This is our `Thesis` table in the register:
- *Definition:* company+ticker, position (long/short), thesis statement (1–2 sentences, e.g. "Long ACME — margin expansion from pricing power…"), 3–5 **pillars**, 3–5 **risks that would invalidate**, catalysts, target price/valuation, stop-loss trigger.
- *Update log entry:* `date, data_point, thesis_impact (strengthen|weaken|neutral on pillar X), action (no change|increase|trim|exit), updated_conviction (H|M|L)`.
- *Scorecard:* `Pillar | Original expectation | Current status | Trend (Stable/Concerning/Watch)`.
- *Rules:* "must be falsifiable"; track disconfirming evidence as rigorously as confirming evidence; review quarterly; store it structured across sessions.
- **Mapping:** `Insight.thesis_links = [{thesis_id, pillar_id, impact: strengthen|weaken|neutral, rationale}]`. The router alerts PMs on `weaken` for a held ticker. This is the cleanest PM-relevance feature for our scorer.

**Morning-note** (`equity-research/skills/morning-note/SKILL.md`). This is the PM digest template:
- Header `[Date] Morning Note — [Analyst] / [Coverage]`.
- **Top Call** (headline + 2–3 sentences + stock impact).
- **Overnight Developments** (one line per company + "our take").
- **Key Events Today** (time + event).
- **Trade Ideas** (Long/Short + 1–2 sentence thesis + catalyst + "Risk: what would make this wrong").
- Optional quick-take table `Metric | Consensus | Actual | Beat/Miss`.
- *Rules:* readable in 2 minutes, one page max; be opinionated; lead with the headline; "No news" is a valid note; separate actionable items from noise; time-stamp takes; own past mistakes.
- **Mapping:** PM daily digest = Top Call (highest-scored story) / Lab developments (one line + ticker exposure + take) / Upcoming catalysts / Thesis impacts. Add a "nothing material" path.

**Catalyst-calendar:** columns `Date | Event | Company/Sector | Type (Earnings/Corp/Industry/Macro) | Impact H/M/L | Our positioning | Notes`, plus a weekly preview. Maps to the lab events table (model launches, dev days, conferences, 10-K dates) feeding the digest's "Key Events".

**Idea-generation:** "Thematic sweep" steps: define thesis → map value chain → pure-play vs diversified → priced-in vs under-appreciated → second-order beneficiaries. Maps to the exposure map lab→ticker (direct/indirect) and deep-dive prompt.

**Earnings-analysis:** citation rules (every figure has a document + date + link; a Sources section). Freshness gate: "verify release is within 3 months", "transcript date matches release date". This maps to our deterministic date check.

**Agent guardrails** (`agents/earnings-reviewer.md`): "Cite every number… else mark `[UNSOURCED]`"; "Never publish"; "Stop and surface for review after X". Copy the `[UNSOURCED]` token. It is grep-able in the verifier.

## 5. Pitfalls / anti-patterns
- **`orchestrate.py` regex `\{"type":\s*"handoff_request".*?\}`** is non-greedy, so it stops at the first `}`. The nested `payload` object never parses, so the loop silently never fires. Parsing control messages out of free text is fragile, as its own docstring admits.
- **No agent prompt actually instructs emitting `handoff_request`**. Only the READMEs mention it.
- **`output_schema` is stripped at deploy.** Enforcement depends on an external `validate.py` that nothing in the deploy path calls. Schema safety is aspirational unless wired in. Lesson: validate in our own code.
- **`extract_numbers.normalize_number`** does a substring unit match on lowercase: `'b' in 'bps'` gives ×1e9, so 150bps becomes 1.5e11. `€`/`£` amounts get no currency unit (only `$` is mapped, to USD), and negative numbers and accounting parentheses `(12.3)` lose their sign. Its 5% tolerance grouping is order-dependent (first element is the reference).
- Regex allowlists on `claim` drop non-ASCII (lab names, quotes, `≥`) and silently fail validation, so plan a retry/repair path.
- All skills are prose checklists with no tests. Their quality is unmeasured.

## 6. Licence
Apache-2.0 is compatible with a public MIT/Apache repo. You may copy code and skill text with attribution and the NOTICE/licence header, and must state changes. Commercial MCP endpoints are separate terms.
