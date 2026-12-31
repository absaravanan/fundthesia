import { useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { dt } from "../../format";
import { useApi } from "../../hooks";
import { ConsoleLink } from "../ConsoleLink";
import { Loading } from "../ui";
import { ApprovedResearchAssignment } from "./ApprovedResearchAssignment";
import { InvestmentRevisionEditor } from "./InvestmentRevisionEditor";
import { RevisionHistory, ReviewHistory } from "./InvestmentReviewHistory";
import type { InvestmentPage } from "./monitorTypes";
import { financialPercent } from "./types";
import type { InvestmentRevision, PublishedReview, ResearchPayload, ReviewerAccess, ReviewKind, ReviewPreview, SelectedEvidence, Submission } from "./reviewTypes";

export function InvestmentReviewWorkspace(props: { kind: ReviewKind; fundId?: string; thesisId?: string; instrumentId?: string; privateOnly?: boolean }) {
  const { configuration, me, asOf, readOnly } = useApp();
  if (!configuration?.navigation.some(view => view.capability === "portfolio")) return null;
  return <ReviewWorkspace key={`${props.kind}:${props.fundId ?? ""}:${props.thesisId ?? ""}:${props.instrumentId ?? ""}:${me?.workspace_id}:${me?.user_id}:${me?.role}:${asOf ?? "live"}:${readOnly}`} {...props} />;
}

function ReviewWorkspace({ kind, fundId, thesisId, instrumentId, privateOnly }: { kind: ReviewKind; fundId?: string; thesisId?: string; instrumentId?: string; privateOnly?: boolean }) {
  const { me, readOnly, asOf } = useApp();
  const [params] = useSearchParams();
  const selectedId = params.get("submission_id");
  const selected = useApi<Submission>(selectedId ? `/intel/investments/submissions/${encodeURIComponent(selectedId)}?include_history=false` : null);
  const qs = new URLSearchParams({ kind });
  if (fundId) qs.set("fund_id", fundId);
  if (thesisId) qs.set("thesis_id", thesisId);
  if (instrumentId) qs.set("instrument_id", instrumentId);
  const [draftCursor, setDraftCursor] = useState(""), [reviewCursor, setReviewCursor] = useState("");
  const draftPage = useApi<InvestmentPage<InvestmentRevision>>(`/intel/investments/revisions?${qs}&paged=true&current_only=true&limit=25${draftCursor ? `&cursor=${encodeURIComponent(draftCursor)}` : ""}`);
  const drafts = { ...draftPage, data: draftPage.data?.items ?? null };
  const published = useApi<PublishedReview[]>(privateOnly ? null : `/intel/investments/published-reviews?${qs}`);
  const reviewPage = useApi<InvestmentPage<Submission>>(`/intel/investments/submissions?${qs}&paged=true&include_history=false&limit=25${reviewCursor ? `&cursor=${encodeURIComponent(reviewCursor)}` : ""}`);
  const submissions = { ...reviewPage, data: reviewPage.data?.items ?? null };
  const [editor, setEditor] = useState<InvestmentRevision | "new" | null>(null);
  const [sharing, setSharing] = useState<InvestmentRevision | null>(null);
  const [failure, setFailure] = useState("");
  const canWrite = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  function refresh() { setDraftCursor(""); setReviewCursor(""); drafts.reload(); submissions.reload(); published.reload(); selected.reload(); }
  const latestDrafts = drafts.data ?? [];
  const currentPublic = new Set<string>();
  const publications = (published.data ?? []).filter(row => { if (currentPublic.has(row.record_id)) return false; currentPublic.add(row.record_id); return true; });
  const relevant = (selectedId ? selected.data ? [selected.data] : [] : submissions.data ?? []).filter(row => row.kind === kind && (!fundId || row.fund_id === fundId) && (!thesisId || row.payload.thesis_id === thesisId) && (!instrumentId || row.payload.instrument_id === instrumentId));
  return <section className="stack" style={{ marginBlock: 20 }} aria-label={kind === "assumption" ? "Structured thesis assumptions" : "Investment decision journal"}>
    <div className="row between"><h2>{kind === "assumption" ? "Structured assumptions" : "Investment decision journal"}</h2>{canWrite && <button onClick={() => { setEditor("new"); setSharing(null); }}>{kind === "assumption" ? "Add private assumption" : "Record decision"}</button>}</div>
    <p className="small muted">{kind === "assumption" ? "Track explicit assumptions, invalidating evidence, ownership, and human conviction reviews." : "Preserve the rationale, alternatives, risks, and expected outcome behind an investment decision."} Drafts stay private. Independent review shares only a previewed selection.</p>
    {failure && <p role="alert" className="error-box">{failure}</p>}
    {selectedId && selected.error && <p role="alert" className="error-box">{selected.error}</p>}
    {editor && canWrite && <InvestmentRevisionEditor key={editor === "new" ? "new" : editor.id} kind={kind} fundId={fundId} thesisId={thesisId} instrumentId={instrumentId} initial={editor === "new" ? undefined : editor} onClose={() => setEditor(null)} onSaved={() => { setEditor(null); refresh(); }} />}
    {sharing && canWrite && <ShareSelection key={sharing.id} revision={sharing} onClose={() => setSharing(null)} onSaved={() => { setSharing(null); refresh(); }} />}
    {(!drafts.data || (!privateOnly && !published.data) || !submissions.data) && <><Loading error={drafts.error ?? published.error ?? submissions.error} />{(drafts.error || published.error || submissions.error) && <button onClick={refresh}>Retry investment records</button>}</>}
    {publications.length > 0 && <section className="panel stack"><h3>Reviewed workspace {kind === "assumption" ? "assumptions" : "decisions"}</h3>{publications.map(row => <article key={row.id} className="card stack"><span className="badge ok">Human approved research</span><ResearchContent payload={row.payload} /><p className="small muted">Approved {dt(row.published_at)} by {row.approved_by}. This is a research record, not trade authorization.</p><EvidenceContent evidence={row.evidence} /><ApprovedResearchAssignment identifier={row.id} /></article>)}</section>}
    <section className="panel stack"><h3>Your private {kind === "assumption" ? "assumptions" : "decisions"}</h3>{latestDrafts.length === 0 ? <p className="small muted">No private revisions in this view.</p> : latestDrafts.map(row => <article key={row.id} className="card stack">
      <span className="badge">{row.authored_by_agent ? "Private agent-assisted draft" : "Private revision"}</span><details><summary>{row.title} · Review due {dt(row.review_due_at)}</summary><ResearchContent payload={row} /></details>
      <div className="row"><button disabled={!canWrite} onClick={() => { setEditor(row); setSharing(null); }}>Revise</button><button disabled={!canWrite} onClick={() => { setSharing(row); setEditor(null); }}>Preview review selection</button></div>
      <RevisionHistory kind={kind} recordId={row.record_id} cutoff={draftPage.data?.knowledge_cutoff} />
    </article>)}{(draftPage.data?.unavailable_count ?? 0) > 0 && <p className="small muted">Some current private revisions are unavailable under current source access. Older revisions are not substituted.</p>}<div className="row"><button type="button" disabled={!draftCursor} onClick={() => setDraftCursor("")}>Newest private records</button><button type="button" disabled={!draftPage.data?.next_cursor} onClick={() => setDraftCursor(draftPage.data!.next_cursor!)}>Older private records</button></div></section>
    {(relevant.length > 0 || (!selectedId && reviewPage.data)) && <section className="panel stack"><h3>Your submitted and assigned reviews</h3>{relevant.map(row => <SubmissionCard key={row.id} row={row} canWrite={canWrite} onSaved={refresh} onFailure={setFailure} />)}{!selectedId && <div className="row"><button type="button" disabled={!reviewCursor} onClick={() => setReviewCursor("")}>Newest reviews</button><button type="button" disabled={!reviewPage.data?.next_cursor} onClick={() => setReviewCursor(reviewPage.data!.next_cursor!)}>Older reviews</button></div>}</section>}
  </section>;
}

function ResearchContent({ payload }: { payload: ResearchPayload }) {
  return <div className="stack">
    <div className="row"><h3>{payload.title}</h3>{payload.authored_by_agent && <p className="small muted">Drafted with agent {payload.authored_by_agent}. Human review and any approval remain separate.</p>}{payload.sample_inputs && <span className="badge warn">Sample inputs</span>}{payload.importance && <span className="badge">Importance: {payload.importance}</span>}</div>
    <p className="small muted">Fund: {payload.fund_name ?? payload.fund_id}</p>
    {payload.statement && <p>{payload.statement}</p>}
    {payload.invalidation && <p><strong>Would be invalidated by:</strong> {payload.invalidation}</p>}
    {payload.conviction && <p className="small">Analyst conviction: {payload.conviction}. This is human judgment, not a predictive probability.</p>}
    {payload.expectation && <p className="small">Linked expectation: {payload.expectation.metric_id} · {payload.expectation.value.value} {payload.expectation.value.currency ?? payload.expectation.value.unit} · {payload.expectation.period.start} – {payload.expectation.period.end}{payload.expectation.expected_range && <> · Inclusive expected range {payload.expectation.expected_range.lower}–{payload.expectation.expected_range.upper}</>}</p>}
    {payload.event_expectation && <p className="small">Frozen event expectation: {payload.event_expectation.entity_id} · {payload.event_expectation.event_key} · {payload.event_expectation.expected_status} effective no later than {dt(payload.event_expectation.not_after)}. Missing evidence remains unknown.</p>}
    {payload.action && <p><strong>Decision:</strong> {payload.action.replaceAll("_", " ")}{payload.proposed_weight !== null && payload.proposed_weight !== undefined && <> · Hypothetical weight {financialPercent(payload.proposed_weight, 4)}</>}</p>}
    {payload.current_weight !== undefined && <p className="small">Current snapshot weight: {financialPercent(payload.current_weight ?? null, 4)}</p>}
    <p><strong>Rationale:</strong> {payload.rationale}</p>
    {payload.alternatives && <div><strong>Alternatives considered</strong><ul>{payload.alternatives.map((item, index) => <li key={index}>{item}</li>)}</ul></div>}
    {payload.risks && <div><strong>Risks</strong><ul>{payload.risks.map((item, index) => <li key={index}>{item}</li>)}</ul></div>}
    {payload.expected_outcome && <p><strong>Expected outcome:</strong> {payload.expected_outcome}</p>}
    {payload.portfolio_context && <div className="small muted">Portfolio effective {dt(payload.portfolio_context.effective_at)} · {payload.portfolio_context.coverage.holdings_scope.replaceAll("_", " ")}<ul>{payload.portfolio_context.coverage.limitations.map(item => <li key={item}>{item}</li>)}</ul></div>}
    <p className="small muted">Review due {dt(payload.review_due_at)} · Recorded {dt(payload.recorded_at)}</p>
  </div>;
}

function EvidenceContent({ evidence, expanded = false }: { evidence: SelectedEvidence[]; expanded?: boolean }) {
  return <details open={expanded || undefined}><summary>Selected evidence ({evidence.length})</summary>{evidence.length === 0 ? <p className="small muted">This selection contains analyst judgment without selected source quotations.</p> : evidence.map((quote, index) => {
    let href: string | undefined;
    try { if (quote.source_url && ["https:", "http:"].includes(new URL(quote.source_url).protocol)) href = quote.source_url; } catch { /* Render unknown source locations as text. */ }
    return <blockquote key={index} className="small"><p>{quote.value}</p><p className="muted">{href ? <a href={href} target="_blank" rel="noreferrer">{quote.source_title ?? "Selected source"}</a> : quote.source_title ?? "Selected source"} · Available {dt(quote.available_at)}</p></blockquote>;
  })}</details>;
}

function ShareSelection({ revision, onClose, onSaved }: { revision: InvestmentRevision; onClose: () => void; onSaved: () => void }) {
  const reviewers = useApi<ReviewerAccess>("/intel/investments/reviewers");
  const [reviewer, setReviewer] = useState("");
  const [target, setTarget] = useState<"reviewer" | "workspace">("reviewer");
  const [preview, setPreview] = useState<ReviewPreview | null>(null);
  const [consentContent, setConsentContent] = useState(false);
  const [consentEvidence, setConsentEvidence] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const requestKey = useRef(crypto.randomUUID());
  function invalidate() { setPreview(null); setConsentContent(false); setConsentEvidence(false); }
  async function prepare() {
    if (inFlight.current) return;
    inFlight.current = true; setBusy(true); setError("");
    try { setPreview(await api.post<ReviewPreview>("/intel/investments/review-preview", { kind: revision.kind, revision_id: revision.id, reviewer_id: reviewer, target })); setConsentContent(false); setConsentEvidence(false); }
    catch (e) { setError(friendly(e)); } finally { inFlight.current = false; setBusy(false); }
  }
  async function share() {
    if (!preview || inFlight.current || !consentContent || !consentEvidence) return;
    inFlight.current = true; setBusy(true); setError("");
    try { await api.post("/intel/investments/submissions", { kind: revision.kind, revision_id: revision.id, reviewer_id: reviewer, target, expected_preview_hash: preview.preview_hash, consent_selected_content: true, consent_selected_evidence: true, idempotency_key: requestKey.current }); onSaved(); }
    catch (e) { setError(friendly(e)); } finally { inFlight.current = false; setBusy(false); }
  }
  const eligible = reviewers.data?.reviewers.filter(item => item.enabled && !item.self) ?? [];
  return <section className="panel stack" aria-label="Review selected investment research">
    <div className="row between"><h3>Review selected content before sharing</h3><button disabled={busy} onClick={onClose}>Close</button></div>
    {error && <p role="alert" className="error-box">{error}</p>}{reviewers.error && <p role="alert">{reviewers.error}</p>}
    {!eligible.length && reviewers.data && <p className="small muted">No independent investment reviewer is available. An administrator can grant review access in <ConsoleLink to="/admin/users">Members & access</ConsoleLink>.</p>}
    <div className="row" style={{ flexWrap: "wrap", gap: 12 }}><label>Assigned reviewer<select disabled={busy} value={reviewer} onChange={e => { setReviewer(e.target.value); invalidate(); }}><option value="">Choose a reviewer</option>{eligible.map(item => <option key={item.user_id} value={item.user_id}>{item.name}</option>)}</select></label><label>Audience after approval<select disabled={busy} value={target} onChange={e => { setTarget(e.target.value as "reviewer" | "workspace"); invalidate(); }}><option value="reviewer">Keep between author and reviewer</option><option value="workspace">Publish selected content to workspace</option></select></label><button disabled={busy || !reviewer} onClick={prepare}>Preview selection</button></div>
    {preview && <><p>{preview.sharing}</p><ResearchContent payload={preview.payload} /><EvidenceContent evidence={preview.evidence} expanded /><label className="row"><input type="checkbox" disabled={busy} checked={consentContent} onChange={e => setConsentContent(e.target.checked)} />I consent to sharing exactly this selected content with the named reviewer{target === "workspace" ? " and publishing it to the workspace after approval" : ""}.</label><label className="row"><input type="checkbox" disabled={busy} checked={consentEvidence} onChange={e => setConsentEvidence(e.target.checked)} />I consent to sharing the selected evidence shown above with the same audience.</label><button className="primary" disabled={busy || !consentContent || !consentEvidence} onClick={share}>{busy ? "Submitting…" : "Submit selected revision for independent review"}</button></>}
  </section>;
}

function SubmissionCard({ row, canWrite, onSaved, onFailure }: { row: Submission; canWrite: boolean; onSaved: () => void; onFailure: (message: string) => void }) {
  const { me } = useApp();
  const [action, setAction] = useState<"approve" | "return" | "withdraw" | "outcome_review" | null>(null);
  const [rationale, setRationale] = useState("");
  const [thesis, setThesis] = useState("unresolved");
  const [process, setProcess] = useState("unresolved");
  const [price, setPrice] = useState("");
  const [lessons, setLessons] = useState("");
  const [busy, setBusy] = useState(false);
  const requestKey = useRef(crypto.randomUUID());
  const inFlight = useRef(false);
  async function save(event: FormEvent) {
    event.preventDefault(); if (!action || inFlight.current || !canWrite) return;
    inFlight.current = true; setBusy(true); onFailure("");
    try { await api.post(`/intel/investments/submissions/${encodeURIComponent(row.id)}/events`, { action, rationale, expected_state: row.state,
      outcome: action === "outcome_review" ? { thesis_assessment: thesis, process_assessment: process, price_outcome: price, lessons } : null, idempotency_key: requestKey.current }); setAction(null); setRationale(""); requestKey.current = crypto.randomUUID(); onSaved(); }
    catch (e) { onFailure(friendly(e)); } finally { inFlight.current = false; setBusy(false); }
  }
  return <article className="card stack"><div className="row"><span className={`badge ${row.state === "approved" ? "ok" : ""}`}>{row.state}</span><span className="small muted">{row.owner_id === me?.user_id ? "Your submission" : "Assigned to you"} · {row.target === "workspace" ? "Workspace publication after approval" : "Author and reviewer only"}</span></div>
    <details open={action ? true : undefined}><summary>{row.payload.title} · Review due {dt(row.payload.review_due_at)}</summary><ResearchContent payload={row.payload} /><EvidenceContent evidence={row.evidence} expanded={Boolean(action)} /></details>
    {canWrite && <div className="row">{row.can_review && <><button onClick={() => setAction("approve")}>Review and approve</button><button onClick={() => setAction("return")}>Return to author</button></>}{row.state === "submitted" && row.owner_id === me?.user_id && <button onClick={() => setAction("withdraw")}>Withdraw submission</button>}{row.state === "approved" && <button onClick={() => setAction("outcome_review")}>Record outcome review</button>}</div>}
    {action && <form onSubmit={save} className="panel stack"><h4>{action.replaceAll("_", " ")}</h4>{action === "approve" && <p className="small">Approval records your research judgment{row.target === "workspace" ? " and publishes this selected content and evidence to the workspace" : " for this selected revision"}. It does not authorize or place a trade.</p>}<fieldset disabled={busy || !canWrite} className="stack border-0 p-0 m-0 min-w-0"><label>Review rationale<textarea required minLength={10} maxLength={10000} rows={3} value={rationale} onChange={e => setRationale(e.target.value)} /></label>{action === "outcome_review" && <><label>Thesis outcome<select value={thesis} onChange={e => setThesis(e.target.value)}>{["supported", "challenged", "unresolved"].map(value => <option key={value} value={value}>{value}</option>)}</select></label><label>Process quality<select value={process} onChange={e => setProcess(e.target.value)}>{["sound", "needs_improvement", "unresolved"].map(value => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}</select></label><label>Observed price outcome<textarea required maxLength={3000} value={price} onChange={e => setPrice(e.target.value)} /></label><label>Lessons<textarea required minLength={10} maxLength={5000} value={lessons} onChange={e => setLessons(e.target.value)} /></label><p className="small muted">Price outcome, thesis validity, and process quality are recorded separately. These review notes remain between author and assigned reviewer.</p></>}<div className="row"><button className="primary" type="submit">{busy ? "Saving…" : `Confirm ${action.replaceAll("_", " ")}`}</button><button type="button" onClick={() => { setAction(null); setRationale(""); requestKey.current = crypto.randomUUID(); }}>Cancel</button></div></fieldset></form>}
    <ReviewHistory key={`${row.id}:${row.knowledge_cutoff ?? "live"}`} row={row} />
  </article>;
}
