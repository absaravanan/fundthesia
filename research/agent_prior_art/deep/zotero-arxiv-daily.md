# zotero-arxiv-daily (TideDra/zotero-arxiv-daily): code-level deep dive

## 1. Facts
- About 6.15k stars. The last commit on 2026-11-01 is a keep-alive bot; real code changes are recent too (v2 refactor with multi-source retrievers).
- **Licence:** **AGPL-3.0** (`LICENSE`). Python, run via GitHub Actions cron.
- **Dependencies** (`pyproject.toml`): pyzotero, feedparser, arxiv, sentence-transformers≥5.2 + torch + peft, scikit-learn, openai≥2.24, tiktoken, hydra-core/omegaconf, pymupdf4llm, trafilatura, aiosmtpd, loguru.
- **Size:** tiny. About 10 source files under `src/zotero_arxiv_daily/`.

## 2. Architecture map
1. `executor.py: Executor.run()`:
   1. `fetch_zotero_corpus()` (pyzotero; drops items with empty `abstractNote`).
   2. `filter_corpus()`: glob `include_path`/`ignore_path` over the collection paths.
   3. For each source, run `retriever.retrieve_papers()`.
   4. `reranker.rerank(all_papers, corpus)` → `[:max_paper_num]` (100).
   5. For each paper, sequentially: `generate_tldr` + `generate_affiliations`.
   6. `render_email` → `send_email`.
2. **Retrievers** (`retriever/arxiv_retriever.py`):
   - Parses `https://rss.arxiv.org/atom/{cat+cat}` with feedparser and retries.
   - Filters `arxiv_announce_type ∈ {new}` (plus `cross` if `include_cross_list`), i.e. today's announcements only.
   - Cleans abstracts with a regex that strips "arXiv:… Announce Type: … Abstract:".
   - Full-text extraction tries HTML, then PDF, then the source tar, each run in a subprocess with a hard timeout (`_run_with_hard_timeout`).
   - There are sibling retrievers for bioRxiv, medRxiv and chemRxiv.
3. **Rerankers** (`reranker/base.py`, `local.py`, `api.py`): a registry decorator `@register_reranker("local"|"api")`.
4. **Data model** (`protocol.py`): `Paper` (source, title, authors, abstract, url, pdf_url, full_text, tldr, affiliations, score) and `CorpusPaper` (title, abstract, added_date, paths).
5. **Email** (`construct_email.py`): inline-styled HTML table blocks.

## 3. Reusable components

### A. Seed-similarity relevance scoring (the core)
- **Path:** `reranker/base.py: BaseReranker.rerank`
- **Mechanics** (exact):
  ```python
  corpus = sorted(corpus, key=lambda x: x.added_date, reverse=True)
  w = 1 / (1 + np.log10(np.arange(len(corpus)) + 1))   # rank-based, not age-based
  w = w / w.sum()
  sim = get_similarity_score([c.abstract for c in candidates], [c.abstract for c in corpus])  # cosine
  scores = (sim * w).sum(axis=1) * 10
  ```
  - The score is a **time-decayed weighted mean cosine similarity** between each candidate abstract and *every* seed abstract.
  - The decay is by **recency rank** of when the seed was added to Zotero, not by its date. The newest seed gets weight ∝1, the 10th gets 1/2, the 100th 1/3 and the 1000th 1/4. That is a very gentle log decay, so older interests never vanish.
  - The ×10 is cosmetic.
  - The display thresholds in `get_stars` are `low=6, high=8`, i.e. mean cosine 0.6–0.8. Stars are commented out now, and the raw score is shown to 1 decimal.
- **Embeddings:**
  - local: `jinaai/jina-embeddings-v5-text-nano-retrieval` via `SentenceTransformer(..., trust_remote_code=True)` with `encode_kwargs: {task: retrieval, prompt_name: document}`, then `encoder.similarity`.
  - api: an OpenAI-compatible `embeddings.create` in batches of 64, L2-normalised dot product.
- **Maps to:** our **score** stage, as the "seed-similarity baseline" that the logistic model must beat. Seeds = items the AI team or PMs have starred, or the register's thesis texts. Candidates = new papers, repos and posts.
- **Adopt:** **reimplement** (AGPL forbids copying into our repo, and the idea itself is ~10 lines and unprotectable). Use our existing embedding model via OpenRouter or a local small embedder.
- **Effort:** S.

### B. One-sentence TL;DR
- **Path:** `protocol.py: Paper._generate_tldr_with_llm`
- **Mechanics:**
  - The system prompt is "summarizes scientific paper… core idea… answer in {lang}".
  - The user prompt has title + abstract + "Preview of main content" (full text), truncated to **4000 tokens** using the gpt-4o tiktoken encoder.
  - If the call fails, it falls back to the abstract.
- **Affiliations:** a second call on the first **2000 tokens** of full text returns a Python list of top-level affiliations sorted by author order. The parse is regex `\[.*?\]` → `json.loads` → `set` (which loses the order, a bug).
- **Maps to:** triage (cheap LLM) for the arXiv connector. Affiliation extraction maps to **register/identity resolution**: is a paper from a tracked lab or person?
- **Adopt:** reimplement as a single batched structured call. One JSON `{tldr, affiliations[], lab_match}` per paper over title + abstract + the first page, with a cheap model. Batch across papers to fit the €100 budget.
- **Effort:** S.

### C. arXiv RSS ingest specifics
- **Path:** `arxiv_retriever.py: _retrieve_raw_papers`, `_clean_abstract`
- **Mechanics:** The RSS feed (not the API) gives exactly the day's new announcements. Use `announce_type` to exclude replacements, and cross-lists unless enabled. Text is extracted in sandboxed subprocesses with hard timeouts.
- **Maps to:** ingest (arXiv connector), dedup (skip `replace`).
- **Adopt:** idea. Our connector framework already has arXiv. Check that it filters `announce_type` and handles the empty feed on weekends and holidays.
- **Effort:** S.

### D. Email rendering
- **Path:** `construct_email.py: get_block_html`, `render_email`, `get_stars`
- **Mechanics:** One inline-CSS `<table>` per paper with title, authors (first 3 … last 2 when there are more than 5), affiliations (≤5), a relevance number, the TL;DR and a PDF button. An empty day renders "No Papers Today". Inline CSS is used because email clients strip `<style>`.
- **Maps to:** digests (AI team daily email/inbox).
- **Adopt:** idea only. We render digests with our own Jinja templates.
- **Effort:** S.

## 4. Prompt and schema patterns worth copying
- **Token-budgeted context:** title + abstract + truncated full-text "preview". This cheap trick boosts TL;DR specificity over abstract-only.
- **Fallback chain on failure:** TL;DR → abstract, affiliations → None, so the digest never breaks.
- **"Top-level affiliation only, deduplicated"** is the right normalisation for lab matching. Pair it with our alias table.

## 5. Pitfalls and anti-patterns
- **Re-embeds the entire seed corpus on every run.** There is no embedding cache, so cost and latency grow with library size. We should store seed embeddings in pgvector and embed only new candidates.
- **Weighted mean over all seeds dilutes multi-interest users.** A candidate that perfectly matches one niche interest scores low if the library is broad. **Better baselines:**
  - max-sim, or top-k mean, over seeds;
  - per-cluster max (k-means the seeds into interests);
  - kNN vote.

  We should evaluate mean (the zotero baseline) against max and top-k as baselines for our scorer.
- **The decay is rank-based, not age-based.** Bulk-importing 500 old papers shifts every weight. If we copy the idea, use age in days (e.g. half-life) keyed on the star date.
- **No thresholding.** It always sends the top `max_paper_num` (100), however weak, and absolute cosine scales differ per embedder, so the 6/8 star thresholds are model-specific. We need calibrated, per-model cutoffs or a percentile vs history.
- **Sequential LLM calls.** It makes 2 calls per paper ×100 with no batching or concurrency, and the hard-coded gpt-4o tokenizer is used for any model.
- **Affiliation parse loses order.** `list(set(...))` drops the order the prompt asked for, and the regex parse is fragile.
- **`trust_remote_code=True`** on the HF model is a supply-chain risk.

## 6. Licence
**AGPL-3.0, idea only.** Do not copy code, prompts verbatim or templates into our MIT/Apache repo. The scoring formula (weighted mean cosine with log-rank decay) is a trivial mathematical idea, and we can reimplement it independently from this description. Cite it as the baseline ("zotero-arxiv-daily style seed similarity") in the evaluation write-up.

## Reuse verdict for our seed-similarity baseline
Implement `seed_sim_baseline(candidate_emb, seed_embs, seed_ages)` in our scorer with three variants:
1. `mean_logrank`: a faithful replica of this repo's formula.
2. `max`
3. `topk_mean(k=5)`

Report AUC/precision@k of each against our logistic model on labelled alerts. Store embeddings once (pgvector) and embed new items in the ingest job. This takes about half a day.
