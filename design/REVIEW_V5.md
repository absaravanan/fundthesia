# Architecture and plan review v5 (2026-11-15)

Scope: the case-study PDF and the eight design documents in this directory. This is a design review; no application repository, deployed service, upstream commit, measured quality result or historical event was verified. Existing `built` labels describe upstream claims, not completion in the clean target repo.

The full v3 scope is preserved: seven planes, LangGraph, agent-owned register, Splink, all tools and products, packs, background tasks, planner, debate and peer-fund pack. The changes specify missing contracts and move their verification earlier. They do not implement the application.

## Findings and applied changes

| ID | Priority | Evidence in the previous design | Failure | Resolution |
|---|---|---|---|---|
| G1 | P0 | Plan §6.2 claims units with `SKIP LOCKED`, without a lease or attempt token | Releasing the transaction while doing network work permits duplicate execution; holding it open is expensive; a late worker can overwrite a retry | V3 C1: leased claims, fencing tokens, atomic completion; Plan M1 |
| G2 | P0 | Plan M3 `ledger + send`; ARCHITECTURE §4.5 unique key includes rule and period | Crash between publish and send loses or repeats delivery; rule edits can resend old facts; same-day corrections can be suppressed | C2: publication transaction + delivery outbox, revision-aware keys and explicit at-least-once transport |
| G3 | P0 | HARNESS §3.1 defines replay eligibility but leaves first-seen versus historical availability unresolved | Today's edited page or register leaks into yesterday's replay; retrospective lead time reads as measured alert latency | C3: operational versus historical simulation modes, immutable snapshots, dependency visibility |
| G4 | P0 | Plan §15 estimates €90–120 under a €100 cap, mostly controlled by the LLM gateway | Concurrent calls overshoot; X, VM and other costs bypass the cap; long-running daily caps exceed the pilot total | C4 + revised budget: atomic reservations, total EUR envelope and paid-service ledger |
| G5 | P0 | V3 pins active config objects individually and rolls back an object version | A run can mix old schema with new rules; approval can apply to a changed draft; rollback can silently republish old alerts | C5: atomic pack releases, dependency validation and bound approvals |
| G6 | P0 | `ev-<sha8>` IDs and nearest-number drift matching in TOOLS §1 / ARCHITECTURE §4.3 | Short identifiers collide; a correct number attached to the wrong company passes; stripping a bad citation leaves an unsupported claim | C6: full digests, immutable spans, claim-level numeric and citation bindings |
| G7 | P0 | Tool-less readers return text; V3 `/data/` exposes tasks and bulk tables too | Injection can survive extraction, offload or a sandbox summary and influence a privileged agent | C7: trust labels on all result paths, least-authority execution, escaped rendering |
| G8 | P1 | Plan M7 promises exactly-once task notifications using a notified timestamp | Crash between append and timestamp repeats or loses messages; queued child work outlives cancellation | C8: durable notification inbox, transactional consume and inherited cancellation |
| G9 | P1 | ARCHITECTURE §8 mixes checking-only labels with iterative trial promotion; Plan M8 starts evaluation late | Repeated tuning contaminates the reported set; insufficient labels or unknown model cutoffs appear as validation | C9: frozen splits, event-family grouping, unknown-cutoff status, early labels and inconclusive outcomes |
| G10 | P1 | Plan M3 says all seven planes / working release; M4 supplies full gates, M6 digests, M8 learning | Milestone labels imply requirements already met when dependencies are absent; 5–6 week estimate lacks capacity evidence | Revised M3 internal demonstration, M4 safe publication, separate release gate and explicit effort assumptions |
| G11 | P1 | Core profile omits Redis / MinIO / MLflow; V3 process list also omits MinIO | Core cannot start if fallback clients connect unconditionally; fixture browsing is mistaken for live ingestion | C10: dependency adapters and two distinct smoke checks; no model download on demo boot |
| G12 | P1 | Silence / attrition jobs and trend rules turn missing records into signals | Failed crawls look like departures; press copies count as corroboration; incomparable benchmarks suggest dominance | C11: coverage gates, source independence, comparable measurement keys |
| G13 | P1 | FEATURES says built in upstream; UI says build inside ather; clean repo is decided | Migration status is ambiguous and an upstream implementation can be accepted without porting it | C12: target acceptance manifest; corrected UI location; tool inventory generated from registry |

## How to use the revised documents

1. `ARCHITECTURE_V3.md`, section "v5 execution contracts", governs the cross-cutting behavior. Older documents remain domain detail and decision history. Where they conflict on these contracts, v5 governs.
2. Full scope remains the definition of done; a partial release must disclose unfinished work.
3. Build contracts before widening the products that depend on them. Start a small end-to-end fixture in M1, labels in M3, and service health in M0; expand them throughout implementation.

No new paid service or dependency is required by this review. The budget allocations are planning envelopes, not provider quotes. Exact SDK versions and model/provider capabilities remain an M0 verification task. Named historical showcase candidates must acquire primary evidence before they become real-data acceptance cases.

## Still requires evidence during implementation

- Inspect and port upstream code with its tests, migrations and license notices.
- Acquire primary-source snapshots, real gold labels, actual spend receipts and real product outputs.
- Resolve forecast probability display with the owner; the review does not decide the existing open question. Unvalidated forecasts must carry that status.
- Obtain a reviewer deployment only after publication, spend and recovery gates pass. No deployment or remote publication is authorized by this document.
