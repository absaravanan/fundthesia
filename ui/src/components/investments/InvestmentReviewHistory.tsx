import { useState, type ReactNode } from "react";
import { dt } from "../../format";
import { useApi } from "../../hooks";
import { Loading } from "../ui";
import type { InvestmentPage } from "./monitorTypes";
import type { InvestmentRevision, ReviewKind, Submission } from "./reviewTypes";

function History<T extends { id: string }>({ title, path, render }: { title: string; path: string; render: (row: T) => ReactNode }) {
  const [open, setOpen] = useState(false);
  return <details onToggle={event => setOpen(event.currentTarget.open)}><summary>{title}</summary>{open && <HistoryRows<T> key={path} path={path} render={render} />}</details>;
}

function HistoryRows<T extends { id: string }>({ path, render }: { path: string; render: (row: T) => ReactNode }) {
  const [cursor, setCursor] = useState("");
  const page = useApi<InvestmentPage<T>>(`${path}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`);
  if (!page.data) return <><Loading error={page.error} />{page.error && <button type="button" onClick={page.reload}>Retry history</button>}</>;
  return <div className="stack"><p className="small muted">Newest first · up to 25 records · Cutoff {dt(page.data.knowledge_cutoff)}</p>
    {(page.data.unavailable_count ?? 0) > 0 && <p className="small muted">Some retained revisions are unavailable under current source access. Continue to older pages for other eligible records.</p>}
    {page.data.items.length ? <ol className="small">{page.data.items.map(row => <li key={row.id}>{render(row)}</li>)}</ol> : <p className="small muted">No available records on this page.</p>}
    <div className="row"><button type="button" disabled={!cursor} onClick={() => setCursor("")}>Newest history</button><button type="button" disabled={!page.data.next_cursor} onClick={() => setCursor(page.data!.next_cursor!)}>Older history</button></div>
  </div>;
}

export function RevisionHistory({ kind, recordId, cutoff }: { kind: ReviewKind; recordId: string; cutoff?: string }) {
  const query = new URLSearchParams({ kind, record_id: recordId, paged: "true", limit: "25" });
  if (cutoff) query.set("as_of", cutoff);
  return <History<InvestmentRevision> title="Revision history" path={`/intel/investments/revisions?${query}`} render={row => <>{dt(row.recorded_at)} · {row.title} · {row.rationale}</>} />;
}

export function ReviewHistory({ row }: { row: Submission }) {
  const query = new URLSearchParams({ limit: "25" });
  if (row.knowledge_cutoff) query.set("as_of", row.knowledge_cutoff);
  return <History<Submission["events"][number]> title="Review history" path={`/intel/investments/submissions/${encodeURIComponent(row.id)}/events?${query}`} render={event => <>{dt(event.recorded_at)} · {event.action.replaceAll("_", " ")} · {event.rationale}{event.outcome && <div>Thesis: {event.outcome.thesis_assessment}. Process: {event.outcome.process_assessment.replaceAll("_", " ")}. Price outcome: {event.outcome.price_outcome}. Lessons: {event.outcome.lessons}</div>}</>} />;
}
