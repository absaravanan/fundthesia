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
import type { ConditionResult, InvestmentPage, MetricOption, Monitor, MonitorEvaluation, MonitorOccurrence, MonitoringReferences } from "./monitorTypes";

interface AssumptionOption { id: string; fund_id: string; payload: { title: string; event_expectation?: { event_key: string; expected_status: string; not_after: string } | null; expectation?: unknown } }

export function EvaluationResult({ result }: { result: ConditionResult }) {
  return <div className="stack"><div className="row"><span className={`badge ${result.status === "unknown" ? "warn" : ""}`}>{result.status.replaceAll("_", " ")}</span>{result.sample_inputs && <span className="badge warn">Sample inputs</span>}</div><p>{result.explanation}</p>
    {result.limitations?.map(text => <p key={text} className="small muted">{text}</p>)}
    {result.evidence_ids.length > 0 && <div className="row">{result.evidence_ids.map(id => <CitationChip key={id} ev={id} />)}</div>}
    {result.children && <details><summary>Individual conditions</summary>{result.children.map((child, i) => <EvaluationResult key={i} result={child} />)}</details>}
  </div>;
}

export function StructuredMonitoring() {
  const { me, readOnly, asOf } = useApp();
  const [params, setParams] = useSearchParams();
  const monitorId = params.get("monitor_id");
  const [cursor, setCursor] = useQueryParam('monitor_cursor');
  const pageContext = JSON.stringify([asOf, me?.workspace_id, me?.user_id]);
  const previousContext = useRef(pageContext);
  useEffect(() => { if (previousContext.current !== pageContext) { previousContext.current = pageContext; setCursor(''); } }, [pageContext, setCursor]);
  const monitors = useApi<InvestmentPage<Monitor>>(`/intel/investments/monitors?paged=true&current_only=true&include_history=false&limit=25${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`);
  const selected = useApi<Monitor>(monitorId ? `/intel/investments/monitors/${encodeURIComponent(monitorId)}?include_history=false` : null);
  const [editor, setEditor] = useState<Monitor | "new" | null>(() => params.get("new_condition") === "1" ? "new" : null);
  const [recordEvent, setRecordEvent] = useState(false);
  const canWrite = !readOnly && !asOf && ["analyst", "operator", "admin"].includes(me?.role ?? "");
  const rows = monitorId ? selected.data ? [selected.data] : [] : monitors.data?.items ?? [];
  function closeEditor() { setEditor(null); if (params.has("new_condition")) { const next = new URLSearchParams(params); next.delete("new_condition"); next.delete("assumption_id"); setParams(next, { replace: true }); } }
  function refresh() { setCursor(''); monitors.reload(); selected.reload(); }
  return <section className="stack">
    <div className="row between"><h2>Structured conditions</h2><div className="row"><button disabled={!canWrite} onClick={() => setRecordEvent(true)}>Record cited event</button><button disabled={!canWrite} onClick={() => setEditor("new")}>Create condition</button></div></div>
    <p className="small muted">Evaluate exact financial periods or cited event observations. Missing, conflicting, stale, or inaccessible inputs stay unknown. A condition that is met creates a candidate and an assigned research follow-up.</p>
    <p className="small muted">Use Evaluate to check now. Enabled automatic checks respond to new input and follow each condition’s cadence. A cadence target shows when a check becomes due; completion may follow on a later sweep.</p>
    {editor && canWrite && <MonitorEditor key={editor === "new" ? "new" : editor.id} initial={editor === "new" ? undefined : editor} onClose={closeEditor} onSaved={() => { closeEditor(); refresh(); }} />}
    {recordEvent && canWrite && <EventObservationEditor onClose={() => setRecordEvent(false)} onSaved={() => { setRecordEvent(false); refresh(); }} />}
    {(!monitors.data || (monitorId && !selected.data)) && <Loading error={monitors.error ?? selected.error} />}
    {rows.length === 0 && monitors.data && <p className="muted">No structured conditions in this view.</p>}
    {rows.map(row => <MonitorCard key={row.id} row={row} canWrite={canWrite} onRefresh={refresh} onEdit={() => setEditor(row)} />)}
    {!monitorId && <div className="row"><button disabled={!cursor} onClick={() => setCursor('')}>Newest conditions</button><button disabled={!monitors.data?.next_cursor} onClick={() => setCursor(monitors.data!.next_cursor!)}>Older conditions</button>{cursor && monitors.data && <span className="small muted">List as of {dt(monitors.data.knowledge_cutoff)}</span>}</div>}
    {monitorId && <Link to="/intel/watch?view=conditions">All conditions →</Link>}
  </section>;
}

function MonitorCard({ row, canWrite, onRefresh, onEdit }: { row: Monitor; canWrite: boolean; onRefresh: () => void; onEdit: () => void }) {
  const { me, isOperator, asOf } = useApp();
  const [occurrenceCursor, setOccurrenceCursor] = useState(''); const [historyCursor, setHistoryCursor] = useState('');
  const [occurrencesOpen, setOccurrencesOpen] = useState(false); const [historyOpen, setHistoryOpen] = useState(false);
  const occurrences = useApi<InvestmentPage<MonitorOccurrence>>(occurrencesOpen ? `/intel/investments/occurrences?monitor_id=${encodeURIComponent(row.id)}&paged=true&include_history=false&limit=25${occurrenceCursor ? `&cursor=${encodeURIComponent(occurrenceCursor)}` : ''}` : null);
  const history = useApi<InvestmentPage<MonitorEvaluation>>(historyOpen ? `/intel/investments/monitors/${encodeURIComponent(row.id)}/evaluations?paged=true&limit=25${historyCursor ? `&cursor=${encodeURIComponent(historyCursor)}` : ''}` : null);
  const [action, setAction] = useState("");
  const [rationale, setRationale] = useState("");
  const [review, setReview] = useState<MonitorOccurrence | null>(null);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const key = useRef(crypto.randomUUID());
  const allowed = canWrite && (row.visibility === "private" ? row.owner_id === me?.user_id : isOperator);
  async function run(path: string, body: unknown) {
    if (lock.current || !allowed) return;
    lock.current = true; setBusy(true); setFailure("");
    try { await api.post(path, body); key.current = crypto.randomUUID(); setAction(""); setReview(null); setRationale(""); setOccurrenceCursor(''); setHistoryCursor(''); onRefresh(); occurrences.reload(); history.reload(); }
    catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  return <article className="panel stack" id={row.id}>
    <div className="row between"><h3>{row.title}</h3><span className="badge">{row.visibility === "private" ? "Private" : "Workspace"} · {row.state}</span></div>
    {row.successor_id && <Link to={`/intel/watch?view=conditions&monitor_id=${encodeURIComponent(row.successor_id)}`}>Current definition →</Link>}
    <p>{row.description}</p><p className="small muted">Priority: {row.priority} · Review due {dt(row.due_at)} · Source freshness {row.max_source_age_days} days · Assignee {row.assignee_name}</p>
    {row.schedule && <p className="small muted">Automatic checks now: {row.schedule.automatic_checks_enabled_current ? "enabled" : "off"} · Cadence target in this view: {row.schedule.cadence_due_at ? dt(row.schedule.cadence_due_at) : "inactive"}{row.schedule.reason === 'owner_unavailable' && ' · Owner needs writable workspace access'}. Effective automatic cadence: {row.schedule.effective_cadence_minutes ?? row.cadence_minutes} minutes. Source-change checks respect the current minimum interval; the target is not a guaranteed execution time.</p>}
    {row.latest_evaluation ? <><EvaluationResult result={row.latest_evaluation.result} /><p className="small muted">Knowledge cutoff {dt(row.latest_evaluation.knowledge_cutoff)}</p></> : <p className="small muted">{row.latest_evaluation_unavailable ? "The latest saved evaluation is unavailable because supporting source access changed. Its history is retained." : "Not evaluated yet."}</p>}
    <HistoricalRuleTest key={`${row.id}:${asOf ?? 'live'}`} row={row} asOf={asOf} />
    <div className="row"><button disabled={!allowed || busy || row.state !== "active"} onClick={() => run(`/intel/investments/monitors/${row.id}/evaluate`, { idempotency_key: key.current })}>{busy ? "Saving…" : "Evaluate"}</button>
      <button disabled={!canWrite || busy || row.owner_id !== me?.user_id || row.state === "superseded"} onClick={onEdit}>Revise condition</button>
      {row.state !== "superseded" && <><button disabled={!allowed || busy} onClick={() => { setAction(row.state === "active" ? "pause" : "resume"); setReview(null); }}>{row.state === "active" ? "Pause" : "Resume"}</button>{row.state === "active" && <button disabled={!allowed || busy} onClick={() => { setAction("rearm"); setReview(null); }}>Rearm with new evidence</button>}{row.state !== "archived" && <button disabled={!allowed || busy} onClick={() => { setAction("archive"); setReview(null); }}>Archive</button>}</>}
      <Link to={`/intel/book?fund=${encodeURIComponent(row.fund_id)}&view=reviews`}>Review follow-ups →</Link>
    </div>
    {action && <form className="stack" onSubmit={e => { e.preventDefault(); run(`/intel/investments/monitors/${row.id}/lifecycle?include_history=false`, { action, rationale, expected_revision: row.revision, idempotency_key: key.current }); }}><h4>{action}</h4>{["resume", "rearm"].includes(action) && <p className="small muted">Requires an eligible observation recorded after this change before it can create another occurrence.</p>}<label>Reason<textarea required minLength={10} maxLength={2000} value={rationale} disabled={busy} onChange={e => setRationale(e.target.value)} /></label><div className="row"><button disabled={busy || rationale.trim().length < 10}>Save {action}</button><button type="button" disabled={busy} onClick={() => setAction("")}>Cancel</button></div></form>}
    {failure && <p className="error-box" role="alert">{failure}</p>}
    <details onToggle={event => setOccurrencesOpen(event.currentTarget.open)}><summary>Candidate occurrences</summary>{occurrences.error && <p role="alert">{occurrences.error}</p>}{occurrences.loading && <Loading />}{!!occurrences.data?.unavailable_count && <p className="small muted">{occurrences.data.unavailable_count} saved occurrences are unavailable under current source access.</p>}{occurrences.data?.items.map(occurrence => <div key={occurrence.id} className="card stack"><span className="badge">{occurrence.state}</span><p className="small">{dt(occurrence.recorded_at)} · A candidate records that available data met a rule. Review the source and investment relevance.</p><EvaluationResult result={occurrence.evaluation.result} /><OccurrenceSupport occurrence={occurrence} /><button disabled={!allowed || busy} onClick={() => { setReview(occurrence); setAction(""); setRationale(""); }}>{occurrence.state === "proposed" ? "Review candidate" : "Revise evidence review"}</button><MonitoringEventHistory key={`${occurrence.id}:${occurrence.review_revision}`} path={`/intel/investments/occurrences/${encodeURIComponent(occurrence.id)}/review-events`} title="Human review history" /></div>)}<div className="row"><button disabled={!occurrenceCursor} onClick={() => setOccurrenceCursor('')}>Newest occurrences</button><button disabled={!occurrences.data?.next_cursor} onClick={() => setOccurrenceCursor(occurrences.data!.next_cursor!)}>Older occurrences</button></div></details>
    {review && <form className="stack card" onSubmit={e => e.preventDefault()}><h4>Review occurrence</h4><p className="small muted">Confirmation records your evidence review. It does not prove a thesis or authorize a trade.</p><label>Review rationale<textarea required minLength={10} maxLength={5000} value={rationale} disabled={busy} onChange={e => setRationale(e.target.value)} /></label><div className="row">{["confirm", "dismiss"].map(value => <button key={value} disabled={busy || rationale.trim().length < 10} onClick={() => run(`/intel/investments/occurrences/${review.id}/review?include_history=false`, { action: value, rationale, expected_state: review.state, idempotency_key: key.current })}>{value === "confirm" ? "Confirm evidence review" : "Dismiss candidate"}</button>)}<button disabled={busy} onClick={() => setReview(null)}>Cancel</button></div></form>}
    <details onToggle={event => setHistoryOpen(event.currentTarget.open)}><summary>Evaluation and definition history</summary>{history.error && <p role="alert">{history.error}</p>}{history.loading && <Loading />}{!!history.data?.unavailable_count && <p className="small muted">{history.data.unavailable_count} saved evaluations are unavailable under current source access.</p>}{history.data?.items.map(item => <div key={item.id} className="card small"><p>Evaluated {dt(item.recorded_at)}</p><EvaluationResult result={item.result} /></div>)}<div className="row"><button disabled={!historyCursor} onClick={() => setHistoryCursor('')}>Newest evaluations</button><button disabled={!history.data?.next_cursor} onClick={() => setHistoryCursor(history.data!.next_cursor!)}>Older evaluations</button></div><MonitoringEventHistory key={`${row.id}:${row.revision}`} path={`/intel/investments/monitors/${encodeURIComponent(row.id)}/lifecycle-events`} title="Definition lifecycle events" />{row.previous_id && <Link to={`/intel/watch?view=conditions&monitor_id=${encodeURIComponent(row.previous_id)}`}>Previous definition →</Link>}</details>
  </article>;
}

function MonitoringEventHistory({ path, title }: { path: string; title: string }) {
  const { me, asOf } = useApp();
  const [open, setOpen] = useState(false), [cursor, setCursor] = useState("");
  useEffect(() => setCursor(""), [path, asOf, me?.user_id, me?.workspace_id]);
  const events = useApi<InvestmentPage<{ id: string; action: string; actor_id: string; rationale: string; recorded_at: string }>>(open ? `${path}?limit=25${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}` : null);
  return <details onToggle={event => setOpen(event.currentTarget.open)}><summary>{title}</summary>
    <p className="small muted">Newest events first, at the page's retained knowledge cutoff.</p>
    {events.loading && <Loading />}{events.error && <Loading error={events.error} />}
    {events.data?.items.map(event => <p className="small" key={event.id}>{dt(event.recorded_at)} · {event.action} by {event.actor_id} · {event.rationale}</p>)}
    {events.data && events.data.items.length === 0 && <p className="small muted">No events recorded by this cutoff.</p>}
    <div className="row"><button type="button" disabled={!cursor} onClick={() => setCursor("")}>Newest events</button><button type="button" disabled={!events.data?.next_cursor} onClick={() => setCursor(events.data!.next_cursor!)}>Older events</button></div>
  </details>;
}

function OccurrenceSupport({ occurrence }: { occurrence: MonitorOccurrence }) {
  const { asOf } = useApp();
  const [opened, setOpened] = useState(false);
  const check = useApi<{ original_knowledge_cutoff: string; knowledge_cutoff: string; original_status: string; status_changed: boolean; inputs_changed: boolean; result: ConditionResult; qualification: string }>(opened ? `/intel/investments/occurrences/${encodeURIComponent(occurrence.id)}/support` : null);
  return <details onToggle={event => setOpened(event.currentTarget.open)}><summary>Recheck support after corrections or source changes</summary>
    <p className="small muted">The candidate above retains its original evidence and human review. This read-only check uses the saved rule and evidence eligible at {asOf ? "the selected historical cutoff" : "the current cutoff"}.</p>
    {check.loading && <Loading />}{check.error && <Loading error={check.error} />}{check.data && <div className="stack">
      <p className={check.data.status_changed || check.data.inputs_changed ? "banner small" : "small"}>Original condition: {check.data.original_status} at {dt(check.data.original_knowledge_cutoff)}. Rechecked condition: {check.data.result.status.replaceAll("_", " ")} at {dt(check.data.knowledge_cutoff)}.{check.data.inputs_changed && " Selected supporting inputs changed."} Human review remains {occurrence.state}.</p>
      <EvaluationResult result={check.data.result} /><p className="small muted">{check.data.qualification}</p>
      <button type="button" disabled={check.loading} onClick={check.reload}>Refresh support check</button>
    </div>}
  </details>;
}

function HistoricalRuleTest({ row, asOf }: { row: Monitor; asOf: string | null }) {
  const initial = new Date(asOf ?? Date.now());
  const [cutoff, setCutoff] = useState(() => new Date(initial.getTime() - initial.getTimezoneOffset() * 60_000).toISOString().slice(0, 23));
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const [result, setResult] = useState<{ knowledge_cutoff: string; lifecycle_at_cutoff: string; active_at_cutoff: boolean; qualification: string; result: ConditionResult } | null>(null);
  return <details className="stack"><summary>Test this rule at a past cutoff</summary>
    <p className="small muted">Use the information retained by the selected time. The definition must already have existed then. This test does not create a candidate or follow-up.</p>
    <form className="stack" onSubmit={async event => { event.preventDefault(); if (busy) return; setBusy(true); setError(''); setResult(null);
      try { setResult(await api.get(`/intel/investments/monitors/${encodeURIComponent(row.id)}/dry-run?as_of=${encodeURIComponent(new Date(cutoff).toISOString())}`)); }
      catch (err) { setError(friendly(err)); } finally { setBusy(false); } }}>
      <label>Historical knowledge cutoff (local time)<input type="datetime-local" required step="0.001" value={cutoff} disabled={busy} onChange={e => { setCutoff(e.target.value); setResult(null); setError(''); }} /></label>
      <button disabled={busy || !cutoff}>Run read-only rule test</button>
    </form>{error && <p role="alert">{error}</p>}{result && <div className="card stack"><p className="small">Cutoff {dt(result.knowledge_cutoff)} · Rule lifecycle: {result.lifecycle_at_cutoff}.</p>
      {!result.active_at_cutoff && <p className="permission-notice">This rule was not active at that cutoff. The result is a hypothetical test of its saved criteria.</p>}
      <EvaluationResult result={result.result} /><p className="small muted">{result.qualification}</p></div>}
  </details>;
}

interface DraftCondition {
  kind: string; entity: string; metric: string; start: string; end: string; fiscalYear: string; fiscalQuarter: string;
  baselineStart: string; baselineEnd: string; baselineYear: string; baselineQuarter: string; accounting: string; consolidation: string; currency: string;
  sourceKind: string; operator: string; threshold: string; margin: string; changeBasis: string;
  eventKey: string; eventStatus: string; notAfter: string; assumption: string;
}
const blank = (): DraftCondition => ({ kind: "metric_threshold", entity: "", metric: "", start: "", end: "", fiscalYear: "", fiscalQuarter: "",
  baselineStart: "", baselineEnd: "", baselineYear: "", baselineQuarter: "", accounting: "", consolidation: "", currency: "", sourceKind: "reported", operator: "lt", threshold: "", margin: "0", changeBasis: "absolute", eventKey: "", eventStatus: "occurred", notAfter: "", assumption: "" });
function unpack(raw: Record<string, unknown>): DraftCondition {
  const metric = raw.metric as Record<string, unknown> | undefined;
  const period = metric?.period as Record<string, unknown> | undefined;
  const baseline = raw.baseline_period as Record<string, unknown> | undefined;
  const value = raw.threshold as Record<string, unknown> | undefined;
  return { ...blank(), kind: String(raw.kind), entity: String(metric?.entity_id ?? raw.entity_id ?? ""), metric: String(metric?.metric_id ?? ""),
    start: String(period?.start ?? ""), end: String(period?.end ?? ""), fiscalYear: String(period?.fiscal_year ?? ""), fiscalQuarter: String(period?.fiscal_quarter ?? ""),
    baselineStart: String(baseline?.start ?? ""), baselineEnd: String(baseline?.end ?? ""), baselineYear: String(baseline?.fiscal_year ?? ""), baselineQuarter: String(baseline?.fiscal_quarter ?? ""), accounting: String(metric?.accounting_basis ?? ""), consolidation: String(metric?.consolidation_scope ?? ""),
    currency: String(metric?.currency ?? ""), sourceKind: String(metric?.source_kind ?? "reported"), operator: String(raw.operator ?? "lt"), threshold: String(value?.value ?? ""),
    margin: String(raw.rearm_delta ?? "0"), changeBasis: String(raw.change_basis ?? "absolute"), eventKey: String(raw.event_key ?? ""), eventStatus: String(raw.expected_status ?? "occurred"),
    notAfter: String(raw.not_after ?? "").slice(0, 16), assumption: String(raw.published_assumption_id ?? "") };
}
function pack(draft: DraftCondition, metrics: MetricOption[]) {
  if (draft.kind === "dated_event") return { kind: draft.kind, entity_id: draft.entity, event_key: draft.eventKey, expected_status: draft.eventStatus, not_after: draft.notAfter ? new Date(draft.notAfter).toISOString() : null };
  if (draft.kind === "thesis_condition") return { kind: draft.kind, published_assumption_id: draft.assumption, operator: draft.operator, rearm_delta: draft.margin };
  const definition = metrics.find(metric => metric.id === draft.metric);
  if (!definition) throw new Error("Choose a financial metric.");
  const period = { start: draft.start, end: draft.end, kind: definition.period_kind, fiscal_year: draft.fiscalYear ? Number(draft.fiscalYear) : null, fiscal_quarter: draft.fiscalQuarter ? Number(draft.fiscalQuarter) : null };
  const relative = draft.kind === "metric_change" && draft.changeBasis === "relative";
  return { kind: draft.kind, metric: { entity_id: draft.entity, metric_id: draft.metric, period, accounting_basis: draft.accounting, consolidation_scope: draft.consolidation, currency: draft.currency || null, source_kind: draft.sourceKind },
    operator: draft.operator, threshold: { value: draft.threshold, unit: relative ? "fraction" : definition.unit, currency: relative ? null : draft.currency || null }, rearm_delta: draft.margin,
    ...(draft.kind === "metric_change" ? { baseline_period: { start: draft.baselineStart, end: draft.baselineEnd, kind: definition.period_kind, fiscal_year: draft.baselineYear ? Number(draft.baselineYear) : null, fiscal_quarter: draft.baselineQuarter ? Number(draft.baselineQuarter) : null }, change_basis: draft.changeBasis } : {}) };
}

function MonitorEditor({ initial, onClose, onSaved }: { initial?: Monitor; onClose: () => void; onSaved: () => void }) {
  const { me, isOperator, configuration } = useApp();
  const [launchParams] = useSearchParams();
  const minimumInterval = configuration?.settings.investment?.monitor_limits?.minimum_interval_minutes ?? 2;
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  const metrics = useApi<MetricOption[]>("/intel/investments/metrics");
  const assumptions = useApi<AssumptionOption[]>("/intel/investments/published-reviews?kind=assumption");
  const [title, setTitle] = useState(initial?.title ?? "");
  const [fund, setFund] = useState(initial?.fund_id ?? launchParams.get("fund") ?? "");
  const [visibility, setVisibility] = useState(initial?.visibility ?? "private");
  const [assignee, setAssignee] = useState(initial?.assignee_id ?? me?.user_id ?? "");
  const grouped = initial && ["all", "any"].includes(String(initial.condition.kind));
  const [group, setGroup] = useState(grouped ? String(initial.condition.kind) : "single");
  const [drafts, setDrafts] = useState<DraftCondition[]>(() => initial ? grouped ? (initial.condition.conditions as Record<string, unknown>[]).map(unpack) : [unpack(initial.condition)] : [{ ...blank(), ...(launchParams.get("assumption_id") ? { kind: "thesis_condition", assumption: launchParams.get("assumption_id")!, operator: "eq", margin: "0" } : {}) }]);
  const [due, setDue] = useState(initial?.due_at ? new Date(new Date(initial.due_at).getTime() - new Date(initial.due_at).getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "");
  const [age, setAge] = useState(initial?.max_source_age_days ?? 120);
  const [cadence, setCadence] = useState(Math.max(initial?.cadence_minutes ?? 60, minimumInterval));
  const [days, setDays] = useState(initial?.follow_up_days ?? 2);
  const [priority, setPriority] = useState(initial?.priority ?? "medium");
  const [preview, setPreview] = useState<ConditionResult | null>(null);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const key = useRef(crypto.randomUUID());
  function invalidate() { setPreview(null); key.current = crypto.randomUUID(); }
  function update(index: number, name: keyof DraftCondition, value: string) { invalidate(); setDrafts(old => old.map((row, i) => i === index ? { ...row, [name]: value } : row)); }
  async function run(save: boolean) {
    if (lock.current) return;
    lock.current = true; setBusy(true); setFailure("");
    try {
      const children = drafts.map(row => pack(row, metrics.data ?? []));
      const body = { title, fund_id: fund, assignee_id: visibility === "private" ? me?.user_id : assignee, visibility,
        condition: group === "single" ? children[0] : { kind: group, conditions: children }, due_at: due ? new Date(due).toISOString() : null,
        max_source_age_days: age, cadence_minutes: cadence, follow_up_days: days, priority, previous_id: initial?.id ?? null, idempotency_key: key.current };
      if (save) { await api.post("/intel/investments/monitors", body); onSaved(); }
      else { const result = await api.post<{ result: ConditionResult }>("/intel/investments/monitors/dry-run", body); setPreview(result.result); }
    } catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  if (!refs.data || !metrics.data || !assumptions.data) return <Loading error={refs.error ?? metrics.error ?? assumptions.error} />;
  return <form className="panel stack" onSubmit={e => { e.preventDefault(); run(Boolean(preview)); }} onChange={invalidate}>
    <h3>{initial ? "Revise condition" : "Create condition"}</h3>
    <fieldset className="stack border-0 p-0 m-0 min-w-0" disabled={busy}>
      <label>Title<input required minLength={3} maxLength={200} value={title} onChange={e => setTitle(e.target.value)} /></label>
      <label>Fund<SelectField value={fund} disabled={!!initial} onValueChange={value => { setFund(value); invalidate(); }}><SelectOption value="">Choose fund</SelectOption>{refs.data.funds.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
      <div className="row"><label>Audience<SelectField value={visibility} disabled={!!initial} onValueChange={value => { setVisibility(value as "private" | "workspace"); invalidate(); }}><SelectOption value="private">Private</SelectOption>{isOperator && <SelectOption value="workspace">Workspace</SelectOption>}</SelectField></label>{visibility === "workspace" && <label>Assignee<SelectField value={assignee} onValueChange={value => { setAssignee(value); invalidate(); }}><SelectOption value="">Choose member</SelectOption>{refs.data.assignees.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>}
      <label>Condition logic<SelectField value={group} onValueChange={value => { setGroup(value); invalidate(); setDrafts(old => value === "single" ? old.slice(0, 1) : old.length > 1 ? old : [...old, blank()]); }}><SelectOption value="single">Single condition</SelectOption><SelectOption value="all">All conditions</SelectOption><SelectOption value="any">Any condition</SelectOption></SelectField></label></div>
      {drafts.map((draft, index) => <ConditionFields key={index} draft={draft} metrics={metrics.data!} refs={refs.data!} assumptions={assumptions.data!.filter(item => item.fund_id === fund)} update={(name, value) => update(index, name, value)} />)}
      {group !== "single" && <div className="row"><button type="button" disabled={drafts.length >= 10} onClick={() => { setDrafts([...drafts, blank()]); invalidate(); }}>Add condition</button><button type="button" disabled={drafts.length <= 2} onClick={() => { setDrafts(drafts.slice(0, -1)); invalidate(); }}>Remove last condition</button></div>}
      <details><summary>Schedule, freshness, and follow-up</summary><div className="stack"><label>Review deadline<input type="datetime-local" value={due} onChange={e => setDue(e.target.value)} /></label><label>Maximum source age (days)<input required type="number" min={1} max={3650} value={age} onChange={e => setAge(Number(e.target.value))} /></label><label>Evaluation cadence (minutes)<input required type="number" min={minimumInterval} max={1440} value={cadence} onChange={e => setCadence(Number(e.target.value))} /></label><label>Follow-up due after (days)<input required type="number" min={1} max={30} value={days} onChange={e => setDays(Number(e.target.value))} /></label><label>Priority<SelectField value={priority} onValueChange={value => { setPriority(value); invalidate(); }}>{["critical", "high", "medium", "low"].map(value => <SelectOption key={value} value={value}>{value}</SelectOption>)}</SelectField></label></div></details>
      <p className="small muted">Private conditions are assigned to you. Workspace conditions use shared evidence and the explicitly chosen assignee. Source freshness is separate from priority.</p>
      {preview && <section className="card"><h4>Preview with current eligible data</h4><EvaluationResult result={preview} /><p className="small muted">This preview has not created an occurrence or assignment.</p></section>}
      {failure && <p role="alert" className="error-box">{failure}</p>}
      <div className="row"><button type="submit" disabled={busy || !title.trim() || !fund}>{busy ? "Checking…" : preview ? "Save condition" : "Preview evaluation"}</button><button type="button" disabled={busy} onClick={onClose}>Cancel</button></div>
    </fieldset>
  </form>;
}

function ConditionFields({ draft: d, metrics, refs, assumptions, update: u }: { draft: DraftCondition; metrics: MetricOption[]; refs: MonitoringReferences; assumptions: AssumptionOption[]; update: (name: keyof DraftCondition, value: string) => void }) {
  const definition = metrics.find(item => item.id === d.metric);
  const eventAssumption = d.kind === "thesis_condition" && !!assumptions.find(item => item.id === d.assumption)?.payload.event_expectation;
  const numeric = d.kind !== "dated_event";
  const financial = ["metric_threshold", "metric_change"].includes(d.kind);
  const input = (name: keyof DraftCondition, title: string, type = "text", required = true) => <label>{title}<input type={type} required={required} value={d[name]} onChange={e => u(name, e.target.value)} maxLength={type === "text" ? 100 : undefined} /></label>;
  return <section className="card stack"><label>Condition type<SelectField value={d.kind} onValueChange={value => u("kind", value)}><SelectOption value="metric_threshold">Metric threshold</SelectOption><SelectOption value="metric_change">Metric change</SelectOption><SelectOption value="dated_event">Dated event</SelectOption><SelectOption value="thesis_condition">Approved assumption expectation</SelectOption></SelectField></label>
    {d.kind === "thesis_condition" ? <label>Approved assumption<SelectField value={d.assumption} onValueChange={value => { u("assumption", value); if (assumptions.find(item => item.id === value)?.payload.event_expectation) { u("operator", "eq"); u("margin", "0"); } }}><SelectOption value="">Choose approved assumption</SelectOption>{assumptions.map(item => <SelectOption key={item.id} value={item.id}>{item.payload.title}</SelectOption>)}</SelectField></label> : <label>Subject<SelectField value={d.entity} onValueChange={value => u("entity", value)}><SelectOption value="">Choose subject</SelectOption>{refs.subjects.map(item => <SelectOption key={item.id} value={item.id}>{item.name} · {item.kind}</SelectOption>)}</SelectField></label>}
    {financial && <><label>Metric<SelectField value={d.metric} onValueChange={value => { u("metric", value); u("currency", ""); }}><SelectOption value="">Choose metric</SelectOption>{metrics.map(item => <SelectOption key={item.id} value={item.id}>{item.name} · {item.unit} · {item.period_kind}</SelectOption>)}</SelectField></label><div className="row">{input("start", "Period start", "date")}{input("end", "Period end", "date")}{input("fiscalYear", "Fiscal year", "number", false)}{definition?.period_kind === "quarter" && input("fiscalQuarter", "Fiscal quarter", "number", false)}</div>
      <div className="row">{input("accounting", "Accounting basis")}{input("consolidation", "Consolidation scope")}{["currency", "currency_per_share"].includes(definition?.unit ?? "") && input("currency", "Currency (ISO code)")}</div>
      <label>Observation category<SelectField value={d.sourceKind} onValueChange={value => u("sourceKind", value)}>{["reported", "management_guidance", "analyst_estimate", "consensus"].map(value => <SelectOption key={value} value={value}>{value.replaceAll("_", " ")}</SelectOption>)}</SelectField></label>
      {d.kind === "metric_change" && <><div className="row">{input("baselineStart", "Baseline period start", "date")}{input("baselineEnd", "Baseline period end", "date")}{input("baselineYear", "Baseline fiscal year", "number", false)}{definition?.period_kind === "quarter" && input("baselineQuarter", "Baseline fiscal quarter", "number")}</div><label>Change calculation<SelectField value={d.changeBasis} onValueChange={value => u("changeBasis", value)}><SelectOption value="absolute">Absolute change</SelectOption><SelectOption value="relative">Relative change</SelectOption></SelectField></label></>}
    </>}
    {numeric && <><label>Comparison<SelectField value={d.operator} onValueChange={value => { u("operator", value); if (["eq", "ne"].includes(value)) u("margin", "0"); }}>{[["lt", "Below"], ["lte", "At or below"], ["gt", "Above"], ["gte", "At or above"], ["eq", "Equal to"], ["ne", "Different from"]].filter(([value]) => !eventAssumption || ["eq", "ne"].includes(value)).map(([value, label]) => <SelectOption key={value} value={value}>{label}</SelectOption>)}</SelectField></label>{financial && input("threshold", `Threshold (${d.kind === "metric_change" && d.changeBasis === "relative" ? "fraction" : definition?.unit ?? "metric units"})`)}{!["eq", "ne"].includes(d.operator) && input("margin", "Rearm margin in threshold units")}
      <p className="small muted">{eventAssumption ? "Compares the exact cited event status with the approved frozen event expectation. Missing evidence remains unknown; a recorded late status does not meet the deadline." : "Enter fractions as decimals: 0.18 means 18%. A rearm margin prevents repeated alerts around the threshold. Currency values use the explicit currency and base units."}</p></>}
    {d.kind === "dated_event" && <>{input("eventKey", "Event key (lowercase, digits, underscores or hyphens)")}<label>Expected recorded status<SelectField value={d.eventStatus} onValueChange={value => u("eventStatus", value)}>{["announced", "occurred", "delayed", "cancelled"].map(value => <SelectOption key={value} value={value}>{value}</SelectOption>)}</SelectField></label>{input("notAfter", "Status effective no later than", "datetime-local", false)}<p className="small muted">Matches a cited event observation with the exact event key. A missing event observation remains unknown after the deadline.</p></>}
  </section>;
}

function EventObservationEditor({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { isOperator } = useApp();
  const refs = useApi<MonitoringReferences>("/intel/investments/references");
  const [entity, setEntity] = useState("");
  const [eventKey, setEventKey] = useState("");
  const [status, setStatus] = useState("occurred");
  const [effective, setEffective] = useState("");
  const [visibility, setVisibility] = useState("private");
  const [evidence, setEvidence] = useState<string[]>([]);
  const [previous, setPrevious] = useState("");
  const observations = useApi<{ id: string; entity_id: string; event_key: string; event_status: string; visibility: string; effective_at: string; supersedes_id: string | null }[]>(entity ? `/intel/investments/event-observations?entity_id=${encodeURIComponent(entity)}` : null);
  const replaced = new Set(observations.data?.map(row => row.supersedes_id));
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const key = useRef(crypto.randomUUID());
  async function submit() {
    if (lock.current) return;
    lock.current = true; setBusy(true); setFailure("");
    try { await api.post("/intel/investments/event-observations", { entity_id: entity, event_key: eventKey, event_status: status, effective_at: new Date(effective).toISOString(), visibility, evidence_id: evidence[0], supersedes_id: previous || null, idempotency_key: key.current }); onSaved(); }
    catch (e) { setFailure(friendly(e)); } finally { lock.current = false; setBusy(false); }
  }
  if (!refs.data) return <Loading error={refs.error} />;
  return <form className="panel stack" onSubmit={e => { e.preventDefault(); submit(); }}><h3>Record cited event status</h3><fieldset className="stack border-0 p-0 m-0 min-w-0" disabled={busy}>
    <p className="small muted">Record what a source says occurred or was announced. The effective time is when this status applied; a future expected date belongs on the monitor. Record a correction explicitly when replacing your earlier observation.</p>
    <label>Subject<SelectField value={entity} onValueChange={value => { setEntity(value); setPrevious(""); }}><SelectOption value="">Choose subject</SelectOption>{refs.data.subjects.map(item => <SelectOption key={item.id} value={item.id}>{item.name}</SelectOption>)}</SelectField></label>
    <label>Event key<input required pattern="[a-z][a-z0-9_-]{0,99}" maxLength={100} value={eventKey} onChange={e => { setEventKey(e.target.value); setPrevious(""); }} /></label>
    <label>Status<SelectField value={status} onValueChange={setStatus}>{["announced", "occurred", "delayed", "cancelled"].map(value => <SelectOption key={value} value={value}>{value}</SelectOption>)}</SelectField></label>
    <label>Status effective at<input required type="datetime-local" value={effective} onChange={e => setEffective(e.target.value)} /></label>
    <label>Audience<SelectField value={visibility} onValueChange={value => { setVisibility(value); setPrevious(""); }}><SelectOption value="private">Private</SelectOption>{isOperator && <SelectOption value="workspace">Workspace</SelectOption>}</SelectField></label>
    {visibility === "workspace" && <p className="small muted">This event classification and its shared supporting quotation will be visible to workspace members.</p>}
    <label>Correction of an existing observation<SelectField value={previous} onValueChange={setPrevious}><SelectOption value="">New observation</SelectOption>{observations.data?.filter(row => !replaced.has(row.id) && row.event_key === eventKey && row.visibility === visibility).map(row => <SelectOption key={row.id} value={row.id}>{row.event_status} · {dt(row.effective_at)}</SelectOption>)}</SelectField></label>
    <EvidenceSelection value={evidence} disabled={busy} onChange={values => setEvidence(values.slice(-1))} />
    {failure && <p role="alert" className="error-box">{failure}</p>}
    <div className="row"><button disabled={busy || !entity || evidence.length !== 1}>{busy ? "Saving…" : "Save cited observation"}</button><button type="button" disabled={busy} onClick={onClose}>Cancel</button></div>
  </fieldset></form>;
}
