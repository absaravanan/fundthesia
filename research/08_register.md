# The register: what it means, and how to populate one for any industry (2026-11-12)

## 1. What "register" means in Fundthesia

The register is **the curated, versioned list of who and what the system follows**. It determines which people, organizations, and sources enter the research pipeline.

The frontier research pack tracks five kinds of information.

| Scope | What it means in practice |
|---|---|
| Labs as **first-class entities**, tracked via official channels (research blog, org X account, publications index, GitHub org, model and system cards) | An `org` row with typed `channels`. Much of the best signal comes from the org, not a person. |
| **Key individuals**: founders and research leads, *and the layer below them* | A `person` row with a tier. The layer below is where most of the real signal sits. |
| **Decide who counts as "key", and why** | An explicit rule you can test, not a hand-picked list. |
| **Entity resolution**: an X handle, an arXiv name and a GitHub account may be one person | `identities(person, platform, handle, confidence, evidence)` |
| A personal post is a **different kind of source** from an official lab post | Every channel and item carries `authority = official / staff / third-party`. |

Config in code or files is enough; it needs no UI. The UI only has to let people **browse** the register. So in short, the register is an entity graph (orgs, people, identities, channels, affiliations over time) plus the rule that decides membership. The connectors read it to know what to fetch, and the extractor reads it to attribute claims.

`design/ARCHITECTURE.md` §4.1 already does this for frontier AI. The rest of this note pulls the general method out of it.

## 2. The general recipe: industry + problem → register

Start from the problem, not from the industry. The register exists to catch **events that would change a decision**, so first work out which events those are.

### Step 0. Frame the problem (manual, about 1 hour)
- **Audience → decision → events that move it.** For BIT's PMs: talent moves, capability jumps, strategy shifts and supply-chain shifts. For the AI team: new techniques, open models and evaluation methods.
- **Event types → artifacts that reveal them first.** A talent move shows up first as a changed arXiv affiliation, GitHub `company` field or X bio. A capability jump shows up in a system card or paper. This list decides which channel types you need.

### Step 1. The org universe: seed, then expand
1. **Seed from structured lists** (deterministic): industry taxonomies (GICS/NAICS), your own coverage universe or holdings, leaderboards and benchmarks, top venues and conferences, regulators' filer lists, funding databases.
2. **Expand along the graph**: suppliers, customers and competitors named in 10-K/20-F filings; investors and partners; **spinouts, found by following alumni** (often the highest-value tier).
3. **Tier and bound it.** Core (always tracked) / watch (low-frequency) / candidate (awaiting review). Hold the size fixed, for example 30–40 orgs, so the work goes into depth, not breadth.

### Step 2. Channels per org (template + discovery)
- Write an **industry channel template**: the list of channel types that matter, for example blog, release notes, filings, repos, job board, pricing page.
- **Discover the actual URLs** deterministically: RSS/sitemap autodiscovery, links from the homepage footer, the GitHub org, the SEC CIK. Use an LLM or browser agent only when the page structure is messy, and have a person check the result once.
- Store each channel with `type`, `authority`, `fetch method`, `cadence` and `cost`.

### Step 3. People: who counts as "key" (data-driven)
The rule is **(a) OR (b) OR (c) OR (d)**, each part computable:
- (a) **Leaders**: from official team pages, filings and the org's own announcements.
- (b) **Named contributors on flagship artifacts**: contributor lists on model cards, inventors on key patents, PIs on pivotal trials.
- (c) **Top-decile recent output inside the org**: authorship, commits, patents or talks over 12 months, optionally weighted by citations or stars. This gives you the layer below without hand-picking it.
- (d) **Alumni** who left within 12 months. They are the source of spinout and talent-move signals.

Report **coverage**: the share of in-window events that involve a registered entity. That number is how you defend the rule.

### Step 4. Identity resolution
1. **Declared links first**: a personal site, GitHub `twitter_username` and `blog`, ORCID, conference speaker pages.
2. **Authoritative IDs**: Semantic Scholar / OpenAlex / ORCID for people; CIK / LEI / ticker for orgs.
3. **Fuzzy match** on name + affiliation + co-authors (Fellegi-Sunter). Anything below the threshold goes to a **review queue**; never merge silently.
4. Keep **affiliation history with time ranges**, because a change there *is* a signal.

### Step 5. Tie the register to the problem
Map each entity to what the audience can act on. For an investor this is the **exposure map**: entity → theme → mechanism → listed tickers → direction (+/−) → held?. Without it the register tracks things nobody can act on.

### Step 6. Keep it alive (the snowball loop)
- Names and orgs that keep appearing in ingested items but are **not** in the register become `candidate` rows: co-authors of tracked people, new GitHub orgs, new affiliations.
- Promote a candidate when it crosses the key rule; demote entities that have been silent for N months.
- Version the register (YAML in git, or a table with `valid_from`/`valid_to`) so a backtest can rebuild "who we tracked as of date X".

### LLM vs. deterministic
| Task | Choice | Why |
|---|---|---|
| Seed lists, channel discovery, output ranking, ID joins | Deterministic | Repeatable and cheap, and the result can be audited |
| Pulling names and roles out of unstructured team pages and card PDFs | LLM extraction, with each name checked against the source text | Layouts vary too much for parsers |
| Fuzzy identity pairs that fall in the grey zone | LLM as a tiebreaker → still goes to the review queue | Judgement, but too risky to merge automatically |
| Exposure map | Human-curated, LLM-drafted | This is where the domain judgement lives |

## 3. The same recipe in other industries

| Industry | Orgs ("labs") | Where the layer below shows up | Official channels | Authoritative IDs |
|---|---|---|---|---|
| **Frontier AI** (this case) | Labs, plus spinouts | arXiv authors, card contributors, GitHub committers | Blog, model/system cards, X, HF, job board, S-1 | S2, ORCID, GitHub, CIK |
| **Semiconductors** | Foundries, IDMs, fabless firms, EDA, equipment makers | Patent inventors, ISSCC/IEDM/Hot Chips authors | Investor relations, product briefs, conference talks, job boards | USPTO/EPO inventor, CIK, IEEE |
| **Biotech / pharma** | Sponsors, platform biotechs, CROs | Trial PIs, paper authors, KOLs | Pipeline page, press releases, 8-K, conference abstracts (ASCO/ASH) | ClinicalTrials.gov NCT, ORCID, PubMed, FDA |
| **Energy / power for AI** | Utilities, IPPs, SMR and fuel-cell firms | Interconnection-queue filers, regulatory testimony | Rate cases, FERC/ISO filings, investor relations | FERC docket, EIA plant ID, CIK |
| **Defense / space** | Primes, new-space firms | Contract officers, SBIR awardees | SAM.gov, launch manifests, press releases | UEI/CAGE, CIK |
| **Fintech / SaaS** | Vendors, challengers | Engineering bloggers, open-source maintainers | Changelog, status page, pricing page, app-store reviews | GitHub, CIK, app ID |

The recipe stays the same in every row. Only the channel template, the output artifacts used for rule (c), and the ID system change, so each can be a per-industry config file (`industries/<name>.yaml`) on top of one register schema.

## 4. What this means for our build

- §4.1 already covers steps 1–5 for frontier AI. The connectors that feed it are built: `scholar`, GitHub `profiles` and `contributors`, and PDF extraction for card contributor lists.
- **Gaps against this recipe** (now added to ARCHITECTURE §4.1 as Lifecycle, Versioning and Coverage; none built yet):
  1. The design names no **candidate / snowball state** (step 6). `scholar.author_search` produces candidates, but no promotion rule is defined. Add a `status` column (`core / watch / candidate / retired`) and a weekly promotion job.
  2. There is no **register versioning** for the as-of eval. Without it, the backtest leaks today's knowledge of who matters.
  3. Nobody **computes the coverage metric** yet. It is the cheapest way to defend the key rule in the design doc.
- Making the channel template and the rule (c) artifacts config instead of code is cheap, and it gives a good answer to the on-site "how would you extend this to semis or biotech?" question.
