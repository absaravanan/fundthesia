import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, friendly } from "../../api";
import { useApp } from "../../context";
import { dt } from "../../format";
import { useApi, useQueryParam } from "../../hooks";
import { SelectField, SelectOption } from "../SelectField";
import { CitationChip } from "../intel/CitationChip";
import { Loading } from "../ui";
import { EvidenceSelection } from "./EvidenceSelection";
import { LinkedApprovedResearch } from "./ApprovedResearchSource";
import { LinkedAssumptionCheck } from "./AssumptionChecks";
import type { InvestmentPage, Monitor, MonitoringReferences, ReviewItem } from "./monitorTypes";
import type { PublishedReview, Submission } from "./reviewTypes";

export function ResearchReviewQueue({ fundId, compact = false }: { fundId?: string; compact?: boolean }) {
  const { me, readOnly, asOf } = useApp();
  const [params] = useSearchParams();
  const selectedId = params.get("review_item_id");
  const [filter, setFilter] = useState("open");
  const [mine, setMine] = useState(false);
  const [cursor, setCursor] = useQueryParam('review_cursor');
  const pageContext = JSON.stringify([asOf, fundId, me?.workspace_id, me?.user_id]);
  const previousContext = useRef(pageContext);
  useEffect(() => { if (previousContext.current !== pageContext) { previousContext.current = pageContext; setCursor(''); } }, [pageContext, setCursor]);
  const query = `?paged=true&include_history=false&limit=${compact ? 4 : 25}${fundId ? `&fund_id=${encodeURIComponent(fundId)}` : ''}${filter !== 'all' ? `&status=${filter}` : ''}${mine && me?.user_id ? `&assignee_id=${encodeURIComponent(me.user_id)}` : ''}${!compact && cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`;
  const items = useApi<InvestmentPage<ReviewItem>>(`/intel/investments/review-items${query}`);
  const selected = useApi<ReviewItem>(selectedId ? `/intel/investments/review-items/${encodeURIComponent(selectedId)}?include_history=false` : null);
  const [creating, setCreating] = useState(false);
  const canWrite = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  const records = selectedId ? selected.data && (!fundId || selected.data.fund_id === fundId) ? [selected.data] : [] : items.data?.items ?? [];
  const rows = compact ? records.slice(0, 4) : records;
  function refresh() { setCursor(''); items.reload(); selected.reload(); }
  return <section className="stack" style={{ marginBlock: 20 }} aria-label="Research review queue">
    <div className="row between"><h2>Research follow-ups</h2>{!compact && <button disabled={!canWrite} onClick={() => setCreating(true)}>Assign follow-up</button>}</div>
    <p className="small muted">Named owners and deadlines for evidence review. Resolve with an approved decision, an active monitor, or a recorded no-action rationale.</p>
    {!compact && !selectedId && <div className="row"><SelectField aria-label="Follow-up status" value={filter} onValueChange={value => { setFilter(value); setCursor(''); }}><SelectOption value="open">Open</SelectOption><SelectOption value="resolved">Resolved</SelectOption><SelectOption value="all">All</SelectOption></SelectField><label><input type="checkbox" checked={mine} onChange={e => { setMine(e.target.checked); setCursor(''); }} />Assigned to me</label></div>}
    {creating && canWrite && <NewReviewItem fundId={fundId} onClose={() => setCreating(false)} onSaved={() => { setCreating(false); refresh(); }} />}
    {(!items.data || (selectedId && !selected.data)) && <Loading error={items.error ?? selected.error} />}
    {rows.length === 0 && items.data && <p className="small muted">No matching follow-ups in this page.</p>}
    {(items.data?.unavailable_count ?? 0) > 0 && <p className="small muted">Some retained follow-ups are unavailable under current source access. Continue to older pages for other eligible items.</p>}
    {rows.map(row => compact ? <article key={row.id} className="card"><Link to={`/intel/book?fund=${encodeURIComponent(row.fund_id)}&view=reviews&review_item_id=${encodeURIComponent(row.id)}`}>{row.title}</Link><p className="small muted">{row.assignee_name} · {dt(row.due_at)}{row.overdue ? " · Overdue" : ""}{!row.assignee_active ? " · Needs reassignment" : ""} · {row.priority}</p></article> : <ReviewItemCard key={row.id} row={row} canWrite={canWrite} onSaved={refresh} />)}
    {compact && <Link to={`/intel/book?view=reviews${fundId ? `&fund=${encodeURIComponent(fundId)}` : ""}`}>Open all follow-ups →</Link>}
    {!compact && !selectedId && <div className="row"><button disabled={!cursor} onClick={() => setCursor('')}>Newest follow-ups</button><button disabled={!items.data?.next_cursor} onClick={() => setCursor(items.data!.next_cursor!)}>Older follow-ups</button>{cursor && items.data && <span className="small muted">List as of {dt(items.data.knowledge_cutoff)}</span>}</div>}
  </section>;
}

function ReviewItemCard({ row, canWrite, onSaved }: { row: ReviewItem; canWrite: boolean; onSaved: () => void }) {
  const { me, isOperator, asOf } = useApp();
  const [action, setAction] = useState("");
  const [rationale, setRationale] = useState("");
  const [resolution, setResolution] = useState("no_action");
  const [linked, setLinked] = useState("");
  const [assignee, setAssignee] = useState(row.assignee_id);
  const [due, setDue] = useState("");
  const [priority, setPriority] = useState(row.priority);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const key = useRef(crypto.randomUUID());
  const refs = useApi<MonitoringReferences>(action === "assign" ? "/intel/investments/references" : null);
  const decisions = useApi<PublishedReview[]>(action === "resolve" && resolution === "published_decision" ? `/intel/investments/published-reviews?kind=decision&fund_id=${encodeURIComponent(row.fund_id)}` : null);
  const submissions = useApi<Submission[]>(action === "resolve" && resolution === "approved_submission" ? `/intel/investments/submissions?fund_id=${encodeURIComponent(row.fund_id)}` : null);
  const monitors = useApi<Monitor[]>(action === "resolve" && resolution === "follow_up" ? `/intel/investments/monitors?fund_id=${encodeURIComponent(row.fund_id)}` : null);
  const canManage = canWrite && (row.visibility === "private" ? row.owner_id === me?.user_id : isOperator);
  const allowed = canManage || (canWrite && row.assignee_id === me?.user_id);
  function choose(value: string) { setAction(value); setFailure(""); setRationale(""); key.current = crypto.randomUUID(); }
  async function save(submittedDue = due) {
    if (lock.current || !allowed) return;
    lock.current = true; setBusy(true); setFailure("");
    try {
      if (action === "reschedule" && (!submittedDue || !Number.isFinite(new Date(submittedDue).getTime()))) throw new Error("Choose a valid new deadline.");
      if (action === "reschedule") setDue(submittedDue);
      const values = action === "resolve" ? { resolution, resolution_id: resolution === "no_action" ? null : linked } : action === "assign" ? { assignee_id: assignee } : action === "reschedule" ? { due_at: new Date(submittedDue).toISOString() } : action === "set_priority" ? { priority } : {};
      await api.post(`/intel/investments/review-items/${row.id}/events?include_history=false`, { action, rationale, expected_revision: row.revision, idempotency_key: key.current, ...values });
      setAction(""); key.current = crypto.randomUUID(); onSaved();
    } catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  const options = resolution === "published_decision" ? decisions.data?.map(item => ({ id: item.id, name: item.payload.title })) : resolution === "approved_submission" ? submissions.data?.filter(item => item.kind === "decision" && item.state === "approved").map(item => ({ id: item.id, name: item.payload.title })) : monitors.data?.filter(item => item.state === "active" && (row.visibility === "private" || item.visibility === "workspace")).map(item => ({ id: item.id, name: item.title }));
  return <article className="panel stack" id={row.id}>
    <div className="row between"><h3>{row.title}</h3><span className="badge">{row.visibility === "private" ? "Private" : "Workspace"} · {row.status}</span></div>
    <p>{row.description}</p><p className="small muted">{row.fund_name} · {row.assignee_name} · Due {dt(row.due_at)} · Priority: {row.priority} · {row.source_kind.replaceAll("_", " ")}</p>
    {row.legacy_follow_up && <section className="card stack"><strong>Captured finding-match context</strong><p>{row.legacy_follow_up.source.text}</p><p className="small muted">Status when assigned: {row.legacy_follow_up.source.status}. {row.legacy_follow_up.qualification}</p><Link to={`/intel/watch?view=findings&watch_id=${encodeURIComponent(row.legacy_follow_up.source.id)}`}>Open original watch →</Link><details><summary>Captured matching criteria and source revision</summary><pre style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(row.legacy_follow_up.source.rule, null, 2)}</pre><p className="small muted">{row.legacy_follow_up.source_revision}</p></details></section>}
    {row.published_review_id && <LinkedApprovedResearch identifier={row.published_review_id} />}
    {row.observation_check_id && <LinkedAssumptionCheck identifier={row.observation_check_id} />}
    {row.overdue && <p className="small badge warn">Overdue review</p>}{!row.assignee_active && <p className="small badge warn">Assignee no longer has writable membership. An Operator must reassign this follow-up.</p>}
    <div className="row">{row.evidence_ids.map(id => <CitationChip key={id} ev={id} />)}{row.finding_id && <Link to={`/intel/insights/${encodeURIComponent(row.finding_id)}`}>Source finding →</Link>}{row.monitor_id && <Link to={`/intel/watch?view=conditions&monitor_id=${encodeURIComponent(row.monitor_id)}`}>Source condition →</Link>}</div>
    {row.resolution && <p><strong>Resolution:</strong> {row.resolution.replaceAll("_", " ")} · {row.resolution_reason}</p>}
    {!action && <div className="row">{row.status === "open" ? <><button disabled={!allowed} onClick={() => choose("resolve")}>Resolve</button><button disabled={!allowed} onClick={() => choose("reschedule")}>Change deadline</button><button disabled={!canManage} onClick={() => choose("assign")}>Reassign</button><button disabled={!canManage} onClick={() => choose("set_priority")}>Change priority</button></> : <button disabled={!allowed} onClick={() => choose("reopen")}>Reopen</button>}</div>}
    {action && <form className="card stack" onSubmit={e => { e.preventDefault(); const submittedDue = new FormData(e.currentTarget).get("review_reschedule_deadline"); save(typeof submittedDue === "string" ? submittedDue : due); }}><h4>{action.replaceAll("_", " ")}</h4><fieldset className="stack border-0 p-0 m-0 min-w-0" disabled={busy}>
      {action === "resolve" && <><label>Resolution<SelectField value={resolution} onValueChange={value => { setResolution(value); setLinked(""); }}><SelectOption value="no_action">No action, with rationale</SelectOption><SelectOption value="published_decision">Approved workspace decision</SelectOption>{row.visibility === "private" && <SelectOption value="approved_submission">Accessible approved decision selection</SelectOption>}<SelectOption value="follow_up">Active follow-up monitor</SelectOption></SelectField></label>{resolution !== "no_action" && <label>Linked record<SelectField value={linked} onValueChange={setLinked}><SelectOption value="">Choose record</SelectOption>{options?.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField>{(decisions.error || submissions.error || monitors.error) && <p role="alert">{decisions.error ?? submissions.error ?? monitors.error}</p>}</label>}</>}
      {action === "assign" && <label>Assignee<SelectField value={assignee} onValueChange={setAssignee}>{refs.data?.assignees.filter(item => row.visibility === "workspace" || item.id === me?.user_id).map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField>{refs.error && <p role="alert">{refs.error}</p>}</label>}
      {action === "reschedule" && <label>New deadline<input required name="review_reschedule_deadline" type="datetime-local" value={due} onInput={e => setDue(e.currentTarget.value)} onChange={e => setDue(e.target.value)} /></label>}
      {action === "set_priority" && <label>Priority<SelectField value={priority} onValueChange={setPriority}>{["critical", "high", "medium", "low"].map(value => <SelectOption key={value} value={value}>{value}</SelectOption>)}</SelectField></label>}
      <label>Rationale<textarea required minLength={10} maxLength={5000} value={rationale} onChange={e => setRationale(e.target.value)} /></label>
      <div className="row"><button disabled={busy || rationale.trim().length < 10 || (action === "resolve" && resolution !== "no_action" && !linked)}>{busy ? "Saving…" : "Save review event"}</button><button type="button" disabled={busy} onClick={() => setAction("")}>Cancel</button></div>
    </fieldset></form>}
    {failure && <p role="alert" className="error-box">{failure}</p>}
    <ReviewItemHistory key={`${row.id}:${row.revision}:${me?.user_id}:${me?.workspace_id}:${asOf}`} row={row} />
  </article>;
}

function ReviewItemHistory({ row }: { row: ReviewItem }) {
  const [open, setOpen] = useState(false), [cursor, setCursor] = useState("");
  const [cutoff] = useState(row.state_at);
  const history = useApi<InvestmentPage<ReviewItem["history"][number]>>(open ? `/intel/investments/review-items/${encodeURIComponent(row.id)}/history?limit=25${cutoff ? `&as_of=${encodeURIComponent(cutoff)}` : ""}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}` : null);
  return <details onToggle={event => setOpen(event.currentTarget.open)}><summary>Assignment and resolution history{row.history_count !== undefined ? ` (${row.history_count})` : ""}</summary>
    <p className="small">Created {dt(row.recorded_at)} · Initial assignee {row.initial_assignee_id} · Deadline {dt(row.initial_due_at)} · Priority {row.initial_priority}.</p>
    {history.data && <p className="small muted">Newest events first · Retained cutoff {dt(history.data.knowledge_cutoff)}.</p>}{history.loading && <Loading />}{history.error && <Loading error={history.error} />}
    {history.data?.items.map(event => <p key={event.id} className="small">{dt(event.recorded_at)} · {event.action.replaceAll("_", " ")} by {event.actor_id} · {event.rationale}{event.values.assignee_id && <> · Assignee {event.values.assignee_id}</>}{event.values.due_at && <> · Deadline {dt(event.values.due_at)}</>}{event.values.priority && <> · Priority {event.values.priority}</>}{event.values.resolution && <> · Resolution {event.values.resolution.replaceAll("_", " ")}</>}</p>)}
    {history.data && history.data.items.length === 0 && <p className="small muted">No assignment or resolution changes recorded by this cutoff.</p>}
    <div className="row"><button type="button" disabled={!cursor} onClick={() => setCursor("")}>Newest review events</button><button type="button" disabled={!history.data?.next_cursor} onClick={() => setCursor(history.data!.next_cursor!)}>Older review events</button></div>
  </details>;
}

export function NewReviewItem({ fundId, source, onClose, onSaved }: { fundId?: string; source?: { findingId?: string; publishedReviewId?: string; title: string; description: string; priority?: string }; onClose: () => void; onSaved: (row: ReviewItem) => void }) {
  const { me, isOperator } = useApp();
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  const [fund, setFund] = useState(fundId ?? "");
  const [title, setTitle] = useState(source?.title ?? "");
  const [description, setDescription] = useState(source?.description ?? "");
  const [visibility, setVisibility] = useState("private");
  const [assignee, setAssignee] = useState(me?.user_id ?? "");
  const [due, setDue] = useState("");
  const [priority, setPriority] = useState(source?.priority ?? "medium");
  const [evidence, setEvidence] = useState<string[]>([]);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const key = useRef(crypto.randomUUID());
  const submittedSignature = useRef<string | null>(null);
  async function submit(submittedDue: string) {
    if (lock.current) return;
    lock.current = true; setBusy(true); setFailure("");
    try {
      if (!submittedDue || !Number.isFinite(new Date(submittedDue).getTime())) throw new Error("Choose a valid review deadline.");
      const payload = { title, description, fund_id: fund, finding_id: source?.findingId ?? null,
        published_review_id: source?.publishedReviewId ?? null, visibility,
        assignee_id: visibility === "private" ? me?.user_id : assignee,
        due_at: new Date(submittedDue).toISOString(), priority, evidence_ids: evidence };
      const exactSignature = JSON.stringify(payload);
      if (submittedSignature.current !== exactSignature) { submittedSignature.current = exactSignature; key.current = crypto.randomUUID(); }
      setDue(submittedDue);
      const row = await api.post<ReviewItem>("/intel/investments/review-items", { ...payload, idempotency_key: key.current });
      onSaved(row);
    } catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  if (!refs.data) return <Loading error={refs.error} />;
  return <form className="panel stack" onSubmit={e => { e.preventDefault(); const submittedDue = new FormData(e.currentTarget).get("review_deadline"); submit(typeof submittedDue === "string" ? submittedDue : due); }}><h3>Assign research follow-up</h3><fieldset className="stack border-0 p-0 m-0 min-w-0" disabled={busy}>
    <label>Fund<SelectField value={fund} disabled={!!source?.publishedReviewId} onValueChange={setFund}><SelectOption value="">Choose fund</SelectOption>{refs.data.funds.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
    <label>Title<input required minLength={3} maxLength={200} value={title} onChange={e => setTitle(e.target.value)} /></label><label>What needs review?<textarea required minLength={10} maxLength={10000} value={description} onChange={e => setDescription(e.target.value)} /></label>
    <label>Audience<SelectField value={visibility} onValueChange={setVisibility}><SelectOption value="private">Private, assigned to me</SelectOption>{isOperator && <SelectOption value="workspace">Workspace</SelectOption>}</SelectField></label>{visibility === "workspace" && <><p className="small muted">This description and selected evidence will be visible to workspace members. Choose shared evidence for a shared assignment.</p><label>Assignee<SelectField value={assignee} onValueChange={setAssignee}>{refs.data.assignees.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label></>}
    <label>Deadline<input required name="review_deadline" type="datetime-local" value={due} onInput={e => setDue(e.currentTarget.value)} onChange={e => setDue(e.target.value)} /></label><label>Priority<SelectField value={priority} onValueChange={setPriority}>{["critical", "high", "medium", "low"].map(value => <SelectOption key={value} value={value}>{value}</SelectOption>)}</SelectField></label>
    <EvidenceSelection value={evidence} onChange={setEvidence} disabled={busy} />{failure && <p role="alert" className="error-box">{failure}</p>}<div className="row"><button disabled={busy || !fund}>{busy ? "Saving…" : "Create assignment"}</button><button type="button" disabled={busy} onClick={onClose}>Cancel</button></div>
  </fieldset></form>;
}
