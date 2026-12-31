"""Sample intel content: the analyst-facing pages (Today, Insight, Theses, Reports, Corrections, Watch, catch-up).

Writes source items, stories (+ members, timeline markers), evidence, extractions, insights (with revisions, a
correction and a retraction), why-flagged traces, the insight ledger, follow-ups / watch conditions, debates,
frozen forecasts (decision log, some settled), alerts, feedback, corrections, a watchlist and products (notes,
digests, reviews, memo, radar, catch-up). Everything references register ids that exist (labs, theses, pillars,
instruments) and exposure paths are read from the knowledge graph, not invented.

Keys: every PK starts with ``smp`` except where the UI needs a fixed shape: evidence ids are ``ev-smpNNNN`` (the
citation chips only render ``[ev-…]``), and the two hash-chained ledgers (``insight_ledger``, ``decision_log``)
use integer ``seq`` keys, so they are cleared by ``insight_id LIKE 'smp%'``.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, text

from db.data_models import Evidence
from db.insight_models import (
    Alert,
    Correction,
    Debate,
    DecisionLog,
    Extraction,
    Feedback,
    FollowUp,
    Insight,
    InsightLedger,
    Product,
    Story,
    StoryItem,
    StoryTimeline,
    Watchlist,
    WhyFlagged,
)
from db.platform_models import Connection, SourceItem
from db.types import canonical_json, sha256

SCORE_VERSION = "g87d9b50513eb-m49cb871226eb"
RUNS = [f"smp_run_{i:02d}" for i in range(1, 9)]
SAMPLE = {"sample": True}

MATERIALITY = {
    "m1": ("critical", "Direct revenue line or financing signal for a held name, from a filing or the lab"),
    "m2": ("critical", "Key-person risk or a new competitor; BIT reacts to these within days"),
    "m3": ("critical", "Safety events shift the infrastructure mix (T7) and can shock the AI trade"),
    "m4": ("high", "Corroborated deal or financing news touching the exposure map"),
    "m5": ("high", "Deal or financing news on the exposure map, single source"),
    "m6": ("high", "Capability jump can threaten a moat or confirm a thesis"),
    "m7": ("high", "Open-weight model may beat the price-performance frontier: adopt or trial candidate"),
    "m8": ("high", "Pricing change moves token demand (T2) and margins"),
    "m9": ("high", "Strategic move touches a held name (including vertical-agent moat threats)"),
    "m10": ("medium", "New development on the exposure map"),
    "m11": ("low", "Kept for the trend radar, not for alerts"),
    "m99": ("low", "Default: no rule matched"),
}
AI_TYPES = ("open_model", "release", "capability", "pricing", "research")

# connector per source kind: reuse the fixture demo's source connections (owned by the register, not by us)
CONN = {"filing": ("conn-anthropic_s1", "edgar"), "article": ("conn-openai_round", "rss"),
        "news": ("conn-openai_round", "rss"), "release": ("conn-open_model", "huggingface"),
        "model": ("conn-open_model", "huggingface"), "paper": ("conn-open_model", "huggingface"),
        "tweet": ("conn-talent_move", "x"), "post": ("conn-iren_terms", "rss")}

# ---------------------------------------------------------------------------------------------------------------
# Insight specs. d = days before now (available_at). src = (kind, url, title, before, quote, after).
# exp = [(entity, ticker, impact)] where impact is up/down; the path itself comes from the KG exposure edges.
# th = [(thesis, pillar, impact, why)].
# ---------------------------------------------------------------------------------------------------------------

INSIGHTS: list[dict[str, Any]] = [
    dict(
        k="01", d=0.2, type="pricing", row="m8", status="published", ents=["lab:openai"], novelty=0.7, corr=2,
        claim="OpenAI cut GPT-5.1 API input pricing 40% to $0.75 per million tokens and halved cached-input pricing.",
        src=[("article", "https://openai.example/api/pricing-update-nov",
              "API pricing update: lower input and cache prices",
              "Starting today, developers pay less for every request.",
              "GPT-5.1 input tokens now cost $0.75 per million, down from $1.25, and cached input drops to $0.06",
              "Output pricing is unchanged at $10 per million tokens."),
             ("news", "https://news.example/openai-price-cut-volume",
              "OpenAI price cut aimed at agent workloads, developers say",
              "Two enterprise customers said the cut targets long agent loops.",
              "cached-input share on our agent traffic is above 70%, so our blended bill falls by roughly a third",
              "one CTO said, asking not to be named.")],
        exp=[("lab:openai", "MSFT", "up"), ("lab:openai", "NVDA", "up")],
        th=[("T2", "pillar:T2:p1", "supports", "Price cut aimed at volume; agent loops are cache-heavy"),
            ("T16", "pillar:T16:p1", "supports", "Cache discount targets agent traffic specifically")],
        inv={"what_it_means": "Blended price for cache-heavy agent traffic falls ~33%; volume elasticity, not "
                              "margin, is the bet [ev-smp01-2].",
             "suggested_step": "Check MSFT Azure OpenAI pricing pass-through in next week's channel checks.",
             "time_sensitivity": "days"},
        ai={"adopt": "trial", "effort": "low (config change)", "cost": "$0.75 in / $10 out per Mtok",
            "benchmarks": {"SWE-bench Verified": "74.9", "our eval (support-agent)": "pending"},
            "how_to_try": "model=\"gpt-5.1\"  # set prompt_cache_key per session to hit the $0.06 cached rate"},
        falsifier="OpenAI token volume (OpenRouter share) does not rise within 30 days of the cut.",
        swing="Whether competitors match within two weeks.",
        forecast=None),
    dict(
        k="02", d=0.4, type="compute_deal", row="m1", status="published", ents=["lab:openai"], novelty=0.85,
        corr=3, rising=True,
        claim="OpenAI and Oracle expanded their Stargate agreement by 1.4 GW across two new Texas sites, "
              "taking contracted Oracle capacity to ~5.9 GW.",
        src=[("article", "https://oracle.example/news/stargate-expansion",
              "Oracle and OpenAI expand Stargate partnership",
              "Oracle today announced two additional campuses for OpenAI.",
              "an additional 1.4 gigawatts of capacity across Shackelford County and Milam County, Texas",
              "with first capacity expected in the second half of 2027."),
             ("news", "https://news.example/oracle-openai-rpo",
              "Oracle's OpenAI backlog grows again; analysts flag concentration",
              "Analysts estimate the expansion adds materially to remaining performance obligations.",
              "brings OpenAI's contracted Oracle capacity to roughly 5.9 GW, about 60% of Oracle's total AI backlog",
              "according to two people familiar with the contracts."),
             ("filing", "https://filings.example/orcl-8k-2026-11",
              "Oracle Corp 8-K: material definitive agreement",
              "Item 1.01 Entry into a Material Definitive Agreement.",
              "The amendment extends the term to fifteen years and includes customer prepayments for initial phases",
              "Further terms are confidential.")],
        exp=[("lab:openai", "ORCL", "up"), ("lab:openai", "NVDA", "up"), ("lab:openai", "MSFT", "up"),
             ("lab:openai", "000660.KS", "up")],
        th=[("T1", "pillar:T1:p1", "supports", "Another GW-scale capacity deal while access is still rationed"),
            ("T3", "pillar:T3:p1", "supports", "Prepayments for initial phases reduce counterparty risk"),
            ("T11", "pillar:T11:p1", "supports", "Site-level financing sits off OpenAI's balance sheet")],
        inv={"what_it_means": "Third GW-scale expansion this year; ORCL backlog concentration on one customer "
                              "rises to ~60% [ev-smp02-2].",
             "suggested_step": "Size ORCL vs. NVDA exposure; concentration is the bear's crux.",
             "questions": ["How much of the prepayment covers phase 2?", "Who finances the Milam County site?"],
             "time_sensitivity": "hours"},
        ai={"adopt": "n/a"},
        falsifier="Oracle's next 10-Q shows no RPO step-up or discloses delayed phases.",
        swing="Prepayment share for the later phases.",
        forecast={"ticker": "ORCL", "direction": "up", "horizon_days": 20, "p": 0.62,
                  "basis": "5 prior OpenAI capacity announcements: median 20d AR +4.1% for ORCL"}),
    dict(
        k="03", d=0.7, type="open_model", row="m7", status="published", ents=["lab:qwen"], novelty=0.75, corr=2,
        claim="Alibaba's Qwen released Qwen3.5-235B-A22B under Apache-2.0; it scores 71.8 on SWE-bench Verified, "
              "within 3 points of the best closed model at about one-eighth of the API price.",
        src=[("model", "https://hf.example/Qwen/Qwen3.5-235B-A22B",
              "Qwen/Qwen3.5-235B-A22B model card",
              "Qwen3.5 is our latest mixture-of-experts release.",
              "Qwen3.5-235B-A22B achieves 71.8 on SWE-bench Verified and 68.2 on Terminal-Bench 2.0",
              "Weights are released under the Apache 2.0 licence."),
             ("article", "https://alibabacloud.example/qwen35-pricing",
              "Model Studio pricing: Qwen3.5",
              "Qwen3.5 is available on Model Studio today.",
              "priced at $0.40 per million input tokens and $1.60 per million output tokens",
              "with batch discounts of 50%.")],
        exp=[("lab:qwen", "BABA", "up"), ("lab:deepseek", "NVDA", "down")],
        th=[("T10", "pillar:T10:p1", "supports", "Near-frontier open weights at ~1/8 the price")],
        inv={"what_it_means": "Open-weight price-performance keeps compressing US API margins; BABA cloud "
                              "gets the inference volume.",
             "suggested_step": "Track Qwen3.5 share on OpenRouter for two weeks."},
        ai={"adopt": "trial", "effort": "medium (self-host 8xH200 or Model Studio API)", "licence": "Apache-2.0",
            "cost": "$0.40 in / $1.60 out per Mtok",
            "benchmarks": {"SWE-bench Verified": 71.8, "Terminal-Bench 2.0": 68.2},
            "how_to_try": "vllm serve Qwen/Qwen3.5-235B-A22B --tensor-parallel-size 8 --max-model-len 131072"},
        falsifier="Independent SWE-bench re-runs land more than 5 points below the reported 71.8.",
        swing="Independent eval reproduction.",
        forecast=None),
    dict(
        k="04", d=0.9, type="strategy", row="m9", status="caveated", ents=["lab:microsoft_ai", "lab:openai"],
        novelty=0.6, corr=1,
        claim="Microsoft AI made its in-house MAI-2 model the default for Copilot consumer chat in the US, "
              "routing an estimated 30% of Copilot traffic away from OpenAI models.",
        src=[("article", "https://microsoft.example/blog/mai-2-copilot",
              "MAI-2 now powers Copilot",
              "Starting this week, Copilot users in the US will see faster answers.",
              "MAI-2 is now the default model for Copilot chat in the United States",
              "OpenAI models remain available for complex reasoning tasks."),
             ("news", "https://news.example/copilot-routing-estimate",
              "How much Copilot traffic leaves OpenAI? Analysts guess",
              "The company did not give a share.",
              "we estimate around 30% of Copilot consumer queries now route to MAI-2",
              "an analyst note said, based on latency sampling.")],
        exp=[("lab:microsoft_ai", "MSFT", "up"), ("lab:openai", "MSFT", "down")],
        th=[("T14", "pillar:T14:p1", "supports", "App owners substitute their own models")],
        inv={"what_it_means": "MSFT margin positive if MAI-2 inference is cheaper; the 30% share is an analyst "
                              "estimate, not disclosed.",
             "suggested_step": "Treat the share as unverified until MSFT comments on the earnings call."},
        ai={"adopt": "watch"},
        falsifier="Microsoft discloses a materially lower routing share.",
        swing="Disclosed routing share.",
        caveat={"claim": "caveated"},
        struck=("Microsoft confirmed the 30% routing share.", "not supported by the cited source"),
        forecast=None),
    dict(
        k="05", d=1.1, type="talent_move", row="m2", status="published",
        ents=["lab:google_deepmind", "lab:thinking_machines"], novelty=0.8, corr=2, person_tier=2,
        claim="Three senior Gemini inference engineers, including the lead of TPU serving, left Google DeepMind "
              "for Thinking Machines Lab this week.",
        src=[("tweet", "https://x.example/tml/status/1", "Thinking Machines Lab welcomes new team members",
              "Excited to share some news.",
              "three engineers who built Gemini's TPU serving stack are joining us to lead inference",
              "Welcome!"),
             ("news", "https://news.example/deepmind-inference-departures",
              "DeepMind loses inference leads to Thinking Machines",
              "The departures follow a reorganisation of Gemini serving.",
              "the group included the engineer who led TPU serving for Gemini 2.5 and 3",
              "people familiar said.")],
        exp=[("lab:google_deepmind", "GOOGL", "down")],
        th=[("T14", "pillar:T14:p1", "supports", "Inference talent moves to an application-layer lab")],
        inv={"what_it_means": "Key-person risk on Gemini serving cost curve; small for GOOGL, meaningful for "
                              "TML's serving ambitions.",
             "suggested_step": "No action; watch for further Gemini serving departures."},
        ai={"adopt": "n/a"},
        falsifier="Gemini serving latency/price roadmap ships on schedule in Q1.",
        forecast=None),
    dict(
        k="06", d=1.5, type="financing", row="m5", status="caveated", ents=["lab:xai"], novelty=0.7, corr=1,
        claim="xAI is raising $15bn of equity at a $230bn pre-money valuation, with about $5bn earmarked for "
              "Colossus 2 GPUs.",
        src=[("news", "https://news.example/xai-raise-230bn",
              "xAI seeks $15bn at $230bn valuation",
              "The round is being marketed to sovereign funds.",
              "raising $15 billion at a pre-money valuation of $230 billion, with roughly $5 billion set aside for GPUs",
              "people briefed on the talks said. xAI did not comment.")],
        exp=[("lab:xai", "NVDA", "up"), ("lab:xai", "DELL", "up"), ("lab:xai", "SMCI", "up")],
        th=[("T3", "pillar:T3:p2", "supports", "Labs still raise near target"),
            ("T5", "pillar:T5:p2", "supports", "Capital markets open to labs")],
        inv={"what_it_means": "If closed, ~$5bn of GPU orders flows to NVDA via DELL/SMCI racks in H1.",
             "suggested_step": "Wait for a second source before acting."},
        ai={"adopt": "n/a"},
        falsifier="Round closes below $10bn or at a lower valuation.",
        caveat={"forecast": "blocked", "claim": "caveated"},
        forecast={"ticker": "DELL", "direction": "up", "horizon_days": 20, "p": 0.55,
                  "basis": "single source; withheld until corroborated"}),
    dict(
        k="07", d=1.7, type="research", row="m10", status="published", ents=["lab:nvidia_research"],
        novelty=0.55, corr=1,
        claim="NVIDIA Research published an FP4 pre-training recipe that matches BF16 loss for a 12B model over "
              "1T tokens, using 2.1x less memory per GPU.",
        src=[("paper", "https://arxiv.example/abs/2611.04211",
              "Stable FP4 Pre-training at Scale",
              "We present a recipe for end-to-end FP4 training.",
              "matches the BF16 baseline within 0.3% validation loss over 1T tokens while using 2.1x less memory",
              "Code is released.")],
        exp=[("lab:nvidia_research", "NVDA", "up")],
        th=[("T1", "pillar:T1:p1", "supports", "Blackwell FP4 path stretches effective compute")],
        inv={"what_it_means": "Raises effective training throughput on Blackwell; mildly NVDA-positive."},
        ai={"adopt": "watch", "effort": "high (training stack change)", "licence": "Apache-2.0 (code)",
            "how_to_try": "https://github.example/NVIDIA/fp4-pretrain"},
        falsifier="No major lab adopts FP4 pre-training within two quarters.",
        forecast=None),
    dict(
        k="08", d=1.9, type="release", row="m6", status="published", ents=["lab:google_deepmind"], novelty=0.65,
        corr=2,
        claim="Google DeepMind made Gemini 3 Ultra generally available on Vertex AI with a 2M-token context window "
              "and context caching at 25% of the input price.",
        src=[("article", "https://deepmind.example/blog/gemini-3-ultra-ga",
              "Gemini 3 Ultra is generally available",
              "Today Gemini 3 Ultra moves to general availability.",
              "a 2 million token context window, with context caching billed at 25% of the standard input price",
              "Available in Vertex AI and the Gemini API."),
             ("news", "https://news.example/gemini-ultra-ga",
              "Google's Gemini 3 Ultra goes GA with record context",
              "The release follows a three-month preview.",
              "the longest context window offered by a frontier lab at general availability",
              "said the company.")],
        exp=[("lab:google_deepmind", "GOOGL", "up"), ("lab:google_deepmind", "AVGO", "up")],
        th=[("T6", "pillar:T6:p1", "supports", "2M-token context raises KV memory per request"),
            ("T14", "pillar:T14:p1", "supports", "Capability jump available to app builders")],
        inv={"what_it_means": "Long-context GA is memory-intensive serving: supportive for HBM demand (T6)."},
        ai={"adopt": "watch", "effort": "low", "cost": "$2.50 in / $15 out per Mtok",
            "benchmarks": {"MRCR 1M": 0.71, "SWE-bench Verified": 73.4},
            "how_to_try": "gcloud ai models describe gemini-3-ultra --region=us-central1"},
        falsifier="Long-context usage stays below 5% of Gemini API tokens.",
        forecast=None),
    dict(
        k="09", d=2.3, type="capability", row="m6", status="published", ents=["lab:anthropic"], novelty=0.7,
        corr=2,
        claim="Anthropic reported its agents now complete 50% of 7.5-hour software tasks autonomously, up from "
              "about 2 hours in May, and opened a healthcare claims agent to enterprise customers.",
        src=[("article", "https://anthropic.example/news/agent-horizons",
              "Measuring agent task horizons",
              "We track the length of tasks our agents complete reliably.",
              "complete 50% of software tasks that take a skilled engineer about 7.5 hours",
              "up from roughly two hours in May."),
             ("article", "https://anthropic.example/news/claims-agent",
              "A claims agent for healthcare payers",
              "Starting today, enterprise customers can deploy the agent.",
              "processes prior-authorisation and claims appeals end to end",
              "with human review on denials.")],
        exp=[("lab:anthropic", "HNGE", "down"), ("lab:anthropic", "AMZN", "up")],
        th=[("T12", "pillar:T12:p1", "supports", "Lab launches a vertical agent into healthcare claims"),
            ("T16", "pillar:T16:p1", "supports", "Longer task horizons raise agent token share")],
        inv={"what_it_means": "Direct moat threat to HNGE's claims workflow; AMZN gains via Bedrock volume.",
             "suggested_step": "Review HNGE position sizing against the vertical-agent thesis (T12).",
             "risks": ["Horizon metric is lab-reported, not independently measured"]},
        ai={"adopt": "watch", "benchmarks": {"50% task horizon": "7.5h"}},
        falsifier="Independent METR-style measurement finds a horizon under 4 hours.",
        forecast={"ticker": "HNGE", "direction": "down", "horizon_days": 20, "p": 0.58,
                  "basis": "3 prior vertical-agent launches vs incumbent app names: median 20d AR -3.2%"}),
    dict(
        k="10", d=2.6, type="research", row="m11", status="published", ents=["lab:deepseek"], novelty=0.5, corr=1,
        claim="DeepSeek published a sparse-attention method that cuts KV-cache memory 60% at 128k context with "
              "under 1 point of benchmark loss.",
        src=[("paper", "https://arxiv.example/abs/2611.06120",
              "Native Sparse Attention v2",
              "Long-context inference is bounded by KV-cache memory.",
              "reduces KV-cache memory by 60% at 128k context with less than one point average degradation",
              "We release kernels for H800 and H20.")],
        exp=[("lab:deepseek", "NVDA", "down"), ("lab:openai", "MU", "down")],
        th=[("T6", "pillar:T6:p1", "weakens", "Less KV memory per request at long context"),
            ("T10", "pillar:T10:p1", "supports", "Efficiency research keeps Chinese serving cost low")],
        inv={"what_it_means": "Efficiency shock to memory-per-accelerator (T6); small and slow, adoption "
                              "takes quarters."},
        ai={"adopt": "watch", "effort": "high (custom kernels)", "licence": "MIT",
            "how_to_try": "https://github.example/deepseek-ai/NSA-v2"},
        falsifier="Frontier labs ship long-context without KV reductions through 2027.",
        forecast=None),
    dict(
        k="11", d=2.8, type="safety_event", row="m3", status="published", ents=["lab:anthropic"], novelty=0.6,
        corr=2,
        claim="Anthropic paused the rollout of its agentic browser feature to new enterprise tenants after a "
              "prompt-injection exploit exfiltrated test data.",
        src=[("article", "https://anthropic.example/news/browser-agent-pause",
              "Pausing new browser-agent tenants",
              "We take security reports seriously.",
              "we are pausing onboarding of new enterprise tenants to the browser agent while we ship mitigations",
              "Existing tenants are unaffected."),
             ("news", "https://news.example/browser-agent-exploit",
              "Researchers show prompt injection against browser agent",
              "The researchers disclosed the issue responsibly.",
              "exfiltrated synthetic customer records from a test tenant via a crafted web page",
              "the write-up says.")],
        exp=[("lab:anthropic", "AMZN", "down")],
        th=[("T7", "pillar:T7:p1", "supports", "Security spend rises with agent deployment"),
            ("T8", "pillar:T8:p1", "supports", "Lab chooses a slower rollout")],
        inv={"what_it_means": "Security incidents slow enterprise agent rollouts; supportive for security "
                              "and DPU spend (T7)."},
        ai={"adopt": "n/a"},
        falsifier="Rollout resumes within two weeks with no further incidents.",
        forecast=None),
    dict(
        k="12", d=4.2, type="compute_deal", row="m1", status="published", ents=["lab:anthropic"], novelty=0.7,
        corr=2,
        claim="IREN added a 300 MW Sweetwater phase to its Anthropic contract, about 85% prepaid, taking "
              "contracted Anthropic capacity to 750 MW.",
        src=[("filing", "https://filings.example/iren-6k-2026-11",
              "IREN Ltd 6-K: contract expansion",
              "IREN today announced an expansion of its agreement.",
              "an additional 300 MW at Sweetwater, with approximately 85% of the incremental contract value prepaid",
              "Energisation is targeted for Q2 2027."),
             ("news", "https://news.example/iren-anthropic-750mw",
              "IREN's Anthropic capacity reaches 750 MW",
              "Shares rose in pre-market trading.",
              "takes contracted Anthropic capacity across IREN sites to 750 MW",
              "the company said on a call.")],
        exp=[("lab:anthropic", "IREN", "up"), ("lab:anthropic", "NVDA", "up")],
        th=[("T3", "pillar:T3:p1", "supports", "Prepaid by a well-funded counterparty"),
            ("T1", "pillar:T1:p1", "supports", "New capacity deal while still rationing"),
            ("T4", "pillar:T4:p1", "supports", "Energised sites with power gain value")],
        inv={"what_it_means": "Held IREN: contracted revenue up ~65%, prepay de-risks funding [ev-smp12-1].",
             "suggested_step": "Update IREN model: 750 MW contracted at ~$22m/MW."},
        ai={"adopt": "n/a"},
        falsifier="Energisation slips beyond Q3 2027.",
        forecast={"ticker": "IREN", "direction": "up", "horizon_days": 20, "p": 0.64,
                  "basis": "prior IREN contract news: 4 of 5 positive 20d AR"}),
    dict(
        k="12u", d=1.3, type="compute_deal", row="m1", status="published", ents=["lab:anthropic"], novelty=0.4,
        corr=2, story="12", revision=2, change_kind="update",
        claim="IREN says the Sweetwater phase for Anthropic will be energised two months early, in April 2027; "
              "contracted Anthropic capacity remains 750 MW.",
        src=[("post", "https://iren.example/news/sweetwater-update",
              "Sweetwater construction update",
              "Construction at Sweetwater is ahead of plan.",
              "we now expect to energise the Anthropic phase in April 2027, two months ahead of schedule",
              "Transformer deliveries are complete.")],
        exp=[("lab:anthropic", "IREN", "up")],
        th=[("T4", "pillar:T4:p1", "supports", "Power is in hand; existing sites gain value")],
        inv={"what_it_means": "Revenue start pulled forward by ~2 months; small positive for IREN FY27."},
        ai={"adopt": "n/a"},
        falsifier="Energisation date slips again.",
        forecast=None),
    dict(
        k="13", d=3.5, type="hiring_shift", row="m10", status="published", ents=["lab:meta_ai"], novelty=0.45,
        corr=1,
        claim="Meta AI's open roles in inference and custom silicon rose 38% quarter on quarter to 412, the "
              "steepest increase among tracked labs.",
        src=[("article", "https://careers.example/meta/ai-infra-snapshot",
              "Meta careers: AI infrastructure roles (snapshot)",
              "Snapshot of public job listings.",
              "412 open roles tagged inference, MTIA or silicon, up from 298 last quarter",
              "Listings were deduplicated by requisition id.")],
        exp=[("lab:meta_ai", "AVGO", "up"), ("lab:meta_ai", "META", "up")],
        th=[("T1", "pillar:T1:p1", "supports", "Hiring for in-house inference capacity")],
        inv={"what_it_means": "MTIA push continues; AVGO custom-silicon line benefits."},
        ai={"adopt": "n/a"},
        falsifier="Role count falls back below 300 next quarter.",
        forecast=None),
    dict(
        k="14", d=5.0, type="financing", row="m4", status="published", ents=["lab:mistral"], novelty=0.7, corr=3,
        claim="Mistral AI closed a €2.4bn Series D at a €28bn valuation; ASML followed on and a French sovereign "
              "fund took a 4% stake.",
        src=[("article", "https://mistral.example/news/series-d",
              "Mistral AI raises €2.4bn",
              "Today we announce our Series D.",
              "a €2.4 billion Series D at a €28 billion post-money valuation",
              "with participation from existing investors including ASML."),
             ("news", "https://news.example/mistral-sovereign-stake",
              "French state fund takes stake in Mistral",
              "The investment is part of a national compute programme.",
              "the sovereign fund will hold about 4% of Mistral after the round",
              "officials said.")],
        exp=[("lab:mistral", "ASML", "up"), ("lab:mistral", "SAP", "up"), ("lab:mistral", "NVDA", "up")],
        th=[("T9", "pillar:T9:p1", "supports", "State money into a national champion"),
            ("T3", "pillar:T3:p2", "supports", "Raised at target")],
        inv={"what_it_means": "Sovereign demand is real money; EU compute orders likely follow (NVDA via "
                              "Mistral Compute)."},
        ai={"adopt": "n/a"},
        falsifier="Mistral Compute capacity orders do not follow within two quarters.",
        forecast=None),
    dict(
        k="15", d=5.5, type="pricing", row="m8", status="published", ents=["lab:deepseek"], novelty=0.5, corr=2,
        claim="DeepSeek cut off-peak API prices 50% for V3.2, to $0.14 per million input tokens between 16:30 and "
              "00:30 UTC.",
        src=[("article", "https://deepseek.example/api-docs/pricing",
              "API pricing: off-peak discount",
              "Prices for deepseek-chat and deepseek-reasoner.",
              "during off-peak hours (UTC 16:30-00:30) input is $0.14 per million tokens, a 50% discount",
              "Cache hits are discounted further.")],
        exp=[("lab:deepseek", "NVDA", "down")],
        th=[("T2", "pillar:T2:p1", "supports", "Price cuts that lift volume"),
            ("T10", "pillar:T10:p1", "supports", "Cost leadership from a Chinese open lab")],
        inv={"what_it_means": "Batch and agent workloads shift to off-peak; pressure on US mid-tier pricing."},
        ai={"adopt": "adopt", "effort": "low", "licence": "MIT (weights)", "cost": "$0.14 in off-peak",
            "how_to_try": "curl https://api.deepseek.example/chat/completions -d '{\"model\":\"deepseek-chat\"}'"},
        falsifier="OpenRouter DeepSeek volume flat after the cut.",
        forecast=None),
    dict(
        k="16", d=6.2, type="silence", row="m10", status="published", ents=["lab:openai"], novelty=0.4, corr=1,
        claim="OpenAI has gone 104 days without a frontier model release, its longest gap since 2023; staff posts "
              "about training runs fell 70% over the same period.",
        src=[("article", "https://openai.example/index/releases",
              "OpenAI release notes",
              "A list of model releases.",
              "GPT-5.1: released August 3",
              "No later frontier entries.")],
        exp=[("lab:openai", "MSFT", "down")],
        th=[("T5", "pillar:T5:p1", "supports", "Release cadence slowing"),
            ("T8", "pillar:T8:p1", "supports", "Consistent with a paced frontier")],
        inv={"what_it_means": "Silence often precedes a major release; also consistent with T5 deceleration."},
        ai={"adopt": "n/a"},
        falsifier="Frontier release within 30 days.",
        forecast=None),
    dict(
        k="17", d=6.8, type="open_model", row="m7", status="published", ents=["lab:moonshot"], novelty=0.6,
        corr=2,
        claim="Moonshot AI released Kimi K3 open weights (1T-parameter MoE) that rank #4 on agentic tool-use "
              "benchmarks, ahead of every US open-weight model.",
        src=[("model", "https://hf.example/moonshotai/Kimi-K3",
              "moonshotai/Kimi-K3 model card",
              "Kimi K3 is a 1T-parameter mixture-of-experts model.",
              "ranks fourth overall on tau2-bench and first among open-weight models",
              "Released under a modified MIT licence.")],
        exp=[("lab:moonshot", "BABA", "up"), ("lab:moonshot", "0700.HK", "up")],
        th=[("T10", "pillar:T10:p1", "supports", "Near-frontier rank for an open model")],
        inv={"what_it_means": "Another Chinese open model at near-frontier rank; BABA/Tencent are holders."},
        ai={"adopt": "trial", "effort": "medium", "licence": "modified MIT",
            "benchmarks": {"tau2-bench": "#4 overall"},
            "how_to_try": "vllm serve moonshotai/Kimi-K3 --tensor-parallel-size 16"},
        falsifier="Rank falls out of top 10 within a month.",
        forecast=None),
    dict(
        k="18", d=9.0, type="compute_deal", row="m4", status="suppressed", ents=["lab:openai"], novelty=0.7,
        corr=2, story="18",
        claim="CoreWeave expanded its OpenAI contract by $11.9bn.",
        src=[("news", "https://news.example/coreweave-openai-11-9bn",
              "CoreWeave expands OpenAI deal",
              "CoreWeave said it signed an expansion.",
              "an expansion of up to $11.9 billion with OpenAI",
              "the company said.")],
        exp=[("lab:openai", "CRWV", "up"), ("lab:openai", "NVDA", "up")],
        th=[("T11", "pillar:T11:p1", "supports", "Neocloud capacity funded off balance sheet")],
        inv={"what_it_means": "Neocloud capacity for OpenAI grows."}, ai={"adopt": "n/a"},
        falsifier="CRWV 10-Q shows a smaller backlog increase.", forecast=None),
    dict(
        k="18c", d=6.0, type="compute_deal", row="m4", status="published", ents=["lab:openai"], novelty=0.5,
        corr=2, story="18", revision=2, change_kind="correction",
        claim="CoreWeave expanded its OpenAI contract by $6.5bn; the earlier $11.9bn figure was the original "
              "March contract, not the expansion.",
        src=[("filing", "https://filings.example/crwv-8k-2026-11",
              "CoreWeave Inc 8-K",
              "On the date above, the Company entered into an amendment.",
              "increases the total contract value by up to $6.5 billion, bringing the aggregate to approximately $22.4 billion",
              "The amendment does not change the term.")],
        exp=[("lab:openai", "CRWV", "up"), ("lab:openai", "NVDA", "up")],
        th=[("T11", "pillar:T11:p1", "supports", "Neocloud capacity funded off balance sheet")],
        inv={"what_it_means": "Smaller expansion than first reported; aggregate OpenAI backlog at CRWV "
                              "~$22.4bn [ev-smp18c-1]."},
        ai={"adopt": "n/a"},
        falsifier="CRWV 10-Q shows a smaller backlog increase.",
        forecast={"ticker": "CRWV", "direction": "up", "horizon_days": 5, "p": 0.55,
                  "basis": "neocloud contract news, n=6"}),
    dict(
        k="19", d=12.0, type="financing", row="m5", status="published", ents=["lab:openai"], novelty=0.55, corr=2,
        claim="OpenAI completed a $10bn employee secondary sale at a $500bn valuation, with SoftBank and Thrive "
              "as the largest buyers.",
        src=[("news", "https://news.example/openai-secondary-500bn",
              "OpenAI secondary values company at $500bn",
              "The sale closed this week.",
              "a $10 billion secondary share sale at a $500 billion valuation",
              "with SoftBank and Thrive Capital among the largest buyers.")],
        exp=[("lab:openai", "9984.T", "up"), ("lab:openai", "MSFT", "up")],
        th=[("T3", "pillar:T3:p2", "supports", "Private markets still price labs at a premium"),
            ("T5", "pillar:T5:p2", "supports", "Capital markets open")],
        inv={"what_it_means": "Marks SoftBank's OpenAI stake up ~12% vs its last mark."},
        ai={"adopt": "n/a"},
        falsifier="Next primary round prices below $500bn.",
        forecast={"ticker": "9984.T", "direction": "up", "horizon_days": 5, "p": 0.57,
                  "basis": "SoftBank reaction to OpenAI marks, n=4"}),
    dict(
        k="20", d=15.0, type="trend", row="m10", status="published", ents=["lab:openai", "lab:anthropic"],
        novelty=0.6, corr=2,
        claim="Agent workloads reached 41% of tokens routed through OpenRouter in October, up from 22% in Q2.",
        src=[("article", "https://openrouter.example/rankings/oct-2026",
              "OpenRouter: October usage report",
              "Monthly token usage by category.",
              "agentic workloads accounted for 41% of tokens, up from 22% in the second quarter",
              "Coding agents are the largest single category.")],
        exp=[("lab:anthropic", "AMZN", "up"), ("lab:openai", "MSFT", "up")],
        th=[("T16", "pillar:T16:p1", "supports", "Agent token share rising quickly"),
            ("T2", "pillar:T2:p1", "supports", "Token volume driver")],
        inv={"what_it_means": "Agent share nearly doubled in two quarters; supportive of inference capex."},
        ai={"adopt": "n/a"},
        falsifier="Agent share flat or down in November.",
        forecast=None),
    dict(
        k="21", d=18.0, type="compute_deal", row="m5", status="published", ents=["lab:microsoft_ai"], novelty=0.6,
        corr=2,
        claim="Microsoft paused two planned Wisconsin data-centre phases (about 900 MW) pending grid "
              "interconnection, shifting near-term capacity to leased sites.",
        src=[("news", "https://news.example/microsoft-wisconsin-pause",
              "Microsoft pauses Wisconsin phases",
              "The company confirmed the change in a statement.",
              "pausing two planned phases in Mount Pleasant while we await grid interconnection",
              "Microsoft said it remains committed to the region.")],
        exp=[("lab:microsoft_ai", "MSFT", "down")],
        th=[("T4", "pillar:T4:p1", "supports", "New builds slow on power"),
            ("T1", "pillar:T1:p2", "weakens", "Hyperscaler pausing self-build capacity")],
        inv={"what_it_means": "Power, not demand, is the binding constraint here; leased capacity (IREN, "
                              "NBIS) gains pricing power."},
        ai={"adopt": "n/a"},
        falsifier="Microsoft cancels rather than pauses, or cuts FY capex guide.",
        forecast=None),
    dict(
        k="22", d=22.0, type="talent_move", row="m2", status="published", ents=["lab:ssi", "lab:meta_ai"],
        novelty=0.7, corr=2, person_tier=2,
        claim="Safe Superintelligence hired about 20 researchers from Meta's superintelligence group in six weeks, "
              "according to profile changes and two people familiar.",
        src=[("news", "https://news.example/ssi-hires-from-meta",
              "SSI poaches researchers from Meta",
              "The hires span pre-training and RL.",
              "about 20 researchers have moved from Meta's superintelligence group to SSI since early October",
              "two people familiar said.")],
        exp=[("lab:meta_ai", "META", "down")],
        th=[("T5", "pillar:T5:p2", "supports", "SSI funded to hire aggressively")],
        inv={"what_it_means": "Retention problem at Meta's flagship lab after its 2025 hiring spree."},
        ai={"adopt": "n/a"},
        falsifier="Meta's next model ships on schedule.",
        forecast=None),
    dict(
        k="23", d=26.0, type="release", row="m6", status="published", ents=["lab:openai"], novelty=0.75, corr=3,
        claim="OpenAI launched an enterprise agent platform with prebuilt travel-and-expense and procurement agents "
              "at $30 per seat per month.",
        src=[("article", "https://openai.example/index/enterprise-agents",
              "Introducing enterprise agents",
              "Agents that complete work across your systems.",
              "prebuilt agents for travel and expense, procurement and IT, at $30 per seat per month",
              "Generally available to Enterprise customers.")],
        exp=[("lab:anthropic", "NAVN", "down"), ("lab:openai", "MSFT", "up")],
        th=[("T12", "pillar:T12:p1", "supports", "Vertical agent into T&E, NAVN's category"),
            ("T16", "pillar:T16:p1", "supports", "Agent platform launch")],
        inv={"what_it_means": "Direct overlap with NAVN's core product at a lower seat price.",
             "suggested_step": "Re-underwrite NAVN on the moat/replaceable split (T12)."},
        ai={"adopt": "watch", "cost": "$30/seat/month"},
        falsifier="NAVN net revenue retention holds above 110% next quarter.",
        forecast={"ticker": "NAVN", "direction": "down", "horizon_days": 20, "p": 0.6,
                  "basis": "vertical-agent launches vs incumbent app names, n=7"}),
    dict(
        k="24", d=30.0, type="financing", row="m1", status="published", ents=["lab:anthropic"], novelty=0.7, corr=2,
        claim="Anthropic's amended S-1 shows Q3 revenue growth slowed to 18% quarter on quarter from 34% in Q2, "
              "while gross margin rose to 61%.",
        src=[("filing", "https://filings.example/anthropic-s1a",
              "Anthropic PBC Form S-1/A",
              "Results of operations for the three months ended September 30.",
              "revenue increased 18% compared with the prior quarter, compared with 34% growth in the second quarter",
              "Gross margin was 61%."),
             ("news", "https://news.example/anthropic-s1a-growth",
              "Anthropic growth slows in amended filing",
              "The amended filing updates numbers through Q3.",
              "growth slowed sharply in the third quarter even as margins improved",
              "analysts said.")],
        exp=[("lab:anthropic", "AMZN", "down"), ("lab:anthropic", "IREN", "down")],
        th=[("T1", "pillar:T1:p2", "weakens", "Lab revenue growth decelerating"),
            ("T5", "pillar:T5:p1", "supports", "Growth slows but stays positive")],
        inv={"what_it_means": "Deceleration is the bear's best datapoint on T1; margin expansion is the "
                              "bull's reply.",
             "suggested_step": "Stress IREN contract coverage if Anthropic growth falls below 10% QoQ."},
        ai={"adopt": "n/a"},
        falsifier="Q4 growth re-accelerates above 25% QoQ.",
        forecast={"ticker": "IREN", "direction": "down", "horizon_days": 20, "p": 0.52,
                  "basis": "lab KPI deceleration events, n=5"}),
    dict(
        k="25", d=35.0, type="compute_deal", row="m10", status="published", ents=["lab:microsoft_ai"],
        novelty=0.5, corr=1,
        claim="Nebius extended its Microsoft capacity contract by five years for $3.1bn, financed through a "
              "project-level SPV.",
        src=[("news", "https://news.example/nebius-microsoft-extension",
              "Nebius extends Microsoft deal",
              "The extension was disclosed in a filing.",
              "a five-year extension worth $3.1 billion, financed through a project-level special purpose vehicle",
              "Nebius said.")],
        exp=[("lab:microsoft_ai", "MSFT", "up")],
        th=[("T11", "pillar:T11:p1", "supports", "SPV financing for neocloud capacity")],
        inv={"what_it_means": "Another SPV-financed neocloud deal; NBIS credit spreads are the tell."},
        ai={"adopt": "n/a"},
        falsifier="SPV financing terms widen materially.",
        forecast=None),
    dict(
        k="26", d=40.0, type="pricing", row="m8", status="published", ents=["lab:anthropic"], novelty=0.6, corr=2,
        claim="Anthropic introduced a 1-hour prompt cache billed at 10% of the input price, extending the cache "
              "window 12x.",
        src=[("article", "https://anthropic.example/docs/prompt-caching",
              "Prompt caching: extended TTL",
              "Cache entries now persist longer.",
              "a 1-hour cache duration, with cache reads billed at 10% of the base input price",
              "Writes cost 2x base input.")],
        exp=[("lab:openai", "MU", "up"), ("lab:openai", "000660.KS", "up")],
        th=[("T6", "pillar:T6:p1", "supports", "Longer caches hold more KV state in memory/storage"),
            ("T2", "pillar:T2:p1", "supports", "Cheaper repeated context lifts volume")],
        inv={"what_it_means": "Longer KV retention = more memory/NAND per serving node (MU, SK hynix)."},
        ai={"adopt": "adopt", "effort": "low", "cost": "cache read 0.1x input",
            "how_to_try": "cache_control={\"type\": \"ephemeral\", \"ttl\": \"1h\"}"},
        falsifier="Cache adoption under 20% of eligible traffic after a quarter.",
        forecast={"ticker": "MU", "direction": "up", "horizon_days": 20, "p": 0.56,
                  "basis": "cache/long-context pricing events, n=5"}),
    dict(
        k="27", d=46.0, type="safety_event", row="m3", status="published", ents=["lab:xai"], novelty=0.55, corr=2,
        claim="xAI delayed the Grok 5 launch by three weeks after pre-deployment testing by the UK AI Security "
              "Institute flagged cyber-offence uplift.",
        src=[("news", "https://news.example/grok5-delay-aisi",
              "Grok 5 delayed after safety testing",
              "xAI confirmed the delay.",
              "delayed by about three weeks after pre-deployment testing flagged cyber-offence capabilities",
              "according to a statement.")],
        exp=[("lab:xai", "NVDA", "down")],
        th=[("T8", "pillar:T8:p1", "supports", "Evaluator access slows a frontier launch"),
            ("T7", "pillar:T7:p1", "supports", "Safety events shift spend toward security")],
        inv={"what_it_means": "External evaluators now gate launches; pace set by testing, not training."},
        ai={"adopt": "n/a"},
        falsifier="Launch proceeds without mitigations.",
        forecast=None),
    dict(
        k="28", d=52.0, type="research", row="m10", status="published", ents=["lab:google_deepmind"], novelty=0.5,
        corr=1,
        claim="A Google DeepMind paper shows offloading 1-bit-quantised KV cache to NAND keeps 98% of accuracy at "
              "1M-token context while cutting HBM use 5x.",
        src=[("paper", "https://arxiv.example/abs/2609.11873",
              "Tiered KV Offload for Million-Token Inference",
              "We study KV-cache placement across HBM, DRAM and flash.",
              "retains 98% of full-precision accuracy at 1M tokens while reducing HBM usage by 5x",
              "NAND bandwidth is the limiting factor.")],
        exp=[("lab:google_deepmind", "GOOGL", "up")],
        th=[("T6", "pillar:T6:p1", "supports", "NAND becomes part of the serving memory hierarchy")],
        inv={"what_it_means": "Supports the NAND leg of T6 (SNDK, SIMO); HBM-per-token falls but total "
                              "memory rises."},
        ai={"adopt": "watch", "how_to_try": "https://github.example/google-deepmind/tiered-kv"},
        falsifier="No production serving stack adopts flash-tier KV in 2027.",
        forecast=None),
    dict(
        k="29", d=58.0, type="strategy", row="m10", status="published", ents=["lab:mistral"], novelty=0.5, corr=2,
        claim="The EU cut first-round AI gigafactory funding to €8bn from the €20bn announced, delaying two of "
              "five planned sites.",
        src=[("news", "https://news.example/eu-gigafactory-cut",
              "EU scales back AI gigafactory first round",
              "Member states disagreed on co-financing.",
              "first-round funding of €8 billion, down from the €20 billion announced in February",
              "two sites will move to a second round.")],
        exp=[("lab:mistral", "SAP", "down"), ("lab:mistral", "ASML", "down")],
        th=[("T9", "pillar:T9:p1", "weakens", "Sovereign programme cut on price/budget")],
        inv={"what_it_means": "Counter-evidence to T9: sovereign demand is budget-constrained after all."},
        ai={"adopt": "n/a"},
        falsifier="Second-round funding restores the €20bn total.",
        forecast=None),
    dict(
        k="30", d=64.0, type="open_model", row="m7", status="published", ents=["lab:zhipu"], novelty=0.6, corr=2,
        claim="Zhipu released GLM-5 open weights that match Claude-class models on agentic coding at $0.60 per "
              "million output tokens.",
        src=[("model", "https://hf.example/zai-org/GLM-5",
              "zai-org/GLM-5 model card",
              "GLM-5 targets agentic coding.",
              "comparable to leading closed models on SWE-bench Verified (70.1) at $0.60 per million output tokens",
              "MIT licence.")],
        exp=[("lab:deepseek", "NVDA", "down")],
        th=[("T10", "pillar:T10:p1", "supports", "Open model at near-frontier coding rank")],
        inv={"what_it_means": "Third Chinese near-frontier open model in a quarter."},
        ai={"adopt": "adopt", "licence": "MIT", "cost": "$0.60 out per Mtok",
            "benchmarks": {"SWE-bench Verified": 70.1}, "how_to_try": "pip install zai-sdk"},
        falsifier="Independent re-runs below 65.",
        forecast=None),
    dict(
        k="31", d=71.0, type="financing", row="m5", status="suppressed", ents=["lab:reflection_ai"], novelty=0.6,
        corr=1, story="31",
        claim="Reflection AI is raising $4bn at a $40bn valuation.",
        src=[("news", "https://news.example/reflection-4bn",
              "Reflection AI in talks for $4bn",
              "The round would be led by a sovereign fund.",
              "in talks to raise $4 billion at a $40 billion valuation",
              "a person familiar said.")],
        exp=[("lab:openai", "NVDA", "up")],
        th=[("T3", "pillar:T3:p2", "supports", "Labs raise at target")],
        inv={"what_it_means": "New open-weight US lab funded at scale."}, ai={"adopt": "n/a"},
        falsifier="Company denies the round.", forecast=None),
    dict(
        k="31r", d=68.0, type="financing", row="m99", status="published", ents=["lab:reflection_ai"],
        novelty=0.3, corr=2, story="31", revision=2, change_kind="retraction",
        claim="Retracted: Reflection AI denied it is raising $4bn at a $40bn valuation; no round has been confirmed.",
        src=[("post", "https://reflection.example/news/statement",
              "Statement on press reports",
              "We have seen recent press reports.",
              "Reflection AI is not currently raising at the reported terms",
              "We will share news when we have it.")],
        exp=[],
        th=[],
        inv={"what_it_means": "Earlier single-source report withdrawn; no thesis impact."}, ai={"adopt": "n/a"},
        falsifier=None, forecast=None),
    dict(
        k="32", d=78.0, type="compute_deal", row="m4", status="published", ents=["lab:xai"], novelty=0.55, corr=2,
        claim="xAI's Colossus 2 reached about 550,000 GB200/GB300 GPUs, powered partly by on-site gas turbines "
              "while grid connection is pending.",
        src=[("news", "https://news.example/colossus2-550k",
              "Inside Colossus 2",
              "The Memphis site expanded quickly.",
              "about 550,000 GB200 and GB300 GPUs, with on-site turbines bridging until the grid connection",
              "people familiar said.")],
        exp=[("lab:xai", "NVDA", "up"), ("lab:xai", "DELL", "up"), ("lab:xai", "SMCI", "up")],
        th=[("T1", "pillar:T1:p1", "supports", "Capacity build continues"),
            ("T4", "pillar:T4:p1", "supports", "Grid is the bottleneck; on-site power as a bridge")],
        inv={"what_it_means": "GB300 ramp confirmed at scale; DELL/SMCI rack revenue."},
        ai={"adopt": "n/a"},
        falsifier="Turbine permits revoked.",
        forecast={"ticker": "NVDA", "direction": "up", "horizon_days": 20, "p": 0.58,
                  "basis": "large cluster disclosures, n=8"}),
    dict(
        k="33", d=85.0, type="hiring_shift", row="m10", status="published", ents=["lab:amazon_agi"], novelty=0.4,
        corr=1,
        claim="Amazon posted 140 Trainium compiler and kernel roles in a month, the most since Trainium2 launch.",
        src=[("article", "https://careers.example/amazon/trainium-snapshot",
              "Amazon jobs: Annapurna / Trainium (snapshot)",
              "Snapshot of public listings.",
              "140 new roles for Trainium compiler, Neuron SDK and kernel engineering in the last 30 days",
              "Most are in Austin and Cupertino.")],
        exp=[("lab:amazon_agi", "AMZN", "up"), ("lab:amazon_agi", "MRVL", "up")],
        th=[("T1", "pillar:T1:p1", "supports", "Custom silicon build-out for capacity")],
        inv={"what_it_means": "Trainium3 software push; supportive for AMZN's Anthropic capacity."},
        ai={"adopt": "n/a"},
        falsifier="Listings fall back within two months.",
        forecast=None),
    dict(
        k="34", d=0.6, type="release", row="m11", status="draft", ents=["lab:mistral"], novelty=0.3, corr=1,
        claim="Mistral appears to be testing a new 'Magistral Large 2' model in Le Chat (unconfirmed).",
        src=[("tweet", "https://x.example/leaker/status/2",
              "Spotted in Le Chat",
              "Model picker shows a new entry.",
              "Magistral Large 2 (preview) showing in the model picker for some accounts",
              "Not announced.")],
        exp=[], th=[], inv={"what_it_means": "Unconfirmed; held as draft."}, ai={"adopt": "watch"},
        falsifier=None, forecast=None),
]

# ---------------------------------------------------------------------------------------------------------------


def _id(k: str) -> str:
    return f"smp_ins_{k}"


def _sto(k: str) -> str:
    return f"smp_sto_{k}"


def _route(tier: str, typ: str, exposure: str) -> dict:
    def inv():
        if tier == "critical":
            return {"rule": "r1", "decision": "alert"}
        if tier == "high" and exposure in ("holding", "theme"):
            return {"rule": "r2", "decision": "alert"}
        if typ in ("talent_move", "compute_deal", "financing", "safety_event") and tier in ("high", "medium"):
            return {"rule": "r3", "decision": "alert"}
        if tier in ("high", "medium"):
            return {"rule": "r4", "decision": "digest"}
        return {"rule": "r99", "decision": "suppress"}

    def ai():
        if tier in ("critical", "high") and typ in ("open_model", "pricing", "capability", "release"):
            return {"rule": "r5", "decision": "alert"}
        if typ in AI_TYPES:
            return {"rule": "r6", "decision": "digest"}
        return {"rule": "r99", "decision": "suppress"}

    return {"investment": {**inv(), "clamps": []}, "ai_team": {**ai(), "clamps": []}}


def clear(db) -> None:
    like = "smp%"
    db.execute(delete(Feedback).where(Feedback.id.like(like)))
    db.execute(delete(Correction).where(Correction.id.like(like)))
    db.execute(delete(Debate).where(Debate.id.like(like)))
    db.execute(delete(DecisionLog).where(DecisionLog.insight_id.like(like)))
    db.execute(delete(InsightLedger).where(InsightLedger.insight_id.like(like)))
    db.execute(delete(FollowUp).where(FollowUp.id.like(like)))
    db.execute(delete(Alert).where(Alert.id.like(like)))
    db.execute(delete(WhyFlagged).where(WhyFlagged.insight_id.like(like)))
    db.execute(delete(Product).where(Product.id.like(like)))
    db.execute(delete(Insight).where(Insight.id.like(like)))
    db.execute(delete(Extraction).where(Extraction.id.like(like)))
    db.execute(delete(Evidence).where(Evidence.id.like("ev-smp%")))
    db.execute(delete(StoryTimeline).where(StoryTimeline.story_id.like(like)))
    db.execute(delete(StoryItem).where(StoryItem.story_id.like(like)))
    db.execute(delete(Story).where(Story.id.like(like)))
    db.execute(delete(SourceItem).where(SourceItem.item_id.like(like)))
    db.execute(delete(Watchlist).where(Watchlist.id.like(like)))
    db.flush()


def _contract_specs() -> list[dict]:
    """Give every ledger observation a real, explicitly fictional source and insight."""
    from data.sample.signals import CONTRACTS

    specs = []
    for n, (lab, cp, days, status, fields, changes, basis) in enumerate(
        sorted(CONTRACTS, key=lambda c: -c[2]), 1
    ):
        key = f"cc_{n:03d}"
        claim = f"[Sample] {lab} / {cp} compute contract: {status}."
        detail = f"Fictional demonstration observation. Fields: {fields}. Changes: {changes}. Basis: {basis}."
        specs.append(dict(
            k=key, d=days + 1, type="compute_deal", row="m10", status="published",
            ents=[lab], novelty=0.5, corr=1, claim=claim,
            src=[("article", f"https://sample.invalid/contracts/{key}", claim,
                  "Sample data; this is not a real source.", detail, "For demonstration only.")],
            exp=[(lab, cp, "up")], th=[],
            inv={"what_it_means": "Sample contract history for exploring capacity, value and delivery changes."},
            ai={"adopt": "n/a"}, forecast=None,
        ))
    return specs


def seed(db, now: datetime) -> dict:
    from services.kg.queries import exposure_paths

    counts: dict[str, int] = {}

    def bump(name: str, n: int = 1) -> None:
        counts[name] = counts.get(name, 0) + n

    def ago(days: float) -> datetime:
        return now - timedelta(days=days)

    conns = {c.connection_id for c in db.execute(select(Connection)).scalars()}
    kg_paths: dict[str, list[dict]] = {}

    def paths_for(exp: list[tuple[str, str, str]], at: datetime) -> list[dict]:
        out = []
        for ent, ticker, impact in exp:
            if ent not in kg_paths:
                kg_paths[ent] = exposure_paths(db, ent)
            p = next((x for x in kg_paths[ent] if x["ticker"] == ticker), None)
            if p is None:
                continue
            out.append({**p, "relation": p["direction"], "direction": impact,
                        "path": f"{ent} -[{p['direction']}]-> {ticker}"})
        return out

    ins_rows: dict[str, Insight] = {}
    ev_by_ins: dict[str, list[str]] = {}
    stories_made: set[str] = set()

    for n, s in enumerate([*INSIGHTS, *_contract_specs()]):
        iid = _id(s["k"])
        sk = s.get("story", s["k"])
        sid = _sto(sk)
        at = ago(s["d"])
        # ---- source items + evidence ------------------------------------------------------------------
        evs: list[str] = []
        items: list[str] = []
        for j, (kind, url, title, before, quote, after) in enumerate(s["src"]):
            item_id = f"smp_item_{s['k']}_{j + 1}"
            conn, ctype = CONN.get(kind, CONN["article"])
            if conn not in conns:
                conn = next(iter(conns))
            body = f"{before} {quote} {after}"
            pub = at - timedelta(hours=2 + 3 * j)
            db.add(SourceItem(item_id=item_id, connection_id=conn, connector_type=ctype, stream="sample",
                              external_id=item_id, kind=kind if kind != "news" else "news", url=url,
                              canonical_url=url, title=title, text=body, authors=[], published_at=pub,
                              fetched_at=pub + timedelta(minutes=20), first_seen_at=pub + timedelta(minutes=20),
                              available_at=pub + timedelta(minutes=20), entities=s["ents"],
                              content_hash=sha256(body), meta=dict(SAMPLE)))
            items.append(item_id)
            bump("items")
            ev_id = f"ev-smp{s['k']}-{j + 1}"
            start = len(before) + 1
            db.add(Evidence(id=ev_id, kind="quote", value=quote, source_item_id=item_id, span_start=start,
                            span_end=start + len(quote), url=url, published_at=pub,
                            available_at=pub + timedelta(minutes=20), producer="step:extract", inputs=[],
                            run_id=RUNS[n % len(RUNS)], meta=dict(SAMPLE)))
            evs.append(ev_id)
            bump("evidence")
        db.flush()
        ev_by_ins[iid] = evs
        # ---- story -------------------------------------------------------------------------------------
        if sid not in stories_made:
            stories_made.add(sid)
            first = at - timedelta(hours=2 + 3 * (len(s["src"]) - 1))
            db.add(Story(id=sid, pack="frontier", title=s["src"][0][2], canonical_url=s["src"][0][1],
                         url_hash=sha256(s["src"][0][1])[:16], entities=s["ents"], first_seen_at=first,
                         last_seen_at=at, available_at=first + timedelta(minutes=20),
                         source_count=len(s["src"]), independent_sources=s["corr"],
                         triage={"id": sid, "label": "material", "reason": "sample", "p_material": 0.7 + 0.02 * (n % 10),
                                 "model": "triage-small", "prompt_ref": "triage@v3"},
                         status="insight" if s["status"] != "draft" else "open", centroid=None))
            bump("stories")
            # timeline: one marker per sample run the story was seen in
            nmark = 1 + (n % 3) + (1 if s.get("rising") else 0)
            for r in range(nmark):
                marker = "new" if r == 0 else ("rising" if s.get("rising") or r == 1 else "steady")
                if r == nmark - 1 and s["d"] > 20 and nmark > 1:
                    marker = "fading"
                db.add(StoryTimeline(story_id=sid, run_id=RUNS[(n + r) % len(RUNS)], rank=max(1, 12 - n // 3 - r),
                                     source_count=min(len(s["src"]), r + 1) + r, marker=marker,
                                     at=first + timedelta(hours=6 * r)))
                bump("story_timeline")
        else:
            db.execute(text("update stories set last_seen_at = greatest(last_seen_at, :at), "
                            "source_count = source_count + :n where id = :id"),
                       {"at": at, "n": len(s["src"]), "id": sid})
        for j, item_id in enumerate(items):
            db.add(StoryItem(story_id=sid, item_id=item_id, similarity=1.0 if j == 0 else 0.86 - 0.04 * j,
                             joined_by="url" if j == 0 else "embedding", added_at=at))
            bump("story_items")
        # ---- extraction --------------------------------------------------------------------------------
        db.add(Extraction(id=f"smp_ext_{s['k']}", story_id=sid, item_ids=items, reader="reader-v3",
                          insight_type=s["type"], prompt_ref=f"extract.{s['type']}@v4",
                          output={"claim": s["claim"], "facts": [x[4] for x in s["src"]], **SAMPLE},
                          status="ok", run_id=RUNS[n % len(RUNS)], created_at=at - timedelta(minutes=10)))
        bump("extractions")
        # ---- insight -----------------------------------------------------------------------------------
        tier, rationale = MATERIALITY[s["row"]]
        exp = paths_for(s["exp"], at)
        held = any(p.get("held") for p in exp)
        exposure = "holding" if held else ("theme" if exp else "none")
        src_kinds = {x[0] for x in s["src"]}
        source_tier = "filing" if "filing" in src_kinds else (
            "official" if src_kinds & {"article", "model", "post"} else ("social" if src_kinds == {"tweet"} else "press"))
        lab_tier = 1 if any(e in ("lab:openai", "lab:anthropic", "lab:google_deepmind", "lab:xai", "lab:meta_ai")
                            for e in s["ents"]) else 2
        contested = s["k"] in ("02", "24", "10")
        feats = {"type": s["type"], "novelty": s["novelty"], "exposure": exposure, "lab_tier": lab_tier,
                 "abstained": False, "contested": contested, "duplicate": False, "in_window": True,
                 "person_tier": s.get("person_tier"), "source_tier": source_tier, "corroboration": s["corr"],
                 "verified_citations": len(evs), "lead_days": round(0.3 + (n % 5) * 0.4, 1), **SAMPLE}
        cites = [{"text": s["claim"], "ev": evs[:2], "quote": s["src"][0][4], "status": "ok", "reason": None}]
        for j, ev in enumerate(evs[2:], start=2):
            cites.append({"text": s["src"][j][2], "ev": [ev], "quote": s["src"][j][4], "status": "ok", "reason": None})
        if s.get("struck"):
            cites.append({"text": s["struck"][0], "ev": [], "status": "struck", "reason": s["struck"][1]})
        th = [{"thesis": f"thesis:{t}", "pillar": p, "impact": imp, "why": why, "ev": evs[:1]}
              for t, p, imp, why in s["th"]]
        field_status = {"claim": "publishable", "citations": "publishable", "falsifier": "publishable",
                        "audience_takes": "publishable", "thesis_impacts": "publishable", "exposure_paths": "publishable"}
        if s.get("forecast"):
            field_status["forecast"] = "publishable"
        field_status.update(s.get("caveat") or {})
        status = s["status"]
        published = status in ("published", "caveated", "verified")
        i = Insight(
            id=iid, story_id=sid, pack="frontier", type=s["type"], type_version=1, claim=s["claim"],
            entities=s["ents"], citations=cites, evidence_ids=evs, exposure_paths=exp, thesis_impacts=th,
            forecast=s.get("forecast"), falsifier=s.get("falsifier"), swing_factor=s.get("swing"),
            audience_takes={"investment": s["inv"], "ai_team": s["ai"]},
            technical_detail=("Sample technical note: " + s["src"][0][4]) if s["type"] in AI_TYPES else None,
            novelty_note="First report of this figure in tracked sources." if s["novelty"] >= 0.6 else
            "Incremental to earlier coverage.",
            confidence=round(0.55 + 0.1 * min(s["corr"], 3), 2),
            data_limitations=(["Single source; not yet corroborated"] if s["corr"] == 1 else []) +
                             (["Figure is an analyst estimate, not disclosed"] if s["k"] == "04" else []),
            coverage_gaps=(["No transcript for the analyst call (source unavailable)"] if s["k"] in ("12", "24") else []),
            themes=[s["type"]] + [t for t, *_ in s["th"]][:2], features=feats, tier=tier,
            tier_rationale=rationale, score_version=SCORE_VERSION,
            order_key=[s["corr"], s["novelty"]], status=status, field_status=field_status,
            debate_ref=None, revision=s.get("revision", 1),
            supersedes_id=_id(s["story"]) if s.get("revision", 1) > 1 else None,
            change_kind=s.get("change_kind", "new"), available_at=at,
            published_at=at + timedelta(minutes=25) if published else None, run_id=RUNS[n % len(RUNS)],
            created_at=at + timedelta(minutes=5))
        db.add(i)
        ins_rows[s["k"]] = i
        bump("insights")
        db.add(WhyFlagged(
            insight_id=iid, features=feats,
            gates={"rows": ["g9"], "engine": "zen", "g1": {"passed": True, "reason": "verified citations"},
                   "g3": {"passed": True, "reason": "not a near-duplicate"}},
            materiality={"row": s["row"], "engine": "zen", "rationale": rationale,
                         "inputs": {k: feats[k] for k in ("type", "novelty", "exposure", "lab_tier", "person_tier",
                                                          "source_tier", "corroboration")}},
            routing=_route(tier, s["type"], exposure), exposure_path=exp[0] if exp else None,
            score_version=SCORE_VERSION, created_at=at + timedelta(minutes=5)))
        bump("why_flagged")
    db.flush()

    # ---- insight ledger (hash-chained, appended after whatever exists) --------------------------------------
    from services.verify.ledger import insight_payload

    last = db.execute(select(InsightLedger).order_by(InsightLedger.seq.desc()).limit(1)).scalar_one_or_none()
    prev, seq = (last.row_hash, last.seq) if last else ("", 0)
    events = []
    for i in ins_rows.values():
        events.append((i.created_at, i, "created" if i.revision == 1 else
                       ("corrected" if i.change_kind == "correction" else
                        "retracted" if i.change_kind == "retraction" else "revised")))
        if i.published_at:
            events.append((i.published_at, i, "published"))
        if i.status == "suppressed":
            events.append((i.created_at + timedelta(days=1), i, "suppressed"))
    for at, i, ev in sorted(events, key=lambda e: e[0]):
        seq += 1
        ph = sha256(insight_payload(i))
        rh = sha256(prev + "|" + canonical_json({"seq": seq, "insight": i.id, "rev": i.revision, "event": ev,
                                                 "payload": ph, "at": at.isoformat()}))
        db.add(InsightLedger(seq=seq, insight_id=i.id, revision=i.revision, event=ev, payload_hash=ph,
                             prompt_keys=[f"extract.{i.type}@v4", "verify@v2"], prev_hash=prev, row_hash=rh, at=at))
        prev = rh
        bump("insight_ledger")
    db.flush()
    db.execute(text("select setval('insight_ledger_seq_seq', greatest((select max(seq) from insight_ledger), 1))"))

    # ---- decision log: frozen forecasts, settled where the horizon has passed ------------------------------
    last = db.execute(select(DecisionLog).order_by(DecisionLog.seq.desc()).limit(1)).scalar_one_or_none()
    prev, seq = (last.row_hash, last.seq) if last else ("", 0)
    outcomes = {"18c": (True, 0.031), "19": (False, -0.022), "23": (True, -0.071), "24": (False, 0.044),
                "26": (True, 0.052), "32": (True, 0.083)}
    dl_rows = []
    for k, i in sorted(ins_rows.items(), key=lambda kv: kv[1].available_at):
        f = i.forecast
        if not f or i.status not in ("published", "caveated"):
            continue
        sources = [("single", f["direction"], f["p"])]
        if k in ("02", "24"):
            sources += [("bull", "up", round(f["p"] + 0.1, 2)), ("bear", "down", round(1 - f["p"] + 0.05, 2)),
                        ("judge", f["direction"], f["p"])]
        for src, direction, p in sources:
            seq += 1
            t0 = i.available_at.replace(hour=14, minute=30, second=0, microsecond=0) + timedelta(days=1)
            fields = {"seq": seq, "insight": i.id, "source": src, "ticker": f["ticker"], "direction": direction,
                      "p": p, "h": f["horizon_days"], "t0": t0.isoformat()}
            rh = sha256(prev + "|" + canonical_json(fields))
            settled = t0 + timedelta(days=f["horizon_days"] * 1.4)
            out = None
            settled_at = None
            lesson = None
            if k in outcomes and settled < now and src in ("single", "judge"):
                hit, ar = outcomes[k]
                settled_at = settled
                out = {"S_h": round(ar + 0.004, 4), "AR_h": ar, "sigma20": 0.027,
                       "bucket": "hit" if hit else "miss", "hit": hit}
                lesson = None if hit else ("Market priced the event before our available_at; lead time was "
                                           "negative (sample).")
            dl = DecisionLog(seq=seq, id=f"smp_dl_{seq}", insight_id=i.id, source=src,
                             agent="forecaster" if src == "single" else f"debate.{src}",
                             prompt_ref=f"forecast.{i.type}@v2", insight_type=i.type, ticker=f["ticker"],
                             direction=direction, p=p, horizon_days=f["horizon_days"], t0=t0,
                             frozen_at=i.published_at or i.available_at, prev_hash=prev, row_hash=rh,
                             settled_at=settled_at, outcome=out, lesson=lesson)
            db.add(dl)
            dl_rows.append(dl)
            prev = rh
            bump("decision_log")
    db.flush()
    db.execute(text("select setval('decision_log_seq_seq', greatest((select max(seq) from decision_log), 1))"))

    # ---- debates -----------------------------------------------------------------------------------------
    E = ev_by_ins
    debates = [
        dict(id="smp_deb_01", k="02", trigger="tier=critical & contested", shadow=False, cost=0.84,
             bull={"args": [
                 {"text": f"Fifteen-year term with prepayments makes this a financed backlog, not a letter of "
                          f"intent [{E[_id('02')][2]}].", "weight": 0.8},
                 {"text": f"OpenAI keeps signing GW-scale capacity while still rationing access [{E[_id('02')][0]}].",
                  "weight": 0.6},
                 {"text": "Oracle capex is now matched to named demand, which lowers execution risk.", "weight": 0.5}],
                 "rebuttal": "Concentration is a pricing problem, not a demand problem; the prepay covers early phases."},
             bear={"args": [
                 {"text": f"About 60% of Oracle's AI backlog now sits with one customer [{E[_id('02')][1]}].",
                  "weight": 0.8},
                 {"text": "Later phases have no disclosed prepayment; OpenAI must keep raising to pay.", "weight": 0.7},
                 {"text": "Power for Milam County is not yet contracted.", "weight": 0.4}],
                 "rebuttal": "The bull's prepayment point covers phase 1 only."},
             judge={"lean": "bull", "p": 0.62, "width": 0.18, "contested": True, "model": "judge-large",
                    "rounds": 2,
                    "cruxes": ["Does the prepayment extend beyond phase 1 of the Texas sites?",
                               "Can OpenAI raise another $40bn+ in 2027 to fund later phases?"],
                    "falsifiers": {"bull": "Oracle discloses phase delays or renegotiated prepayment in its 10-Q.",
                                   "bear": "OpenAI closes a primary round above $500bn before Q2 2027."}},
             struck=[{"text": "Oracle will double its dividend on the back of this deal.", "reason": "uncited",
                      "side": "bull"},
                     {"text": "OpenAI has missed payments to CoreWeave.", "reason": "contradicted by evidence",
                      "side": "bear"}],
             risk_veto={"requested": "none", "applied": "none"}),
        dict(id="smp_deb_02", k="24", trigger="thesis weakened (T1 p2)", shadow=False, cost=0.71,
             bull={"args": [
                 {"text": f"Gross margin expanded to 61% while growth slowed: pricing power intact "
                          f"[{E[_id('24')][0]}].", "weight": 0.7},
                 {"text": "Q3 included a capacity-constrained month; deceleration is supply, not demand.",
                  "weight": 0.5}]},
             bear={"args": [
                 {"text": f"Growth roughly halved quarter on quarter, from 34% to 18% [{E[_id('24')][0]}].",
                  "weight": 0.9},
                 {"text": f"Analysts call the slowdown sharp [{E[_id('24')][1]}]; IPO pricing will reflect it.",
                  "weight": 0.5}],
                 "rebuttal": "The capacity-constraint story is not in the filing."},
             judge={"lean": "bear", "p": 0.56, "width": 0.22, "contested": True, "model": "judge-large",
                    "rounds": 2,
                    "cruxes": ["Is Anthropic's Q3 slowdown capacity-constrained or demand-led?",
                               "Does Q4 revenue growth stay above 15% QoQ?"],
                    "falsifiers": {"bull": "Q4 growth falls below 10% QoQ.",
                                   "bear": "Q4 growth re-accelerates above 25% QoQ."}},
             struck=[{"text": "Anthropic lost its largest customer in Q3.", "reason": "uncited", "side": "bear"}],
             risk_veto={"requested": "reduce", "applied": "none"}),
        dict(id="smp_deb_03", k="10", trigger="thesis weakened (T6 p1)", shadow=False, cost=0.52,
             bull={"args": [
                 {"text": "KV savings get spent on longer contexts; total memory per node still rises (Jevons).",
                  "weight": 0.7},
                 {"text": f"Method needs custom kernels; adoption outside DeepSeek will be slow [{E[_id('10')][0]}].",
                  "weight": 0.5}]},
             bear={"args": [
                 {"text": f"A 60% KV reduction at 128k directly lowers HBM needed per request [{E[_id('10')][0]}].",
                  "weight": 0.8}]},
             judge={"lean": "bull", "p": 0.58, "width": 0.2, "contested": True, "model": "judge-large", "rounds": 1,
                    "cruxes": ["Do frontier labs adopt sparse KV methods in production within two quarters?"],
                    "falsifiers": {"bull": "A US frontier lab ships NSA-style attention in a flagship model.",
                                   "bear": "HBM per accelerator keeps rising in 2027 roadmaps."}},
             struck=[], risk_veto=None),
        dict(id="smp_deb_04", k="06", trigger="single-source financing (shadow)", shadow=True, cost=0.38,
             bull={"args": [{"text": f"Sovereign funds are marketing the round [{E[_id('06')][0]}].", "weight": 0.5}]},
             bear={"args": [{"text": "Single source; xAI did not comment.", "weight": 0.7}]},
             judge={"lean": "neutral", "p": 0.5, "width": 0.3, "contested": False, "model": "judge-large",
                    "rounds": 1, "cruxes": ["Does a second outlet confirm the $230bn valuation?"],
                    "falsifiers": {"bull": "Round reported closed below $10bn.", "bear": "Second source confirms terms."}},
             struck=[], risk_veto=None),
    ]
    for d in debates:
        i = ins_rows[d["k"]]
        db.add(Debate(id=d["id"], insight_id=i.id, trigger=d["trigger"], pack=E[i.id], bull=d["bull"],
                      bear=d["bear"], rebuttals={"bull": d["bull"].get("rebuttal"), "bear": d["bear"].get("rebuttal")},
                      struck=d["struck"], judge=d["judge"], risk_veto=d["risk_veto"], shadow=d["shadow"],
                      cost_usd=d["cost"], created_at=i.available_at + timedelta(minutes=40)))
        i.debate_ref = d["id"]
        bump("debates")

    # ---- follow-ups / watch conditions ---------------------------------------------------------------------
    fus = [
        # cruxes from the debates (texts match the judge cruxes, so the DebatePanel shows them as watched)
        ("01", "02", "crux", "Does the prepayment extend beyond phase 1 of the Texas sites?",
         {"entities": ["lab:openai"], "keywords": ["prepay", "phase", "oracle"]}, 30, "open", None),
        ("02", "24", "crux", "Is Anthropic's Q3 slowdown capacity-constrained or demand-led?",
         {"entities": ["lab:anthropic"], "types": ["financing"], "keywords": ["growth", "capacity"]}, 45, "open", None),
        ("03", "10", "crux", "Do frontier labs adopt sparse KV methods in production within two quarters?",
         {"keywords": ["sparse attention", "kv-cache", "kv cache"], "mode": "fuzzy"}, 120, "open", None),
        # catalysts (due within a week, for Today's rail)
        ("04", "02", "catalyst", "Oracle FQ2 earnings: RPO and OpenAI concentration disclosure",
         {"entities": ["lab:openai"], "keywords": ["oracle", "rpo"]}, 4, "open", None),
        ("05", "12", "catalyst", "IREN Sweetwater phase 1 energisation milestone",
         {"entities": ["lab:anthropic"], "types": ["compute_deal"], "keywords": ["sweetwater"]}, 2, "open", None),
        ("06", "03", "catalyst", "Qwen3.5 appears on LMArena / independent SWE-bench re-run",
         {"entities": ["lab:qwen"], "keywords": ["qwen3.5", "swe-bench"], "mode": "fuzzy"}, 6, "open", None),
        ("07", "24", "catalyst", "Anthropic IPO roadshow launch",
         {"entities": ["lab:anthropic"], "types": ["financing"]}, 6, "open", None),
        # falsifiers and user rules
        ("08", "01", "falsifier", "OpenAI token share on OpenRouter does not rise within 30 days of the price cut",
         {"entities": ["lab:openai"], "feature": "openrouter_share", "op": "<=", "value": 0.31}, 30, "open", None),
        ("09", "09", "falsifier", "Independent measurement finds Anthropic agent horizon under 4 hours",
         {"entities": ["lab:anthropic"], "types": ["capability", "research"]}, 60, "open", None),
        ("10", None, "watch", "Any lab signs a compute deal above 1 GW",
         {"types": ["compute_deal"], "keywords": ["GW", "gigawatt"], "mode": "rule"}, None, "confirmed", "02"),
        ("11", None, "watch", "Chinese open-weight model within 3 points of frontier on SWE-bench",
         {"types": ["open_model"], "keywords": ["swe-bench", "open"], "mode": "fuzzy"}, None, "confirmed", "03"),
        ("12", "31", "falsifier", "Reflection AI confirms a $4bn round",
         {"entities": ["lab:reflection_ai"], "types": ["financing"]}, 30, "refuted", "31r"),
        ("13", "29", "question", "Will the EU second round restore gigafactory funding to €20bn by year-end?",
         {"entities": ["lab:mistral"], "keywords": ["gigafactory", "second round"], "mode": "fuzzy"}, 46, "open", None),
        ("14", "21", "watch", "Microsoft resumes the paused Wisconsin phases",
         {"entities": ["lab:microsoft_ai"], "keywords": ["wisconsin", "resume"]}, -3, "expired", None),
        ("15", "06", "watch", "Second outlet confirms xAI $230bn round terms",
         {"entities": ["lab:xai"], "types": ["financing"]}, 14, "open", None),
        ("16", "18", "falsifier", "CoreWeave 10-Q shows a smaller OpenAI backlog increase than $11.9bn",
         {"entities": ["lab:openai"], "keywords": ["coreweave", "backlog"]}, 10, "confirmed", "18c"),
        ("17", "23", "watch", "NAVN net revenue retention falls below 110%",
         {"keywords": ["navan", "retention"], "feature": "nrr", "op": "<", "value": 1.10, "mode": "rule"},
         75, "open", None),
    ]
    for k, ins_k, kind, txt, rule, due, status, matched in fus:
        src = ins_rows.get(ins_k) if ins_k else None
        created = (src.available_at + timedelta(hours=1)) if src else ago(20)
        closed = None
        if status != "open":
            closed = (ins_rows[matched].available_at + timedelta(minutes=30)) if matched else ago(3)
        db.add(FollowUp(id=f"smp_fu_{k}", insight_id=src.id if src else None, kind=kind, text=txt,
                        entities=rule.get("entities") or [], rule=rule,
                        owner="demo-user" if kind in ("watch", "question") else None,
                        due_at=(now + timedelta(days=due)) if due is not None else None, status=status,
                        matched_insight_id=ins_rows[matched].id if matched else None, created_at=created,
                        closed_at=closed))
        bump("follow_ups")

    # ---- alerts (what reached people; feed funnel "alerted") ----------------------------------------------
    na = 0
    for i in ins_rows.values():
        if i.status not in ("published", "caveated") or i.tier not in ("critical", "high"):
            continue
        routes = _route(i.tier, i.type, i.features.get("exposure"))
        for aud, r in routes.items():
            if r["decision"] != "alert":
                continue
            na += 1
            take = i.audience_takes.get(aud) or {}
            db.add(Alert(id=f"smp_alt_{na:02d}", insight_id=i.id, story_id=i.story_id, audience=aud, rule=r["rule"],
                         title=i.claim[:90], body=f"{i.claim}\n\n{take.get('what_it_means') or ''}".strip(),
                         action={"suggested_step": take.get("suggested_step"), "adopt": take.get("adopt")},
                         writer="code", status="sent" if na % 7 else "held", as_of=i.available_at,
                         delivery={"inbox": "delivered", "slack": "delivered" if aud == "investment" else None},
                         created_at=i.available_at + timedelta(minutes=30),
                         sent_at=i.available_at + timedelta(minutes=31)))
            bump("alerts")

    # ---- corrections ---------------------------------------------------------------------------------------
    db.add(Correction(id="smp_cor_01", insight_id=_id("18c"), superseded_id=_id("18"), kind="correction",
                      note="Expansion was $6.5bn, not $11.9bn: the earlier report quoted the original March contract "
                           "value. Forecast re-frozen on the corrected figure.",
                      cited_by=[{"product_id": "smp_prd_dig_inv_2", "kind": "digest", "key": "weekly",
                                 "period": (now - timedelta(days=8)).strftime("%G-W%V")}],
                      detail={"reason": "wrong figure", "trigger": "8-K filed", "material": ["claim", "forecast"]},
                      created_at=ins_rows["18c"].available_at))
    db.add(Correction(id="smp_cor_02", insight_id=_id("31r"), superseded_id=_id("31"), kind="retraction",
                      note="Single-source financing report withdrawn after the company denied it. Matched follow-up "
                           "marked refuted.",
                      cited_by=[], detail={"reason": "denied by company", "trigger": "company statement",
                                           "material": ["claim"]},
                      created_at=ins_rows["31r"].available_at))
    db.add(Correction(id="smp_cor_03", insight_id=_id("12u"), superseded_id=_id("12"), kind="update",
                      note="Energisation pulled forward to April 2027; contracted capacity unchanged.",
                      cited_by=[{"product_id": "smp_prd_note_inv_1", "kind": "note", "key": "morning"}],
                      detail={"reason": "new information", "trigger": "company update", "material": ["claim"]},
                      created_at=ins_rows["12u"].available_at))
    bump("corrections", 3)

    # ---- feedback ------------------------------------------------------------------------------------------
    fb = [("01", "02", "demo-user", "investment", 1, None, "acted"), ("02", "03", "demo-user", "ai_team", 1, None,
                                                                           "useful"),
          ("03", "16", "demo-user", "investment", -1, "not_material", "wrong"),
          ("04", "12", "admin", "investment", 1, None, "acted"), ("05", "10", "reviewer", "ai_team", 1, None, "useful"),
          ("06", "13", "demo-user", "investment", -1, "already_known", "muted"),
          ("07", "09", "admin", "investment", 1, None, "useful"), ("08", "26", "demo-user", "ai_team", 1, None,
                                                                   "acted")]
    for k, ik, u, aud, vote, reason, action in fb:
        db.add(Feedback(id=f"smp_fb_{k}", insight_id=_id(ik), user_id=u, audience=aud, vote=vote, reason=reason,
                        action=action, created_at=ins_rows[ik].available_at + timedelta(hours=3)))
        bump("feedback")

    # ---- watchlist (ranking tie-break for the demo user) ---------------------------------------------------
    if db.execute(select(Watchlist).where(Watchlist.user_id == "demo-user",
                                          Watchlist.name == "sample: core book")).first() is None:
        db.add(Watchlist(id="smp_wl_01", user_id="demo-user", name="sample: core book",
                         entities=["lab:anthropic", "lab:openai", "thesis:T1", "thesis:T6"],
                         tickers=["IREN", "AMZN", "MU", "NVDA"], muted_types=[], created_at=ago(60)))
        bump("watchlists")

    db.flush()
    _products(db, now, ins_rows, ev_by_ins, bump)
    return counts


# ---------------------------------------------------------------------------------------------------------------


def _products(db, now: datetime, ins: dict[str, Insight], evs: dict[str, list[str]], bump) -> None:
    def ev(k: str, j: int = 0) -> str:
        return evs[_id(k)][j]

    def ids(*ks: str) -> list[str]:
        return [_id(k) for k in ks]

    def evl(*ks: str) -> list[str]:
        return [e for k in ks for e in evs[_id(k)]]

    week = lambda d: (now - timedelta(days=d)).strftime("%G-W%V")  # noqa: E731
    day = lambda d: (now - timedelta(days=d)).strftime("%Y-%m-%d")  # noqa: E731
    lint_ok = {"errors": [], "warnings": [], "checked": ["citations", "numbers", "tickers"]}
    verify_ok = {"citations": "ok", "numbers": "ok", "struck": 0}

    P = [
        dict(id="smp_prd_note_inv_1", kind="note", key="morning", audience="investment", period=day(0), d=0.05,
             title="Morning note: OpenAI–Oracle adds 1.4 GW; price cut targets agents",
             top=dict(text="OpenAI–Oracle Stargate expansion: +1.4 GW, ORCL backlog concentration ~60%",
                      tickers=[{"ticker": "ORCL", "direction": "up"}, {"ticker": "NVDA", "direction": "up",
                                                                       "held": True}],
                      lean="bull", insight_id=_id("02")),
             ins=("02", "01", "04", "05", "12u"),
             body=f"""## Top call
**OpenAI and Oracle expand Stargate by 1.4 GW** across two Texas sites [{ev('02', 0)}]. The 8-K adds a
fifteen-year term with prepayments for initial phases [{ev('02', 2)}]. Bear crux: about 60% of Oracle's AI backlog
now sits with one customer [{ev('02', 1)}]. Lean bull (p 0.62, uncalibrated), debate contested.

## Also material
- **OpenAI cuts GPT-5.1 input price 40%** to $0.75/Mtok; cached input $0.06 [{ev('01', 0)}]. Aimed at cache-heavy
  agent loops (T2, T16).
- **Microsoft makes MAI-2 the Copilot default** in the US [{ev('04', 0)}]. The 30% routing share is an analyst
  estimate, *caveated*.
- **Gemini serving leads leave DeepMind for Thinking Machines** [{ev('05', 0)}]. Small for GOOGL.
- **IREN update:** Anthropic Sweetwater phase now energises in April 2027, two months early [{ev('12u', 0)}].

## Book
| Ticker | Signal | Thesis |
|---|---|---|
| NVDA | ▲ capacity (Oracle, xAI) | T1 |
| IREN | ▲ schedule pulled forward | T3, T4 |
| HNGE | ▼ vertical-agent launch | T12 |

## Watching
- Oracle FQ2 earnings (RPO disclosure) in 4 days.
- IREN Sweetwater energisation milestone in 2 days.

*Sample note generated for the demo; figures are illustrative.*[^1]

[^1]: Ranking is by tier then corroboration and novelty; nothing re-sorted by an LLM.
""",
             figures=[{"label": "New capacity", "value": "1.4 GW", "note": "OpenAI–Oracle"},
                      {"label": "GPT-5.1 input", "value": "$0.75/Mtok", "note": "−40%"},
                      {"label": "Material insights", "value": "6", "note": "last 24h"},
                      {"label": "Corrections", "value": "0", "note": "last 24h"}]),
        dict(id="smp_prd_note_ai_1", kind="note", key="morning", audience="ai_team", period=day(0), d=0.06,
             title="AI team note: Qwen3.5 open weights near frontier; GPT-5.1 price cut",
             top=dict(text="Qwen3.5-235B-A22B (Apache-2.0): 71.8 SWE-bench Verified at ~1/8 the price — TRIAL",
                      lean="trial", insight_id=_id("03")),
             ins=("03", "01", "07", "08", "10"),
             body=f"""## Verdicts
| Model / change | Verdict | Why |
|---|---|---|
| Qwen3.5-235B-A22B | **TRIAL** | 71.8 SWE-bench Verified [{ev('03', 0)}], $0.40/$1.60 per Mtok [{ev('03', 1)}] |
| GPT-5.1 price cut | **TRIAL** | cached input $0.06/Mtok [{ev('01', 0)}]; re-price our agent loop |
| Gemini 3 Ultra GA | WATCH | 2M context, cache at 25% of input [{ev('08', 0)}] |
| FP4 pre-training (NVIDIA) | WATCH | matches BF16 within 0.3% [{ev('07', 0)}] |
| Sparse attention v2 (DeepSeek) | WATCH | −60% KV at 128k [{ev('10', 0)}] |

## How to try
```
vllm serve Qwen/Qwen3.5-235B-A22B --tensor-parallel-size 8 --max-model-len 131072
```

An experiment card is open for Qwen3.5 vs our incumbent on the support-agent eval.
""",
             figures=[{"label": "Open-weight releases", "value": "2", "note": "7 days"},
                      {"label": "Best open SWE-bench", "value": "71.8"},
                      {"label": "TRIAL verdicts", "value": "2"}]),
        dict(id="smp_prd_note_inv_2", kind="note", key="morning", audience="investment", period=day(1), d=1.05,
             title="Morning note: Anthropic task horizons hit 7.5h; HNGE moat threat",
             top=dict(text="Anthropic claims agent launched; HNGE moat threat (T12)",
                      tickers=[{"ticker": "HNGE", "direction": "down", "held": True}], lean="bear",
                      insight_id=_id("09")),
             ins=("09", "11", "06", "10"),
             body=f"""## Top call
Anthropic agents now complete 50% of ~7.5-hour software tasks [{ev('09', 0)}] and a healthcare claims agent is
live for enterprises [{ev('09', 1)}]. Direct overlap with **HNGE**'s claims workflow.

## Also
- Browser-agent onboarding paused after a prompt-injection exploit [{ev('11', 0)}] (T7, T8).
- xAI reportedly raising $15bn at $230bn [{ev('06', 0)}]: single source, forecast withheld.
- DeepSeek sparse attention cuts KV memory 60% [{ev('10', 0)}]: weakens T6 at the margin; debated.
"""),
        dict(id="smp_prd_dig_inv_1", kind="digest", key="weekly", audience="investment", period=week(1), d=1.2,
             title="Weekly digest: capacity keeps coming, growth questions grow",
             top=dict(text="Five capacity/financing events touching held names; Anthropic deceleration debated",
                      insight_id=_id("12")),
             ins=("12", "14", "15", "16", "17", "13"),
             body=f"""## The week in one line
Capacity and capital kept flowing (IREN +300 MW [{ev('12', 0)}], Mistral €2.4bn [{ev('14', 0)}]) while price cuts
from China continued (DeepSeek off-peak −50% [{ev('15', 0)}]).

## Theses
- **T1 Compute constraint** ▲2 ▼0 this week.
- **T3 Financing quality** ▲2: IREN prepay ~85% [{ev('12', 0)}].
- **T10 Chinese open models** ▲3: Kimi K3 [{ev('17', 0)}], DeepSeek pricing.
- **T5 Deceleration**: OpenAI 104 days without a frontier release [{ev('16', 0)}].

## What we got wrong
Nothing settled against us this week. See the corrections log for the CoreWeave figure.
""",
             figures=[{"label": "Insights", "value": "14"}, {"label": "Critical", "value": "3"},
                      {"label": "Held names touched", "value": "6"}, {"label": "Corrections", "value": "1"}]),
        dict(id="smp_prd_dig_inv_2", kind="digest", key="weekly", audience="investment", period=week(8), d=8.0,
             title="Weekly digest: CoreWeave–OpenAI, OpenAI secondary at $500bn",
             top=dict(text="CoreWeave–OpenAI expansion (later corrected to $6.5bn)", insight_id=_id("18c")),
             ins=("18c", "19", "20"),
             body=f"""## Highlights
- CoreWeave expanded its OpenAI contract; **corrected** to $6.5bn [{ev('18c', 0)}] (first reported as $11.9bn).
- OpenAI employee secondary at $500bn [{ev('19', 0)}].
- Agent share of OpenRouter tokens hit 41% [{ev('20', 0)}].
"""),
        dict(id="smp_prd_dig_ai_1", kind="digest", key="weekly", audience="ai_team", period=week(1), d=1.25,
             title="AI weekly: two open-weight near-frontier releases, cache pricing war",
             top=dict(text="Kimi K3 and Qwen3.5: open weights now within 3 points of frontier on coding",
                      insight_id=_id("17")),
             ins=("17", "15", "03", "08"),
             body=f"""## Releases
- **Kimi K3** (modified MIT): #4 on tau2-bench [{ev('17', 0)}]. TRIAL.
- **DeepSeek** off-peak pricing $0.14/Mtok input [{ev('15', 0)}]. ADOPT for batch jobs.

## Pricing
Cache pricing keeps falling: Gemini cache at 25% of input [{ev('08', 0)}], GPT-5.1 cached input $0.06.
"""),
        dict(id="smp_prd_book_1", kind="book_review", key="book", audience="investment", period=week(1), d=2.0,
             title="Book review: exposure moves on held names (week)",
             ins=("12", "09", "24", "02"),
             body=f"""## Held names
| Ticker | ▲ | ▼ | Driver |
|---|---|---|---|
| IREN | 2 | 1 | Anthropic +300 MW [{ev('12', 0)}]; Anthropic growth slowing [{ev('24', 0)}] |
| AMZN | 2 | 1 | Bedrock volume from Anthropic agents [{ev('09', 0)}] |
| NVDA | 4 | 1 | Capacity deals; DeepSeek efficiency research |
| HNGE | 0 | 1 | Vertical claims agent [{ev('09', 1)}] |

## Suggested reviews
1. HNGE sizing vs. T12.
2. IREN coverage if Anthropic growth falls below 10% QoQ.
"""),
        dict(id="smp_prd_thesis_1", kind="thesis_review", key="theses", audience="investment", period=week(1),
             d=2.5, title="Weekly thesis review: T1 p2 under pressure; T6 and T9 weakened",
             ins=("02", "12", "21", "24", "10", "29", "03"),
             body=f"""## T1 compute is the binding constraint: intact, one pillar under pressure
- **p1 capacity deals while rationing** ▲: OpenAI–Oracle +1.4 GW [{ev('02', 0)}], IREN +300 MW [{ev('12', 0)}].
- **p2 revenue absorbs capacity** ▼: Anthropic Q3 growth 18% QoQ vs 34% [{ev('24', 0)}]; Microsoft paused
  900 MW in Wisconsin [{ev('21', 0)}] (power, not demand).

## Disconfirming evidence first
The Anthropic deceleration is the strongest counter-evidence in 12 weeks. Debate lean: bear, contested.

## Falsifier status
Watching Q4 growth (> 15% QoQ keeps p2 intact).

## T6 memory is strategic: weakened at the margin
DeepSeek sparse attention cuts KV memory 60% at 128k [{ev('10', 0)}]. Debate lean bull (Jevons), contested.

## T9 sovereign AI is price-inelastic: weakened
EU first-round gigafactory funding cut to €8bn from €20bn [{ev('29', 0)}].

## T10 Chinese open models: strengthening
Qwen3.5 within 3 points of frontier on SWE-bench at ~1/8 the price [{ev('03', 0)}].
"""),
        dict(id="smp_prd_memo_1", kind="memo", key="deep_dive", audience="investment", period=None, d=10.0,
             title="Deep dive: how concentrated is AI backlog on OpenAI?",
             ins=("02", "18c", "19"), approved="admin",
             body=f"""## Question
How much of listed suppliers' AI backlog depends on OpenAI paying?

## Findings
1. Oracle: ~60% of AI backlog [{ev('02', 1)}].
2. CoreWeave: ~$22.4bn aggregate OpenAI contract [{ev('18c', 0)}].
3. OpenAI's ability to pay rests on continued private funding at ~$500bn [{ev('19', 0)}].

## Implication
Supplier risk is a financing-quality question (T3), not a demand question (T1).
""",
             figures=[{"label": "ORCL AI backlog on OpenAI", "value": "~60%"},
                      {"label": "CRWV OpenAI contracts", "value": "$22.4bn"}]),
        dict(id="smp_prd_radar_1", kind="radar", key="ai_radar", audience="ai_team", period=week(1), d=3.0,
             title="AI radar: long context and KV memory are the rising themes",
             ins=("08", "10", "26", "28"),
             body=f"""## Rising
- **KV-cache efficiency**: sparse attention [{ev('10', 0)}], tiered KV offload to NAND [{ev('28', 0)}].
- **Long-context GA**: Gemini 3 Ultra 2M tokens [{ev('08', 0)}].
- **Cache pricing**: 1-hour cache at 0.1x input [{ev('26', 0)}].

## Fading
- Dense 70B open models (no new releases in 6 weeks).
"""),
        dict(id="smp_prd_catchup_1", kind="catch_up", key="demo-user", audience="investment", period=day(3), d=3.2,
             title="Catch-up: since Monday", status="nothing_material", ins=(),
             body="Nothing material reached the feed between your last visit and this brief. 23 items reviewed, "
                  "23 filtered (see the Filtered view)."),
        dict(id="smp_prd_note_inv_3", kind="note", key="morning", audience="investment", period=day(5), d=5.05,
             title="Morning note (blocked): Mistral Series D", status="blocked", ins=("14",),
             lint={"errors": [{"rule": "number_without_citation", "text": "€30bn valuation"}], "warnings": []},
             body=f"""Mistral closed a €2.4bn Series D [{ev('14', 0)}] at a €30bn valuation.

*Blocked by lint: the valuation figure has no citation (the source says €28bn).*"""),
    ]
    for p in P:
        created = now - timedelta(days=p["d"])
        sections: dict[str, Any] = dict(SAMPLE)
        if p.get("top"):
            sections["top_call"] = p["top"]
        if p.get("figures"):
            sections["key_figures"] = p["figures"]
        if p["kind"] == "memo":
            sections["grader"] = {"verdict": "pass", "citations_checked": 3, "unsupported": 0}
        db.add(Product(id=p["id"], kind=p["kind"], key=p["key"], audience=p["audience"], period=p["period"],
                       title=p["title"], body=p["body"], sections=sections,
                       evidence_ids=evl(*p["ins"]), insight_ids=ids(*p["ins"]), lint=p.get("lint", lint_ok),
                       verify=verify_ok, language="en", status=p.get("status", "published"),
                       run_id=RUNS[int(p["d"]) % len(RUNS)], writer="note_writer" if p["kind"] != "memo" else
                       "deep_dive", approved_by=p.get("approved"), created_at=created,
                       published_at=created + timedelta(minutes=3) if p.get("status", "published") == "published"
                       else None))
        bump("products")
