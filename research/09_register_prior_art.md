# Registers in practice: prior art and lessons for our register (2026-11-12)

Three research passes looked at how other fields build and run entity registers:
- investment data vendors and alternative-data providers;
- research-talent trackers;
- sanctions lists, threat intelligence, and master data management.

I checked the claims this note depends on most against their sources (see §5). Items marked *unverified* rest only on vendor pages or on memory.

## 1. What registers are used for

In every field we looked at, the register does the same five jobs. Our register does all five.

| Job | Prior art | Our use |
|---|---|---|
| **Scope collection**: decide what gets fetched | AlphaSense watchlists scope search and alerts; Meltwater and Prowly source lists | Connectors read channels from the register |
| **Resolve mentions**: decide which entity a piece of text is about | Kensho NERD links text to Capital IQ/Wikidata IDs, with separate "is it an entity" and "which entity" scores | The extractor attributes each insight to a person or lab, and verify rejects names not in the register |
| **Traverse relationships**: get from an entity to its exposure | FactSet Revere (4 categories, 13 subtypes); Bloomberg SPLC edges carry revenue/cost %, each flagged disclosed or estimated | Lab → listed tickers (exposure map) |
| **Detect changes in the register itself**: the change is the signal | Harmonic and Specter talent signals; Dealroom spinout lineage ("founder mafia") | Talent moves and spinouts |
| **Fix the universe at a point in time** for backtests | CRSP PERMNO, point-in-time index constituents, bitemporal stores | The as-of eval in §8 |

The fourth job is what sets us apart from most registers. In a sanctions list a changed record is just upkeep. For us, a changed affiliation is often the most valuable insight. So the register's history has to be precise, and it has to be queryable.

## 2. What the prior art shows

### 2.1 IDs: mint your own, map everyone else's
- FactSet keeps entity IDs (`-E`) apart from security IDs (`-S`). FIGIs are never reused. CRSP's PERMNO survives ticker and name changes. A ticker is a poor key, because a single rename looks like two companies.
- External author IDs change under you. OpenAlex reissued *every* author ID in 2023, and in 2026 it split about 3.2M over-merged profiles using ORCID conflicts. OpenSanctions mints its own `NK-` IDs and uses Wikidata QIDs only for persons.
- X handles change, but the numeric user ID does not. Wikidata keeps both (P2002 and its qualifier P6552).

### 2.2 Store claims with their source, not bare columns
- OpenSanctions keeps every value as its own **statement**: entity, property, value, original value, dataset, first_seen, last_seen and canonical ID. Entities are put together from statements when they are read, so a merge or split never loses where a value came from. *(Checked.)*
- FtM, the OpenSanctions data model, treats relationships as **entities in their own right**. Employment and Membership each carry a role, a status, start and end dates, a source URL and a retrieved-at time. Wikidata likewise separates **employer** (P108) from the weaker **affiliation** (P1416).

### 2.3 Two time axes, not one
- *Valid time* is when a fact was true. *Transaction time* is when we learned it. The store is append-only, and a correction is added as a new row. The question to answer is "what did we believe on day K about day S?" (Fowler; XTDB).
- **This changes what I wrote in §4.1 earlier today.** With only `valid_from`/`valid_to`, a move we learned about in week 10, but dated back to week 2, would show up in a week-2 replay. The replay would then "know" something the live system could not have known. To stop this, `register_as_of` must also filter on the time we recorded the fact.

### 2.4 Rate the source and the claim separately
- The NATO Admiralty code rates **source reliability** from A to F, and MISP adds G for "deliberately deceptive". It rates **information credibility** from 1 to 6.
- OpenCTI attaches reliability to the author or source and a 0–100 **confidence** to each piece of information. A user whose maximum confidence is below an entity's confidence cannot update or delete that entity. *(Checked.)* In effect, confidence works as write protection for facts a person has curated.
- Our `authority` field (official / staff / third-party) covers only the source side. Each claim also needs its own confidence. An impersonation account belongs in grade G.

### 2.5 Entity resolution is a review queue
- OpenSanctions merges high-scoring matches automatically. Below the threshold, an LLM-assisted rule or a human analyst decides. Its resolver stores each judgement as **same, not-same or unsure**, applies them transitively, and never asks about the same pair twice. Splits are always done by hand.
- DBLP lets the algorithm propose and has human experts decide. In 2017 that meant 9,731 merges and 3,254 splits. S2AND (Semantic Scholar's disambiguation model) reaches about 0.90 B³ F1, a cluster-quality score.
- Splink, a Fellegi–Sunter matcher, shows a waterfall of the evidence behind each score, which explains every match. With Zingg, a reviewer labels pairs as match, no match or can't say, and those labels become training data. About 30–40 positive pairs is enough to start.
- **Known failure modes:**
  - Romanized Chinese names: precision 0.953 on Pinyin vs 1.0 on characters.
  - Common surnames that have no ORCID.
  - **Industry metadata is very sparse.** Of Semantic Scholar's 111M authors, 99.8% have no affiliation, 95.8% have no ORCID or DBLP ID, and 50.1% have a single paper. *(Checked: World of Code identity paper, arXiv 2607.06183.)*
- **Linking a paper author to a GitHub account:** about 0.94 F1 when a paper and a repo are paired (arXiv 2510.16242). A shared DOI between paper and repo is a strong anchor. Fields the user typed into their own GitHub profile, such as `twitter_username`, are weaker.

### 2.6 Talent moves need several signal types to agree
- Harmonic groups its signals as follows. Footprint signals lag the others by weeks. In Harmonic's own words, any single category "produces too many false positives", for example sabbaticals or a new role not yet posted.
  - **Employment:** someone leaves a talent-dense company and no new employer appears.
  - **Network:** a profile changes to "stealth", or a group of ex-colleagues regroup.
  - **Footprint:** a new domain, an LLC filing, an unnamed job post, or a Form D (the SEC notice filed after raising private capital).
- Harmonic records "emerged from stealth / previously known as". GLEIF (the registry of company identifiers) uses provisional nodes for parents that have no LEI yet. Both show how to model **an entity that exists before it has a name**.
- Evidence that model-card contributors are a good proxy for "key" is anecdotal, though strong:
  - all 8 authors of the Transformer paper left Google, and most founded companies;
  - 13 of the 29 AlphaFold2 authors have left DeepMind (Zeki, Fortune, Aug 2026);
  - Zeki also reports DeepMind's arrival-to-departure ratio fell from about 12:1 to about 2:1.

  I found no systematic study of "core contributor" lists. Contributor lists in alphabetical order carry no ranking signal.

### 2.7 How others define "key"
- MacroPolo used NeurIPS oral-paper authors as a stand-in for the top ~2% of researchers. Its Carnegie v3 successor covers more than 10k authors.
- Epoch AI counts a model as "notable" if it set a state of the art, has more than 1k citations, has more than 1M users, or cost more than $1M. Epoch finds new ones each week with a search sweep plus curation.
- The Leiden Manifesto warns against the raw h-index, which varies by 2–3× depending on the database and cannot separate a leader from a member of a large team. Use field-normalized, recent output with fractional credit on papers with very many authors.
- **Bias:** a venue-based rule misses unpublished frontier-lab work. ORCID anchors favor academics. LinkedIn trackers undercount.

### 2.8 Watchlists are versioned sets with a stated reason, and they grow only through review
- AlphaSense and CB Insights watchlists are named lists curated by people. CB Insights' Expert Collections are curated by analysts.
- GDELT's entity extraction leans toward recall, so it produces many false positives. Every source treats expansion as a set of *suggestions*. None documents an automatic snowball method. *(The vendor side is unverified.)*
- Never hard-delete: FIGIs are retired, not reused, and dropping entities that leave the universe causes survivorship bias.

## 3. Lessons, ranked by how much they change our design

| # | Lesson | Change to the register | Effort |
|---|---|---|---|
| L1 | **Bitemporal history** (§2.3) | `affiliations`, `identities` and `register_membership` each get `valid_from/valid_to` **and** `recorded_at/superseded_at`. `register_as_of(d)` filters both: valid on d *and* recorded ≤ d. This fixes a leak in today's versioning bullet. | Small |
| L2 | **Claims with their source** for the fields that change (§2.2) | A `claims(entity_id, prop, value, source_id, retrieved_at, first_seen, last_seen, confidence, status)` table for role, employer, handles and bio. The person and org tables keep only the internal ID and a display name. The current view is a SQL view that picks one value per property by a survivorship rule. **Not** a full statement store: at about 150 people and 40 labs that would be overkill. | Medium |
| L3 | **Two quality axes** (§2.4) | Channels and sources get a `reliability` grade A–F/G: lab domain or verified org handle = A, staff = B, third party = C–D, impersonation = G. Each claim gets a 0–100 `confidence`. Claims confirmed by a person are locked: the extractor can only add a competing claim for review. | Small |
| L4 | **A judgement graph for resolution** (§2.5) | `resolution_judgements(a, b, verdict ∈ same/not_same/unsure, by, at, evidence)`, applied transitively. Splink with Fellegi–Sunter scoring proposes pairs, and the judgements become its training labels. Merges keep the old ID as a redirect. Splits are done by hand. | Medium |
| L5 | **Stable keys for handles** (§2.1) | Store the X numeric ID and the GitHub numeric user ID next to the handle. Run a weekly job that rechecks external IDs (OpenAlex, S2), because those get remapped. | Small |
| L6 | **Placeholder entities for stealth spinouts** (§2.6) | When two or more registered people show departure signals of *different types*, create a `stealth` org node with `status=candidate`. Merge it into the named company when it appears, keeping a "previously known as" link. | Small |
| L7 | **Talent-move alert requires two signal types** (§2.6) | Alert rule: employment change + (network or footprint). A single signal type produces a candidate event, not an alert. Log the lead time per signal for evaluation. | Small |
| L8 | **Typed, sourced exposure edges** (§2.1, §1) | Split `exposure_map.yaml` into two kinds of edge. Each edge carries its source and a `disclosed / estimated` flag. | Medium |
|  |  | – **Corporate parent:** DeepMind → GOOGL. |  |
|  |  | – **Economic exposure:** investor, compute supplier, cloud partner, competitor; with a weight where one is disclosed, e.g. from the Anthropic S-1. |  |
| L9 | **Key-person rule refinements** (§2.7) | No h-index. Rule (c) uses fractional credit and the last 3 years of output. Rule (b) weights "core/lead" sections above flat alphabetical lists. Epoch's notable-models list seeds rule (b). Record the biases in the design doc. | Small |
| L10 | **Industry researchers are invisible in bibliographic data** (§2.5) | Affiliations come first from model cards, lab blogs, the GitHub `company` field and bios. S2 and OpenAlex supply output counts, not employers. The coverage metric will show this bias. Report it rather than hide it. | None (a policy) |

## 4. What this means for the register subagent idea

The prior art supports a narrow role for an LLM:
- OpenSanctions sends **below-threshold** pairs to LLM-assisted rules *before* a human sees them, and it never auto-merges them.
- DBLP and Zingg let the algorithm propose and a human decide.

So the register subagent should do three things:
1. propose `claims` with evidence;
2. propose `unsure` judgements with reasons;
3. propose candidate entities.

It writes nothing with confidence above the auto-accept threshold, and it can never overwrite a claim that a person has locked (L3). This matches the `RegisterProposal` sketch from earlier, with one change: proposals land as rows in `claims` and `resolution_judgements`, not straight into the register tables. It is now in ARCHITECTURE §4.1 as `frontier_register_scout`, along with rows in §5 and §7.

## 5. Verification status
- **Checked against the source text:**
  - OpenSanctions statement fields, including the July 2021 limit on first_seen;
  - OpenCTI reliability vs confidence, and max-confidence write protection (the docs page is dated 2024-05);
  - the Semantic Scholar sparsity figures (arXiv 2607.06183, p. ~8).
- **Agent-read primary pages, not re-checked by me:**
  - FactSet, OpenFIGI, GLEIF, CRSP;
  - S2AND, OpenAlex, DBLP;
  - Harmonic, Specter, Dealroom;
  - Splink, Zingg;
  - Epoch, MacroPolo/Carnegie;
  - the Zeki and Fortune piece.
- **Unverified:**
  - Specter's own backtest numbers;
  - ORCID adoption in ML;
  - Papers with Code shutting down;
  - how AlphaSense auto-suggests entities;
  - Quid's method;
  - how vendors expand watchlists ("snowballing");
  - exact nomenklatura enum labels;
  - the GLEIF relationship-period fields.
