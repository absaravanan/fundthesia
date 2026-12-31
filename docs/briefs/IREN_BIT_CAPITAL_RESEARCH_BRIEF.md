# IREN: finance the ramp, not just the capacity

Private research brief · 18 November 2026 · BIT Global Technology Leaders R-I (EUR)

**Status: agent-assisted research, independently corrected.** The supervisor and configured specialists discovered and challenged the funding-scope finding. Their final generated draft failed independent semantic review. This version corrects that draft using retained issuer sources and native deterministic calculations. It is not evidence of successful unattended end-to-end research, and BIT has not reviewed its usefulness or novelty. Execution detail and rejected-draft errors are in [the acceptance ledger](../IREN_AGENT_HARNESS_ACCEPTANCE.json).

## The useful question for BIT

Can IREN turn its contracted deployment into **accepted, revenue-producing capacity without financing the wider expansion on unattractive per-share terms**?

The distinction worth taking to a PM is between the conditionally funded contracted ramp and the wider capital plan. IREN defines its funded program around 0.3GW of IT capacity supporting a target above $4bn ARR. Its separate plan for $15bn of remaining FY27 capex includes $6bn of financing still being targeted. This is a financing and execution dependency to investigate, not evidence of an undisclosed funding hole or an imminent liquidity crisis. These qualifications are in the company's own disclosure. [November earnings release, notes 4–5 and 11–12](https://www.sec.gov/Archives/edgar/data/1878848/000187884826000065/irenreportsq1-fy27result.htm).

BIT's 30 October 2026 factsheet disclosed IREN at **8.7%**. That makes the issue relevant to the dated disclosed portfolio, but does not establish today's exposure or what BIT already knows. The ten disclosed holdings total 56.1%; 43.9% is undisclosed. Do not normalize the known names to a full fund. [BIT factsheet](https://documents.anevis-solutions.com/bitcap/BIT_Global_Technology_Leaders_R-I_EN_ultimo.pdf), retained hash and mapping in [pilot provenance](../BIT_CAPITAL_LOCAL_PILOT.json).

## Funding: three different scopes

| Item | Disclosed amount | Interpretation |
|---|---:|---|
| Remaining planned FY27 capex from 30 September | $15bn | Data centers and GPUs; broader plan |
| Combined identified funding bucket | $9bn | Cash, restricted cash, undrawn committed facilities and contracted customer prepayments not yet received |
| Further targeted financing | $6bn | GPU financing, prepayments, data-center finance and other corporate sources; market-dependent |
| Defined funded deployment | 0.3GW IT, supporting >$4bn target ARR | Funding remains subject to facility conditions, escrow release and availability periods |

The $6bn target is **40% of the stated remaining capex plan**. It is not automatically equity, and its existence does not establish an immediate cash deficit. Customer prepayments and project or asset-backed finance are credible alternatives. Nor is the $9bn all freely available cash. [Earnings release](https://www.sec.gov/Archives/edgar/data/1878848/000187884826000065/irenreportsq1-fy27result.htm).

The 10-Q helps separate commitment from availability. At 30 September, cash and equivalents were $3.522bn. The $1.545bn DDTL had $413m funded and $1.132bn unfunded. The $2.1bn USPP had $1.575bn issued and $525m unissued. Of proceeds already issued, $1.05bn was in escrow; $525m was released on 1 October, alongside a $388m DDTL borrowing. Issued escrow proceeds are not a second undrawn commitment. These amounts have different dates and conditions, so this brief does not add them to the $9bn or claim a precise unrestricted funding residual. [10-Q, liquidity and GPU financing](https://www.sec.gov/Archives/edgar/data/1878848/000187884826000066/iren-20260930.htm).

A useful financing constraint is the remaining ATM authority. The original program allowed $6bn; approximately $3.7bn gross had been sold by 30 October, leaving approximately **$2.3bn** before fees and any further issuance. That would cover **38.33%** of the disclosed $6bn financing target if fully usable and issued. Approximately **$3.7bn** would still need other sources or further equity authority. This is a capacity comparison across disclosed dates, not a claim that all $6bn must be raised in equity or that October proceeds should be added again to September's funding bucket. [10-Q, ATM disclosures](https://www.sec.gov/Archives/edgar/data/1878848/000187884826000066/iren-20260930.htm).

## Delays: quantify the incremental ramp

The company moved its above-$4bn ARR target from year-end 2026 to January 2027, with a possible extension to end-February, citing a customer design change and supplier timing. It also reported approximately $1bn of operating ARR. ARR uses contracted GPU pricing and operating assumptions; commissioning, testing, customer acceptance and revenue recognition still matter. It is not GAAP revenue or cash. [Earnings release, note 4](https://www.sec.gov/Archives/edgar/data/1878848/000187884826000065/irenreportsq1-fy27result.htm).

For a transparent sensitivity, use $4bn as a round target anchor and hold the already operating $1bn base constant. The incremental anchor is $3bn ARR. Assume the entire incremental step moves by the stated number of months, with no change in pricing, utilization or the operating base:

| Delay (months) | Incremental ARR-capacity timing proxy ($m) |
|---:|---:|
| 1 | 250.00 |
| 2 | 500.00 |

The formula is `(target ARR − operating ARR) × months / 12`. It represents a billing-capacity timing proxy under those assumptions. It is neither a revenue forecast nor a guaranteed minimum loss. A staged ramp, different utilization, customer acceptance timing, or capacity above the round $4bn anchor changes the result. The rejected agent draft used $333m/month from total ARR and incorrectly called that incremental.

Do not compare $1bn of annualized operating ARR directly with $200m of quarterly AI Cloud revenue and describe the 5× arithmetic as a revenue-conversion shortfall. The periods and measurement bases differ.

## Dilution: use consistent outstanding-share counts

| Reporting date | Ordinary shares outstanding |
|---|---:|
| 30 June 2026 | 380,193,608 |
| 30 September 2026 | 406,865,943 |
| 30 October 2026 | 424,357,381 |

Use the balance-sheet/stockholders' equity outstanding series and the later cover/ATM disclosure consistently. The filing also contains different share counts including loan-funded shares; mixing those series changes the result. [10-Q, balance sheet, equity roll-forward and cover](https://www.sec.gov/Archives/edgar/data/1878848/000187884826000066/iren-20260930.htm).

June to October net share-count growth was **11.62%**. For an investor holding a fixed number of shares throughout, the ownership percentage fell **10.41%**, using `1 − prior shares / latest shares`. This is net ownership arithmetic, not a measured loss in share value and not all attributable to ATM sales. Acquisition shares, employee awards and other movements also matter. The 76.8m cumulative program shares sold by October must not be described as all issued during these four months.

For the approximately $2.3bn remaining ATM, assume all capacity is issued at a fixed hypothetical price. There are no fees, buybacks, further issues or conversions in this scenario; the holder keeps the same shares:

| Hypothetical price ($/share) | New shares (million) | Share-count growth | Existing-owner dilution |
|---:|---:|---:|---:|
| 25.00 | 92.00 | 21.68% | 17.82% |
| 50.00 | 46.00 | 10.84% | 9.78% |
| 75.00 | 30.67 | 7.23% | 6.74% |
| 100.00 | 23.00 | 5.42% | 5.14% |

`New shares = gross raise / hypothetical price`. Share-count growth divides by pre-issue shares; existing-owner dilution divides by post-issue shares. These prices are illustrative, not current quotes or forecasts. Net cash would be lower after issuance costs. Convertible capped calls relate to convertible-note exposure; they do **not** cancel ATM dilution. No incremental conversion scenario is quantified here because conversion terms and settlement assumptions need their own analysis.

These canonical tables come directly from `research_risk_scenarios`, retained as `ev-4eb812e58cb62b7a514aa4f660631d56363d69d976efc0c7b1527a48bcae17f3`. The operator supplied source-checked inputs after rejecting the agent draft. Native tool integration and an independent Decimal cross-check passed; no additional model run was used for these corrections.

## Strongest countercase

IREN has already delivered Horizon 1 to Microsoft, has signed contracts, and has disclosed financing commitments. It reported stronger contracted pricing and a post-quarter five-year arrangement whose contractual customer prepayments cover 90% of associated GPU capex. These facts support a case that financing can follow contracted deployments and that the schedule change defers rather than destroys economic value. The 10-Q also states management expects liquidity sources to meet anticipated requirements for at least the next twelve months. That is material counterevidence to an imminent-crisis interpretation. [Earnings release](https://www.sec.gov/Archives/edgar/data/1878848/000187884826000065/irenreportsq1-fy27result.htm), [10-Q](https://www.sec.gov/Archives/edgar/data/1878848/000187884826000066/iren-20260930.htm).

Prepayments still have receipt dates and delivery obligations. A contractual percentage of estimated GPU capex is not cash already received. The expansion financing target is not necessarily a funding requirement for the narrower contracted program. Power-grid uncertainty at future sites should not be asserted as the cause of a particular contracted deployment's delay without evidence linking the two.

## What would change the assessment

| Evidence to obtain | Why it matters | Direction of update |
|---|---|---|
| Actual acceptance and commissioning dates for the contracted deployment | Turns a schedule target into an operating milestone | Acceptance by the revised window weakens delay concern; further deferral strengthens it |
| Newly committed facilities, draw conditions, escrow releases and received prepayments | Reconciles the targeted and conditional buckets to available funding | Affordable non-equity funding weakens dilution dependence |
| Revised FY27 capex scope and timing | Tests whether management can pace expansion | Lower or deferred expansion can reduce near-term financing needs without proving demand weakness |
| Subsequent outstanding shares, ATM proceeds and program authority | Measures financing on a per-share basis | More issuance must be assessed alongside added earnings/cash capacity, not alone |
| Comparable-period recognized revenue and operating ARR definitions | Tests conversion without mixing annual and quarterly measures | Sustained accepted-capacity growth and cash generation strengthen the execution case |

The revised January/end-February window is a company target, not a guaranteed announcement date. Watch the next issuer disclosures rather than assuming an earnings-call schedule. No recurring monitor or notification was activated.

## The next research decision

The next useful work is a **deployment-to-financing reconciliation**: for each material contracted deployment, join acceptance milestones, remaining capex, customer cash receipts, facility draw conditions and the resulting share-count path. Ask what funding is usable before the next acceptance milestone and what becomes available after it. That directly tests per-share execution instead of repeating an earnings summary.

For BIT, compare that reconciliation with its existing deployment and funding assumptions, then decide whether it changes the investment case. Current holdings, PM assumptions, current price, valuation, FX and NAV were unavailable here. No probability, price target or position recommendation is supported. A fixed 8.7% weight and a hypothetical 10% IREN price move would mechanically imply 0.87 percentage points of fund impact with everything else unchanged; actual attribution requires current holdings and currency data.

This is a useful, falsifiable research lead. Whether it is new or impressive to BIT remains untested.
