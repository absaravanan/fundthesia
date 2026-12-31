/** Fixture JSON shaped like the API responses (placeholder labs and tickers; no live data). */
import type { Card, Debate, Evidence } from "../api";
import type { RuleT } from "../components/intel/RuleTable";

export const pmCard: Card = {
  id: "ins-001", type: "compute_deal", tier: "critical", status: "verified",
  claim: "Lab A signs a 50 MW compute contract with DCOP at Childress.",
  badges: ["NEW", "CONTESTED"], entities: ["lab:lab_a", "issuer:dcop"],
  exposure: [{ ticker: "DCOP", direction: "+", held: true, fund_weight: 0.042, path: "Lab A → compute contracts → DCOP" },
    { ticker: "CHIP1", direction: "-", held: false }],
  theses: [{ thesis: "thesis:T3", pillar: "financing_quality", impact: "strengthens", why: "prepaid capacity" }],
  take: { suggested_step: "Check prepaid share in the next 8-K" }, verdict: null,
  forecast: { ticker: "DCOP", direction: "up", horizon_days: 20 },
  why: { row: "M-03", rationale: "compute deal, filing, holding", route: { decision: "alert", rule: "R-01" } },
  sources: 3, lead_days: 2, revision: 1, change_kind: "new", available_at: new Date(Date.now() - 2 * 3600e3).toISOString(),
  debate: { lean: "bull", shadow: false },
};

export const aiCard: Card = {
  id: "ins-002", type: "open_model", tier: "high", status: "caveated", claim: "Lab B releases an open 70B model with a permissive licence.",
  badges: ["CAVEATED", "RISING"], entities: ["lab:lab_b"], exposure: [], theses: [],
  take: { adopt: "adopt", effort: "S", licence: "Apache-2.0", cost: "$0.40/Mtok", benchmarks: { mmlu: "+2.1" },
    how_to_try: "pip install labb\nlabb serve labb-70b" },
  verdict: "ADOPT", forecast: null, why: { row: "AI-02", rationale: "open weights, top-3 lab" }, sources: 2, lead_days: null,
  revision: 2, change_kind: "update", available_at: new Date().toISOString(), debate: null,
};

export const evidence: Evidence = {
  id: "ev-1a2b", kind: "quote", value: "50 MW of capacity", url: "https://example.com/filing",
  published_at: "2026-11-10T00:00:00Z", available_at: "2026-11-10T08:00:00Z", producer: "extract",
  source: { title: "DCOP 8-K", url: "https://example.com/filing", kind: "filing", connector: "sec" },
  context: { before: "The company agreed to deliver ", match: "50 MW of capacity", after: " to Lab A by Q3." },
  lineage: { id: "ev-1a2b", kind: "quote", producer: "extract", inputs: [], item: { item_id: "it-1", title: "DCOP 8-K", url: "https://example.com/filing" } },
};

export const debate: Debate = {
  bull: { opening: "The contract is prepaid [ev-1a2b]. Capacity is already energised [ev-3c4d].", rebuttal: "The bear ignores the prepayment [ev-1a2b]." },
  bear: { opening: "Delivery slipped twice before [ev-5e6f].", rebuttal: "" },
  struck: ["Margins will double next year.", { text: "Revenue is up 80%.", reason: "number off by 14%", side: "bull" }],
  judge: { lean: "bull", p: 0.62, width: 0.21, contested: true, model: "other-family", cruxes: ["Q3 delivery of 50 MW on schedule?"],
    falsifiers: [{ side: "bull", text: "delivery slips past Q3" }, { side: "bear", text: "second tranche signed" }] },
  shadow: true, cost_usd: 0.21,
};

export const rule: RuleT = {
  key: "materiality", version: "v3", description: "Tier by event type, authority and exposure", hit: "first",
  inputs: ["type", "authority", "exposure"], outputs: ["tier"],
  rows: [
    { id: "M-03", when: { type: "compute_deal", authority: "filing", exposure: "holding" }, then: { tier: "critical", rationale: "compute deal, filing, holding" }, hits: 12 },
    { id: "M-99", when: {}, then: { tier: "low", rationale: "default" }, hits: 340 },
  ],
  sensitivity: { kendall_tau: 0.91 },
};

export const reportBody = `# Morning note

Lab A signed a deal [ev-1a2b] and capacity is live [ev-3c4d, ev-5e6f].[^1]

- **Bold call** on DCOP
- See [the filing](https://example.com/filing) and [bad](javascript:alert(1))

<script>alert("x")</script>

[^1]: DCOP 8-K, 10 Nov 2026.
`;
