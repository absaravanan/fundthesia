import { useState } from "react";
import { dt } from "../../format";
import { useApi } from "../../hooks";
import { Loading } from "../ui";
import type { PublishedReview } from "./reviewTypes";

export function ApprovedResearchSource({ row }: { row: PublishedReview }) {
  return <section className="card stack small"><strong>Approved {row.kind}: {row.payload.title}</strong>
    {row.payload.sample_inputs && <span className="badge warn">Sample inputs</span>}
    <p>Approved {dt(row.published_at)} by {row.approved_by}; authored by {row.authored_by}. This is a selected human-approved research revision.</p>
    {row.is_current === false && <p className="banner small">A newer approved revision exists at this cutoff. This follow-up retains the selected earlier source.</p>}
    {row.kind === "assumption" ? <><p>{row.payload.statement}</p><p>Invalidation condition: {row.payload.invalidation}</p><p>Human conviction: {row.payload.conviction ?? "Not recorded"}. Assignment does not change conviction.</p></> : <><p>Recorded decision: {row.payload.action?.replaceAll("_", " ")}.</p><p>Expected outcome: {row.payload.expected_outcome}</p></>}
    {row.payload.expectation && <p>Frozen expectation: {row.payload.expectation.metric_id} · {row.payload.expectation.value.value} {row.payload.expectation.value.currency ?? row.payload.expectation.value.unit} · {row.payload.expectation.period.start}–{row.payload.expectation.period.end}{row.payload.expectation.expected_range && <> · Inclusive range {row.payload.expectation.expected_range.lower}–{row.payload.expectation.expected_range.upper}</>}.</p>}
    {row.payload.alternatives && <div>Alternatives considered<ul>{row.payload.alternatives.map((value, index) => <li key={index}>{value}</li>)}</ul></div>}{row.payload.risks && <div>Recorded risks<ul>{row.payload.risks.map((value, index) => <li key={index}>{value}</li>)}</ul></div>}
    <p>{row.payload.rationale}</p><p>Source review due {dt(row.payload.review_due_at)}. This date is separate from the new assignment's deadline.</p>
    <details><summary>Source revision and scope</summary><p>Fund {row.fund_id} · Approved revision {row.id} · Research record {row.record_id} · Approved at {row.published_at}.</p><p>The original selected research and its frozen evidence stay available at this revision. Current source access and completeness are separate questions.</p></details>
  </section>;
}

export function LinkedApprovedResearch({ identifier }: { identifier: string }) {
  const [open, setOpen] = useState(false);
  const source = useApi<PublishedReview>(open ? `/intel/investments/published-reviews/${encodeURIComponent(identifier)}` : null);
  return <details onToggle={event => setOpen(event.currentTarget.open)}><summary>Selected approved source record</summary>{open && (source.data ? <ApprovedResearchSource row={source.data} /> : <Loading error={source.error} />)}</details>;
}
