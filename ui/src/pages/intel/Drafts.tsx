import { api, friendly } from "../../api";
import { useState } from "react";
import { Link } from "react-router";
import { PublishInsight, type InsightDraft } from "../../components/intel/PublishInsight";
import { InvestmentReviewWorkspace } from "../../components/investments/InvestmentReviewWorkspace";
import { PageHead } from "../../components/ui";
import { Button } from "../../components/ui/button";
import { useApp } from "../../context";
import { useApi, useQueryParam } from "../../hooks";

export default function Drafts() {
  const { isOperator, tokenValue } = useApp();
  const [reviewParam, setReview] = useQueryParam("review", "false");
  const review = isOperator && reviewParam === "true";
  return <DraftList key={`${tokenValue}:${review}`} review={review} onToggle={() => setReview(review ? "false" : "true")} />;
}

function DraftList({ review, onToggle }: { review: boolean; onToggle: () => void }) {
  const { configuration, isOperator, readOnly: accountReadOnly, asOf, me, toast } = useApp();
  const readOnly = accountReadOnly || Boolean(asOf);
  const [draftType, setDraftType] = useQueryParam("type", "all");
  const portfolio = configuration?.navigation.some(view => view.capability === "portfolio");
  const findingVisible = draftType === "all" || draftType === "finding";
  const [selected, setSelected] = useState<InsightDraft | null>(null);
  const [deleting, setDeleting] = useState<InsightDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(false);
  const { data, error, loading, reload: load } = useApi<InsightDraft[]>(`/intel/drafts${review ? "?review=true" : ""}`);
  const rows = data ?? [];
  const canCreate = !readOnly && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  return <>
    <PageHead title="Drafts" sub={review ? "Only explicitly submitted drafts and selected evidence appear here. Source chats remain private." : "Prepare and verify research before sharing it with your workspace."}
      right={<div className="row">{isOperator && <Button variant="outline" onClick={onToggle}>{review ? "My private drafts" : "Review submissions"}</Button>}{canCreate && <Button onClick={() => setCreating(true)}>New finding draft</Button>}</div>} />
    <div className="filters" role="group" aria-label="Draft types">{[["all", "All material"], ["finding", "Finding drafts"], ...(portfolio ? [["assumption", "Assumptions"], ["decision", "Decisions"]] : [])].map(([value, label]) => <button key={value} aria-pressed={draftType === value} onClick={() => setDraftType(value)}>{label}</button>)}</div>
    {findingVisible && <p className="small muted">Finding drafts: Prepare → Verify → Submit for review when required → Publish. Investment assumptions and decisions keep their own selected-evidence review process.</p>}
    {!canCreate && <p className="permission-notice">{asOf ? "Historical views are read-only. Return to live to edit drafts." : accountReadOnly ? "This account has read-only access." : "Creating drafts requires Analyst, Operator or Admin access."}</p>}
    {deleting && <div className="panel stack" role="alertdialog" aria-label="Delete private draft"><p>Delete “{deleting.claim}”? This removes the unpublished draft.</p><div className="row"><Button disabled={busy} onClick={async () => { setBusy(true); try { await api.delete(`/intel/drafts/${encodeURIComponent(deleting.id)}?expected_version=${deleting.version}`); setDeleting(null); load(); toast("Private draft deleted", "ok"); } catch (exception) { toast(friendly(exception), "error"); } finally { setBusy(false); } }}>Delete draft</Button><Button variant="ghost" disabled={busy} onClick={() => setDeleting(null)}>Cancel</Button></div></div>}
    {error && <div role="alert" className="error-box">{error}</div>}
    {findingVisible && (loading && !data ? <div role="status">Loading drafts…</div> : error && !data ? null : !rows.length ? <div className="empty">{review ? "No drafts are awaiting review." : "No private drafts yet. Start from a chat response or create a draft."}</div> : <div className="stack">
      {rows.map((row) => <article className="card stack" key={row.id}><div className="row between"><span className="badge">{row.status === "published" ? "Published" : row.status === "submitted" ? "Shared with reviewers" : "Private"}</span><span className="small muted">{row.owner_id}</span></div>
        <h3>{row.claim}</h3><div className="row"><Button variant="outline" onClick={() => setSelected(row)}>{review ? "Review selected insight" : "Open draft"}</Button>
          {!review && row.status === "draft" && <Button variant="outline" disabled={!canCreate} onClick={() => setDeleting(row)}>Delete draft</Button>}
          {row.published_insight_id && <Link to={`/intel/insight/${row.published_insight_id}`}>Open shared insight →</Link>}</div></article>)}
    </div>)}
    {(creating || selected) && <PublishInsight draft={selected ?? undefined} onChange={load} onClose={() => { setCreating(false); setSelected(null); load(); }} />}
    {(draftType === "all" || draftType === "assumption") && <InvestmentReviewWorkspace kind="assumption" privateOnly />}
    {(draftType === "all" || draftType === "decision") && <InvestmentReviewWorkspace kind="decision" privateOnly />}
  </>;
}
