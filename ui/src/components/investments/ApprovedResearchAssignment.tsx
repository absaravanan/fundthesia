import { useState } from "react";
import { Link } from "react-router";
import { useApp } from "../../context";
import { useApi } from "../../hooks";
import { Loading } from "../ui";
import { ApprovedResearchSource } from "./ApprovedResearchSource";
import { NewReviewItem } from "./ResearchReviewQueue";
import type { ReviewItem } from "./monitorTypes";
import type { PublishedReview } from "./reviewTypes";

export function ApprovedResearchAssignment({ identifier }: { identifier: string }) {
  const { me, asOf, readOnly } = useApp();
  return <Assignment key={`${identifier}:${me?.workspace_id}:${me?.user_id}:${me?.role}:${asOf}:${readOnly}`} identifier={identifier} />;
}

function Assignment({ identifier }: { identifier: string }) {
  const { me, asOf, readOnly } = useApp();
  const [open, setOpen] = useState(false), [created, setCreated] = useState<ReviewItem | null>(null);
  const source = useApi<PublishedReview>(open ? `/intel/investments/published-reviews/${encodeURIComponent(identifier)}` : null);
  const writable = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  return <div className="stack">{!open && writable && <button type="button" onClick={() => { setCreated(null); setOpen(true); }}>Assign research review</button>}
    {open && writable && (source.data ? <><ApprovedResearchSource row={source.data} /><p className="small muted">The assignment links this exact approved revision and its fund. Choose the review question, audience, owner and deadline explicitly. This does not revise the source, approve a new decision or copy private draft evidence.</p><NewReviewItem key={source.data.id} fundId={source.data.fund_id} source={{ publishedReviewId: source.data.id, title: `Review approved ${source.data.kind}: ${source.data.payload.title}`.slice(0, 200), description: (source.data.kind === "assumption" ? `Review the approved assumption: ${source.data.payload.statement ?? source.data.payload.title}\nInvalidation condition: ${source.data.payload.invalidation ?? "Review the approved source"}` : `Review the approved decision and its expected outcome: ${source.data.payload.expected_outcome ?? source.data.payload.title}`).slice(0, 10000), priority: ["critical", "high", "medium", "low"].includes(source.data.payload.importance ?? "") ? source.data.payload.importance : "medium" }} onClose={() => setOpen(false)} onSaved={row => { setCreated(row); setOpen(false); }} /></> : <><Loading error={source.error} /><button type="button" onClick={() => setOpen(false)}>Cancel</button></>)}
    {created && <p className="small">Research review assigned. <Link to={`/intel/book?fund=${encodeURIComponent(created.fund_id)}&view=reviews&review_item_id=${encodeURIComponent(created.id)}`}>Open assigned review →</Link></p>}
  </div>;
}
